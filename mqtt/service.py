import logging
import json

from equipment.models import EquipmentManualExecution

from .client import MQTTClient
from .heartbeat import DOSING_CONTROLLERS, controller_is_online
from .reconciliation import (
    PUMP_CONTACTOR_FAULT,
    RECOVERABLE_COMMANDS,
    confirmed_off,
    reconcile_after_status,
)
from .publisher import MQTTPublisher
from .subscriber import MQTTSubscriber
from django.utils import timezone
from django.conf import settings
from django.db import close_old_connections, transaction
from .topics import (
    CONTROLLER_HEARTBEAT_TIMEOUT_SECONDS,
    MQTT_SUBSCRIPTION_TOPICS,
    WAST_WATER_ACK,
    DEVICE_STATUS,
    is_print_suppressed_topic,
)
from treatment_process.models import (
    TreatmentStage,
    StageBatch,
    StageBatchEventLog,
    StageBatchEquipmentExecution,
    StageEquipmentConfig,
)
from mqtt.redis_bus import redis_bus, publish_mqtt_command
import redis
from datetime import datetime, timedelta

from alerts.models import AlertType, Alert


def _physical_manual_executions():
    from django.db.models import Subquery, BigIntegerField
    from django.db.models.functions import Cast
    from django.db.models.fields.json import KeyTextTransform
    from treatment_process.models import StageBatchEventLog

    ids = (
        StageBatchEventLog.objects.filter(
            reason="COMMAND_ACK_TIMING",
            event="BACKEND_COMMAND_TIMING_ON",
            parsed_payload__timing__manual_execution_saved=True,
        )
        .annotate(
            execution_pk=Cast(
                KeyTextTransform("manual_execution_id", "parsed_payload"),
                BigIntegerField(),
            )
        )
        .values("execution_pk")
    )
    return EquipmentManualExecution.objects.exclude(pk__in=Subquery(ids))


UNRESOLVED_EVENT_REASONS = (
    "RECONCILIATION_REQUIRED",
    "EXECUTION_RECONCILIATION_REQUIRED",
)


def reconcile_running_compressor(config):
    """Under the config row lock, record observed running without attributing a start."""
    stage, equipment = config.stage, config.equipment
    asset = equipment.code.casefold()
    if (
        not asset.endswith("_compressor")
        or not stage.is_active
        or stage.controller_status != "ONLINE"
        or not equipment.is_active
        or not config.is_active
        or config.status != "ACTIVE"
        or config.current_state != "OFF"
    ):
        return False
    timeout = (
        StageBatchEventLog.objects.filter(
            stage=stage,
            equipment=equipment,
            message_type="ACK",
            reason="RECONCILIATION_REQUIRED",
        )
        .order_by("-received_at", "-id")
        .first()
    )
    if not timeout or timeout.event != "ON_ACK_TIMEOUT":
        return False

    now = timezone.now()
    samples = list(
        StageBatchEventLog.objects.filter(
            stage=stage,
            controller_id__iexact=stage.controller_id,
            device_id__iexact=asset,
            message_type="STATUS",
            received_at__gt=max(timeout.received_at, now - timedelta(seconds=15)),
        ).order_by("-received_at", "-id")
    )
    if (
        len(samples) < 3
        or not 0 <= (now - samples[0].received_at).total_seconds() <= 5
        or (samples[0].received_at - samples[-1].received_at).total_seconds() < 4
    ):
        return False
    for sample in samples:
        data = sample.parsed_payload
        if (
            not isinstance(data, dict)
            or sample.event != "ASSET_STATUS"
            or sample.topic != f"aquapod/test/{stage.controller_id}/status"
            or str(data.get("asset_id")).casefold() != asset
            or str(data.get("controller_id")).casefold()
            != stage.controller_id.casefold()
            or data.get("state") != "RUNNING"
            or data.get("compressor") != "ON"
            or data.get("contactor") != "ON"
            or data.get("fault_active") is not False
            or data.get("feedback_valid", True) is not True
            or data.get("contactor_active", True) is not True
            or data.get("completion_pending", False) is not False
        ):
            return False

    # Do not invent a start time, acknowledge the timed-out request or remove its guard.
    config.current_state = "ON"
    config.start_time = None
    config.end_time = None
    config.save(update_fields=["current_state", "start_time", "end_time", "updated_at"])
    logger.info(
        "Observed running compressor config %s after timeout %s", config.pk, timeout.pk
    )
    return True


def auto_remove_unresolved_records(
    stage=None,
    equipment=None,
    controller_id=None,
    device_id=None,
    before_dt=None,
    exclude_pk=None,
):
    qs = StageBatchEventLog.objects.filter(reason__in=UNRESOLVED_EVENT_REASONS)
    if stage is not None:
        qs = qs.filter(stage=stage)
    if equipment is not None:
        qs = qs.filter(equipment=equipment)
    if controller_id:
        qs = qs.filter(controller_id__iexact=controller_id)
    if device_id:
        qs = qs.filter(device_id__iexact=device_id)
    if before_dt is not None:
        qs = qs.filter(received_at__lte=before_dt)
    if exclude_pk is not None:
        qs = qs.exclude(pk=exclude_pk)
    # Recoverable dosing commands must retain their audit trail.
    for controller in DOSING_CONTROLLERS:
        qs = qs.exclude(
            RECOVERABLE_COMMANDS | PUMP_CONTACTOR_FAULT,
            controller_id__iexact=controller,
        )
    deleted_count, _ = qs.delete()
    return deleted_count


logger = logging.getLogger(__name__)


import time
import functools


def measure_execution(func):
    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        start_ns = time.perf_counter_ns()

        try:
            return func(*args, **kwargs)
        finally:
            elapsed_ns = time.perf_counter_ns() - start_ns
            elapsed_ms = elapsed_ns / 1_000_000

            # logger.info(
            #     "MQTT PERFORMANCE | Handler: %s | Execution Time: %.3f ms",
            #     func.__name__,
            #     elapsed_ms,
            # )
            suppress_print = is_print_suppressed_topic(kwargs.get("topic")) or any(
                isinstance(arg, str) and is_print_suppressed_topic(arg)
                for arg in args[1:]
            )
            if not suppress_print and func.__name__ != "handle_ack_message":
                print(
                    f"\nMQTT PERFORMANCE | "
                    f"Handler: {func.__name__} | "
                    f"Execution Time: {elapsed_ms:.3f} ms\n",
                    flush=True,
                )

    return wrapper


class MQTTService:

    def __init__(self):
        self.client = MQTTClient()
        self._started = False

        # The MQTT network loop invokes handlers synchronously. Isolate command
        # publishing and ACKs from slow telemetry transactions and logging.
        self.command_client = MQTTClient()
        self.publisher = MQTTPublisher(self.command_client)
        self.subscriber = MQTTSubscriber(self.client)
        self.ack_subscriber = MQTTSubscriber(self.command_client)
        self.subscriber.set_message_handler(self.handle_device_message)
        self.ack_subscriber.set_message_handler(self.handle_device_message)
        for topic in dict.fromkeys(MQTT_SUBSCRIPTION_TOPICS):
            subscriber = (
                self.ack_subscriber if topic == WAST_WATER_ACK else self.subscriber
            )
            subscriber.subscribe(topic, qos=1)

    def start(self):
        """Start the MQTT service."""
        if self._started:
            logger.warning("MQTT service is already running.")
            return
        self.command_client.connect()
        try:
            self.client.connect()
        except Exception:
            self.command_client.disconnect()
            raise

        self._started = True
        logger.info(
            "MQTT service started successfully. ACK protocol: boolean-v2 | Source: %s",
            __file__,
        )

    def stop(self):
        """Stop the MQTT service and disconnect from broker."""
        if not self._started:
            return

        try:
            self.client.disconnect()
        finally:
            self.command_client.disconnect()
            self._started = False
        logger.info("MQTT service stopped successfully.")

    # ------------------------------------------------------------------
    # ACK Handler
    # ------------------------------------------------------------------

    @measure_execution
    def handle_ack_message(self, topic, payload, controller_id, received_at=None):

        from django.core.cache import cache

        topic_parts = str(topic or "").strip("/").split("/")

        if len(topic_parts) >= 4 and topic_parts[3] == "completion":
            return self.handle_completion_message(
                topic,
                payload,
                controller_id,
                received_at=received_at,
            )

        if topic_parts != ["aquapod", "test", controller_id, "ack"]:
            logger.warning("ACK topic mismatch | Topic: %s", topic)
            return

        received_at = received_at or timezone.now()

        try:
            data = json.loads(payload) if isinstance(payload, (str, bytes)) else payload

        except (
            json.JSONDecodeError,
            TypeError,
            UnicodeDecodeError,
        ):
            logger.exception(
                "Invalid ACK JSON received from %s",
                controller_id,
            )
            return

        if not isinstance(data, dict):
            logger.warning(
                "ACK payload must be a JSON object | Controller: %s",
                controller_id,
            )
            return

        payload_controller = str(data.get("controller_id") or "").strip()

        controller_code = str(controller_id or "").strip().casefold()

        if (
            not payload_controller
            or not controller_code
            or payload_controller.casefold() != controller_code
        ):
            logger.warning(
                "ACK controller ID mismatch | Expected: %s | Received: %s",
                controller_id,
                payload_controller,
            )
            return

        event = str(data.get("event") or "").strip().upper()

        asset_id = str(data.get("asset_id") or data.get("device_id") or "").strip()

        asset_code = asset_id.casefold()

        device_id = asset_id or None

        command = (
            str(data.get("command") or data.get("acked_command") or "").strip().upper()
        )

        ack_status = str(data.get("status") or "").strip().upper()

        reason = data.get("reason")

        device_date = data.get("date")

        device_time = data.get("time")

        device_timestamp = data.get("timestamp")

        accepted_statuses = {
            "SUCCESS",
            "ACCEPTED",
            "ALREADY_IN_STATE",
        }

        # New firmware sends a boolean; legacy firmware sends status.
        if "accepted" in data:
            ack_accepted = data["accepted"] is True and (
                not ack_status or ack_status in accepted_statuses
            )
        else:
            ack_accepted = ack_status in accepted_statuses

        logger.debug(
            "ACK protocol boolean-v2 | Controller: %s | Command: %s | Raw accepted: %r | Normalized accepted: %s",
            controller_id,
            command,
            data.get("accepted"),
            ack_accepted,
        )

        if not ack_status or not ack_accepted:
            ack_status = "ACCEPTED" if ack_accepted else "REJECTED"

        if not command and event in {
            "ENABLE",
            "ENABLE_ACK",
        }:
            command = "ENABLE"
        elif not command and event in {
            "DISABLE",
            "DISABLE_ACK",
        }:
            command = "DISABLE"

        is_asset_ack = bool(
            asset_id
            and command
            in {
                "ENABLE",
                "DISABLE",
                "ON",
                "OFF",
            }
        )

        controller_datetime = None

        clock_difference_seconds = None

        if device_timestamp not in (None, 0, "0", "") and not isinstance(
            device_timestamp, bool
        ):

            try:
                controller_datetime = datetime.fromtimestamp(
                    float(device_timestamp),
                    tz=timezone.get_current_timezone(),
                )

                clock_difference_seconds = (
                    received_at - controller_datetime
                ).total_seconds()

            except (
                ValueError,
                TypeError,
                OverflowError,
                OSError,
            ):
                logger.warning(
                    "Invalid ACK controller timestamp | "
                    "Controller: %s | Timestamp: %s",
                    controller_id,
                    device_timestamp,
                )

        if clock_difference_seconds is not None and abs(clock_difference_seconds) > 30:
            logger.warning(
                "CONTROLLER CLOCK MISMATCH | "
                "Controller: %s | "
                "Controller Time: %s | "
                "Server Time: %s | "
                "Difference: %.2f seconds",
                controller_id,
                controller_datetime,
                received_at,
                clock_difference_seconds,
            )

        stage = TreatmentStage.objects.filter(
            controller_id__iexact=controller_id,
        ).first()

        if not stage:
            logger.warning(
                "No treatment stage found | Controller: %s",
                controller_id,
            )
            return

        raw_payload = (
            payload if isinstance(payload, str) else json.dumps(data, default=str)
        )

        try:

            with transaction.atomic():

                batch = None

                if not is_asset_ack and event in {
                    "COMMAND_RECEIVED",
                    "COMMAND_REJECTED",
                }:
                    batch = (
                        StageBatch.objects.select_for_update()
                        .filter(
                            stage=stage,
                            status="SENT",
                        )
                        .order_by("-created_at")
                        .first()
                    )

                ack_equipment_id = None
                if is_asset_ack:
                    ack_equipment_id = (
                        StageEquipmentConfig.objects.filter(
                            stage=stage,
                            equipment__code__iexact=asset_id,
                            is_active=True,
                        )
                        .values_list("equipment_id", flat=True)
                        .first()
                    )

                if (
                    is_asset_ack
                    and controller_id == "Controller009"
                    and not ack_equipment_id
                ):
                    from water_quality.telemetry import stage_equipment

                    ack_equipment_id = (
                        stage_equipment(stage)
                        .filter(
                            code=asset_id,
                        )
                        .values_list("pk", flat=True)
                        .first()
                    )

                event_log = StageBatchEventLog.objects.create(
                    stage_batch=batch,
                    stage=stage,
                    equipment_id=ack_equipment_id,
                    controller_id=controller_id,
                    device_id=device_id,
                    topic=topic,
                    message_type="ACK",
                    event=event or command,
                    reason=reason,
                    device_date=device_date,
                    device_time=device_time,
                    raw_payload=raw_payload,
                    parsed_payload=data,
                )

                if is_asset_ack:
                    if (
                        controller_code == "controller009"
                        and command == "ON"
                        and ack_accepted
                        and ack_equipment_id
                    ):
                        from water_quality.telemetry import start_sensing_run

                        start_sensing_run(
                            stage, ack_equipment_id, event_log, received_at
                        )

                    if (
                        ack_equipment_id
                        and ack_accepted
                        and command in {"ENABLE", "DISABLE"}
                    ):
                        StageEquipmentConfig.record_enabled(
                            stage.pk,
                            ack_equipment_id,
                            command == "ENABLE",
                            received_at,
                            "ack",
                        )

                    ack_data = {
                        "topic": topic,
                        "timestamp_source": "DJANGO_SERVER",
                        "controller_id": controller_id,
                        "stage_id": stage.id,
                        "asset_id": asset_id,
                        "command": command,
                        "status": ack_status,
                        "reason": reason,
                        "timestamp": received_at.timestamp(),
                        "controller_timestamp": (
                            controller_datetime.timestamp()
                            if controller_datetime
                            else None
                        ),
                        "controller_datetime": (
                            controller_datetime.isoformat()
                            if controller_datetime
                            else None
                        ),
                        "received_at": received_at.isoformat(),
                        "received_timestamp": (received_at.timestamp()),
                        "clock_difference_seconds": (clock_difference_seconds),
                        "accepted": ack_accepted,
                        "event_log_id": event_log.id,
                        "physical_state_confirmed": False,
                    }

                    cache_key = (
                        f"mqtt_ack:" f"{controller_code}:" f"{command}:" f"{asset_code}"
                    )

                    def cache_asset_ack():
                        logger.debug(
                            "ACK processing | Controller: %s | Asset: %s | Command: %s | "
                            "Received: %s | Delay ms: %.0f",
                            controller_id,
                            asset_id,
                            command,
                            received_at,
                            (timezone.now() - received_at).total_seconds() * 1000,
                        )
                        try:

                            cache.set(
                                cache_key,
                                ack_data,
                                timeout=10,
                            )

                            # =====================================
                            # MANUAL MOTOR ENABLE ACK HANDLING
                            # =====================================

                            if command == "ENABLE" and asset_code.endswith("_motor1"):
                                motor_pending_key = f"manual_motor_pending:{controller_code}:{asset_code}"

                                motor_pending = cache.get(motor_pending_key)
                                motor_exec_id = (
                                    motor_pending.get("manual_execution_id")
                                    if isinstance(motor_pending, dict)
                                    else None
                                )
                                motor_enable_lock_key = f"manual_motor_enable_lock:{controller_code}:{asset_code}:{motor_exec_id}"

                                if (
                                    motor_pending
                                    and motor_exec_id
                                    and cache.add(
                                        motor_enable_lock_key, "1", timeout=10
                                    )
                                ):
                                    motor_ack_success = (
                                        data.get("accepted") is True
                                        and data.get("enabled") is True
                                        and str(data.get("motor", "")).upper() == "OFF"
                                        and str(
                                            data.get("controller_id", "")
                                        ).casefold()
                                        == controller_code
                                        and str(data.get("asset_id", "")).casefold()
                                        == asset_code
                                    )

                                    if not motor_ack_success:
                                        logger.warning(
                                            "MANUAL MOTOR ENABLE ACK FAILED | Asset: %s",
                                            asset_code,
                                        )
                                        if motor_pending.get("manual_execution_id"):
                                            EquipmentManualExecution.objects.filter(
                                                id=motor_pending["manual_execution_id"],
                                                ended_at__isnull=True,
                                            ).update(
                                                action="OFF",
                                                ended_at=received_at,
                                                duration_seconds=0,
                                            )
                                        cache.delete(motor_pending_key)

                                    else:
                                        on_payload = {
                                            "asset_id": motor_pending["asset_id"],
                                            "command": "ON",
                                            "voltage": motor_pending["voltage"],
                                            "duration_sec": motor_pending[
                                                "duration_sec"
                                            ],
                                        }

                                        on_topic = (
                                            f"aquapod/test/{controller_id}/asset/set"
                                        )

                                        # Update the existing execution record before publishing ON.
                                        EquipmentManualExecution.objects.filter(
                                            id=motor_pending["manual_execution_id"]
                                        ).update(action="ON")

                                        # Register active_key before publishing ON so fast ON ACKs
                                        # and periodic STATUS messages see the pending startup state.
                                        active_key = f"manual_motor_active:{controller_code}:{asset_code}"
                                        active_data = dict(motor_pending)
                                        active_data["on_confirmed"] = False
                                        cache.set(
                                            active_key,
                                            active_data,
                                            timeout=motor_pending["duration_sec"] + 300,
                                        )
                                        cache.delete(motor_pending_key)

                                        publish_mqtt_command(
                                            topic=on_topic,
                                            payload=json.dumps(on_payload),
                                            qos=1,
                                        )

                                        logger.info(
                                            "MANUAL MOTOR ON COMMAND PUBLISHED | Asset: %s",
                                            asset_code,
                                        )

                            # =====================================
                            # MANUAL MOTOR ON ACK HANDLING
                            # =====================================

                            if command == "ON" and asset_code.endswith("_motor1"):
                                active_key = f"manual_motor_active:{controller_code}:{asset_code}"

                                motor_active = cache.get(active_key)

                                if motor_active:
                                    motor_on_success = (
                                        data.get("accepted") is True
                                        and str(data.get("motor", "")).upper() == "ON"
                                        and str(
                                            data.get("controller_id", "")
                                        ).casefold()
                                        == controller_code
                                        and str(data.get("asset_id", "")).casefold()
                                        == asset_code
                                    )

                                    if motor_on_success:
                                        on_lock_key = (
                                            f"manual_motor_on_lock:{controller_code}:{asset_code}:"
                                            f"{motor_active.get('manual_execution_id')}"
                                        )
                                        if not motor_active.get(
                                            "on_confirmed"
                                        ) and cache.add(on_lock_key, "1", timeout=10):
                                            updated = (
                                                EquipmentManualExecution.objects.filter(
                                                    id=motor_active[
                                                        "manual_execution_id"
                                                    ],
                                                ).update(
                                                    action="ON",
                                                    started_at=received_at,
                                                    ended_at=None,
                                                    duration_seconds=None,
                                                )
                                            )

                                            if updated:
                                                motor_active["on_confirmed"] = True
                                                motor_active["started_at"] = (
                                                    received_at.isoformat()
                                                )
                                                cache.set(
                                                    active_key,
                                                    motor_active,
                                                    timeout=motor_active["duration_sec"]
                                                    + 300,
                                                )

                                                # Update motor configuration state to ON
                                                StageEquipmentConfig.objects.filter(
                                                    stage__controller_id__iexact=controller_code,
                                                    equipment__code__iexact=asset_code,
                                                ).update(
                                                    current_state="ON",
                                                    start_time=timezone.localtime(
                                                        received_at
                                                    ).time(),
                                                    end_time=None,
                                                )

                                                logger.info(
                                                    "MANUAL MOTOR ON ACK SUCCESS | Asset: %s",
                                                    asset_code,
                                                )

                                            else:
                                                logger.warning(
                                                    "MANUAL MOTOR EXECUTION RECORD NOT UPDATED | Asset: %s",
                                                    asset_code,
                                                )

                                    else:
                                        motor_already_running = (
                                            bool(motor_active.get("on_confirmed"))
                                            or str(data.get("motor", ""))
                                            .strip()
                                            .upper()
                                            == "ON"
                                            or str(data.get("reason", ""))
                                            .strip()
                                            .upper()
                                            == "MOTOR_RUNNING"
                                        )
                                        if motor_already_running:
                                            if not motor_active.get("on_confirmed"):
                                                motor_active["on_confirmed"] = True
                                                cache.set(
                                                    active_key,
                                                    motor_active,
                                                    timeout=motor_active["duration_sec"]
                                                    + 300,
                                                )
                                            logger.info(
                                                "MANUAL MOTOR ON ACK IGNORED (ALREADY RUNNING) | Asset: %s | Reason: %s",
                                                asset_code,
                                                data.get("reason"),
                                            )
                                        else:
                                            logger.warning(
                                                "MANUAL MOTOR ON ACK FAILED | Asset: %s",
                                                asset_code,
                                            )
                                            EquipmentManualExecution.objects.filter(
                                                id=motor_active["manual_execution_id"],
                                                ended_at__isnull=True,
                                            ).update(
                                                action="OFF",
                                                ended_at=received_at,
                                                duration_seconds=0,
                                            )
                                            cache.delete(active_key)

                            # =====================================
                            # MANUAL MOTOR OFF ACK
                            # =====================================

                            if command == "OFF" and asset_code.endswith("_motor1"):

                                pending_key = f"manual_motor_off_pending:{controller_code}:{asset_code}"

                                motor_pending = cache.get(pending_key)

                                if motor_pending:
                                    off_ack_success = (
                                        data.get("accepted") is True
                                        and str(data.get("motor", "")).upper() == "OFF"
                                        and str(
                                            data.get("controller_id", "")
                                        ).casefold()
                                        == controller_code
                                        and str(data.get("asset_id", "")).casefold()
                                        == asset_code
                                    )

                                    if off_ack_success:
                                        motor_pending["off_ack_received"] = True

                                        cache.set(
                                            pending_key,
                                            motor_pending,
                                            timeout=300,
                                        )

                                        logger.info(
                                            "MANUAL MOTOR OFF ACK RECEIVED | Asset: %s",
                                            asset_code,
                                        )
                                    else:
                                        cache.delete(pending_key)
                                        logger.warning(
                                            "MANUAL MOTOR OFF ACK FAILED | Asset: %s",
                                            asset_code,
                                        )
                            if command == "ENABLE" and ack_accepted:
                                legacy_key = f"mqtt_ack:ENABLE:" f"{asset_code}"

                                cache.set(
                                    legacy_key,
                                    ack_status,
                                    timeout=10,
                                )

                            summary = (
                                f"{command} ACK | {controller_id} | {asset_id} | "
                                f"{ack_status} | id={event_log.id}"
                            )
                            if reason and reason != ack_status:
                                summary += f" | reason={reason}"
                            summary = " ".join(summary.splitlines())
                            if ack_accepted:
                                logger.debug("%s", summary)
                            else:
                                logger.warning("%s", summary)

                        except Exception:

                            logger.exception(
                                "Failed to cache asset ACK | "
                                "Controller: %s | "
                                "Asset: %s | "
                                "Command: %s",
                                controller_id,
                                asset_id,
                                command,
                            )

                    transaction.on_commit(cache_asset_ack)

                    return

                if not batch:

                    logger.info(
                        "ACK stored without matching batch | "
                        "Controller: %s | "
                        "Event Log ID: %s",
                        controller_id,
                        event_log.id,
                    )

                    return

                if event == "COMMAND_RECEIVED" and batch.status == "SENT":

                    batch.status = "PENDING"

                    batch.save(
                        update_fields=[
                            "status",
                            "updated_at",
                        ]
                    )

                    logger.info(
                        "STAGE BATCH UPDATED | " "Batch: %s | SENT -> PENDING",
                        batch.batch_number,
                    )

                elif event == "COMMAND_REJECTED" and batch.status == "SENT":

                    batch.status = "REJECTED"

                    batch.save(
                        update_fields=[
                            "status",
                            "updated_at",
                        ]
                    )

                    logger.warning(
                        "STAGE BATCH REJECTED | " "Batch: %s | Reason: %s",
                        batch.batch_number,
                        reason,
                    )

                logger.info(
                    "ACK STORED | "
                    "Event Log ID: %s | "
                    "Batch: %s | "
                    "Event: %s | "
                    "Reason: %s | "
                    "Received At: %s",
                    event_log.id,
                    batch.batch_number,
                    event,
                    reason,
                    received_at,
                )

        except Exception:

            logger.exception(
                "ACK PROCESSING FAILED | "
                "Controller: %s | "
                "Asset: %s | "
                "Command: %s",
                controller_id,
                asset_id,
                command,
            )

    @measure_execution
    def handle_completion_message(
        self, topic, payload, controller_id, received_at=None
    ):

        import json
        from django.core.cache import cache
        from django.utils.dateparse import parse_datetime

        from django.db import transaction
        from django.utils import timezone

        from equipment.models import EquipmentManualExecution

        from treatment_process.models import (
            TreatmentStage,
            StageEquipmentConfig,
            StageBatch,
            StageBatchEquipmentExecution,
            StageBatchEventLog,
        )

        received_at = received_at or timezone.now()

        try:
            data = json.loads(payload) if isinstance(payload, (str, bytes)) else payload

        except (ValueError, TypeError, UnicodeDecodeError):
            logger.exception(
                "Invalid completion payload | Controller: %s",
                controller_id,
            )
            return

        if not isinstance(data, dict):
            return

        controller_id = str(controller_id or "").strip()

        payload_controller = str(data.get("controller_id") or "").strip()

        asset_id = str(data.get("asset_id") or "").strip()

        event = str(data.get("event") or "").strip().upper()

        if (
            not controller_id
            or not asset_id
            or payload_controller.casefold() != controller_id.casefold()
        ):
            logger.warning(
                "Invalid completion identity | Controller: %s",
                controller_id,
            )
            return

        completion_timestamp = data.get("completion_timestamp")

        duration = data.get("total_running_sec")

        duration_valid = (
            data.get("timing_valid") is True
            and type(duration) is int
            and 0 <= duration <= 2147483647
        )

        try:

            with transaction.atomic():

                stage = TreatmentStage.objects.filter(
                    controller_id__iexact=controller_id
                ).first()

                if not stage:
                    logger.warning(
                        "Completion stage not found | Controller: %s",
                        controller_id,
                    )
                    return

                config = (
                    StageEquipmentConfig.objects.select_for_update()
                    .filter(
                        stage=stage,
                        equipment__code__iexact=asset_id,
                    )
                    .first()
                )

                if not config:
                    logger.warning(
                        "Completion configuration not found | Asset: %s",
                        asset_id,
                    )
                    return

                equipment = config.equipment

                controller_code = controller_id.casefold()
                asset_code = asset_id.casefold()
                motor_pending_key = (
                    f"manual_motor_pending:{controller_code}:{asset_code}"
                )
                motor_active_key = f"manual_motor_active:{controller_code}:{asset_code}"
                motor_off_pending_key = (
                    f"manual_motor_off_pending:{controller_code}:{asset_code}"
                )
                is_motor_off_completion = (
                    asset_code.endswith("_motor1")
                    and event in {"PROCESS_COMPLETED", "PROCESS_ABORTED"}
                    and str(data.get("motor", "")).strip().upper() == "OFF"
                )

                def _clear_motor_completion_cache(
                    keys=(
                        motor_pending_key,
                        motor_active_key,
                        motor_off_pending_key,
                    ),
                ):
                    for k in keys:
                        cache.delete(k)

                duplicate = StageBatchEventLog.objects.filter(
                    stage=stage,
                    controller_id__iexact=controller_id,
                    device_id__iexact=asset_id,
                    message_type="COMPLETION",
                    event=event,
                    parsed_payload=data,
                    reason__in=[
                        "DEVICE_REPORTED_IDLE",
                        "EXECUTION_CLOSED_DURATION_VERIFIED",
                        "EXECUTION_CLOSED_DURATION_UNVERIFIED",
                    ],
                ).exists()

                if duplicate:
                    if is_motor_off_completion:
                        motor_active = cache.get(motor_active_key)
                        motor_off_pending = cache.get(motor_off_pending_key)
                        cached_manual_id = (
                            data.get("manual_execution_id")
                            or (
                                motor_off_pending.get("manual_execution_id")
                                if isinstance(motor_off_pending, dict)
                                else None
                            )
                            or (
                                motor_active.get("manual_execution_id")
                                if isinstance(motor_active, dict)
                                else None
                            )
                        )
                        if cached_manual_id:
                            manual_exec = (
                                _physical_manual_executions()
                                .select_for_update()
                                .filter(
                                    id=cached_manual_id,
                                    equipment=equipment,
                                    stage=stage,
                                )
                                .first()
                            )
                            if manual_exec and (
                                manual_exec.action != "OFF"
                                or manual_exec.ended_at is None
                                or (
                                    duration_valid
                                    and manual_exec.duration_seconds != duration
                                )
                            ):
                                if manual_exec.ended_at is None or (
                                    duration_valid
                                    and duration > 0
                                    and manual_exec.duration_seconds in (None, 0)
                                ):
                                    manual_exec.ended_at = received_at
                                manual_exec.duration_seconds = (
                                    duration
                                    if duration_valid
                                    else max(
                                        0,
                                        int(
                                            (
                                                received_at - manual_exec.started_at
                                            ).total_seconds()
                                        ),
                                    )
                                )
                                manual_exec.action = "OFF"
                                manual_exec.save(
                                    update_fields=[
                                        "action",
                                        "ended_at",
                                        "duration_seconds",
                                    ]
                                )
                        if config.current_state != "OFF":
                            config.current_state = "OFF"
                            config.end_time = timezone.localtime(received_at).time()
                            config.save(
                                update_fields=[
                                    "current_state",
                                    "end_time",
                                    "updated_at",
                                ]
                            )
                        transaction.on_commit(_clear_motor_completion_cache)
                    logger.info(
                        "Duplicate completion ignored | Asset: %s",
                        asset_id,
                    )
                    return

                # QoS 1 may redeliver the same unresolved completion. Limit
                # deduplication to a short window: uptime values can repeat after reboot.
                from datetime import timedelta

                has_open_execution = (
                    config.current_state != "OFF"
                    or _physical_manual_executions()
                    .filter(
                        stage=stage,
                        equipment=equipment,
                        action="ON",
                        ended_at__isnull=True,
                    )
                    .exists()
                    or StageBatchEquipmentExecution.objects.filter(
                        stage_batch__stage=stage,
                        equipment=equipment,
                        status="RUNNING",
                        completed_at__isnull=True,
                    ).exists()
                )

                if (
                    not has_open_execution
                    and StageBatchEventLog.objects.filter(
                        stage=stage,
                        equipment=equipment,
                        controller_id__iexact=controller_id,
                        device_id__iexact=asset_id,
                        message_type="COMPLETION",
                        event=event,
                        parsed_payload=data,
                        reason__in=[
                            "RECONCILIATION_REQUIRED",
                            "EXECUTION_RECONCILIATION_REQUIRED",
                        ],
                        received_at__gte=received_at - timedelta(seconds=2),
                    ).exists()
                ):
                    if is_motor_off_completion:
                        transaction.on_commit(_clear_motor_completion_cache)
                    logger.info(
                        "Duplicate unresolved completion ignored | Asset: %s", asset_id
                    )
                    return

                event_log = StageBatchEventLog.objects.create(
                    stage=stage,
                    equipment=equipment,
                    controller_id=controller_id,
                    device_id=asset_id,
                    topic=topic,
                    message_type="COMPLETION",
                    event=event,
                    reason="EXECUTION_RECONCILIATION_REQUIRED",
                    raw_payload=(
                        payload.decode("utf-8")
                        if isinstance(payload, bytes)
                        else payload if isinstance(payload, str) else json.dumps(data)
                    ),
                    parsed_payload=data,
                )

                logger.info(
                    "COMPLETION STORED | Asset: %s | "
                    "Event: %s | Duration: %s | Event ID: %s",
                    asset_id,
                    event,
                    duration,
                    event_log.id,
                )

                if controller_code == "controller009" and event in {
                    "PUMP_COMPLETED",
                    "SENSOR_COMPLETED",
                }:
                    from water_quality.telemetry import complete_sensing_run

                    complete_sensing_run(config, event_log, received_at)
                    return

                if event not in {
                    "PROCESS_ABORTED",
                    "PROCESS_COMPLETED",
                }:
                    return

                manual_execution_id = data.get("manual_execution_id")

                batch_execution_id = data.get("batch_execution_id")

                on_key = f"mqtt_pending:{controller_code}:{asset_code}"
                off_key = f"{on_key}:OFF"
                state_key = f"mqtt_state_timestamp:{controller_code}:{asset_code}"
                pending_on = cache.get(on_key)
                pending_off = cache.get(off_key)
                last_state = cache.get(state_key)

                # =====================================
                # MANUAL MOTOR COMPLETION CORRELATION
                # =====================================

                motor_active = None
                motor_off_pending = None

                if is_motor_off_completion:
                    motor_active = cache.get(motor_active_key)
                    motor_off_pending = cache.get(motor_off_pending_key)
                    transaction.on_commit(_clear_motor_completion_cache)

                    if not manual_execution_id and motor_off_pending:
                        manual_execution_id = motor_off_pending.get(
                            "manual_execution_id"
                        )

                    if not manual_execution_id and motor_active:
                        manual_execution_id = motor_active.get("manual_execution_id")

                def matches(record, command):
                    return (
                        isinstance(record, dict)
                        and record.get("request_id")
                        and record.get("command") == command
                        and record.get("config_id") == config.id
                        and record.get("stage_id") == stage.id
                        and record.get("equipment_id") == equipment.id
                        and str(record.get("controller_id", "")).casefold()
                        == controller_code
                        and str(record.get("asset_id", "")).casefold() == asset_code
                    )

                def sent_at(record, field):
                    try:
                        value = parse_datetime(record.get(field) or "")
                        return value if value and timezone.is_aware(value) else None
                    except (ValueError, TypeError):
                        return None

                now_ts = received_at.timestamp()
                try:
                    completed_ts = (
                        float(completion_timestamp)
                        if completion_timestamp not in (None, "", 0)
                        and not isinstance(completion_timestamp, bool)
                        else now_ts
                    )
                except (ValueError, TypeError, OverflowError):
                    completed_ts = now_ts

                off_sent = (
                    sent_at(pending_off, "off_sent_at")
                    if matches(pending_off, "OFF")
                    else None
                )

                # Confirm physical OFF from recent STATUS cache or explicit OFF fields in COMPLETION.
                physical_off = False
                if isinstance(last_state, dict) and last_state.get("state") == "OFF":
                    try:
                        state_ts = float(last_state["timestamp"])
                        if -5 <= now_ts - state_ts <= 30 and (
                            off_sent is None or state_ts >= off_sent.timestamp() - 1
                        ):
                            physical_off = True
                    except (ValueError, TypeError, KeyError, OverflowError):
                        physical_off = False

                if not physical_off:
                    reported_output = (
                        str(
                            data.get("pump")
                            or data.get("motor")
                            or data.get("compressor")
                            or data.get("stepper")
                            or data.get("stepper_motor")
                            or data.get("valve")
                            or ""
                        )
                        .strip()
                        .upper()
                    )
                    contactor_ok = (
                        "contactor" not in data
                        or str(data.get("contactor") or "").strip().upper() == "OFF"
                    )
                    completion_reason = str(data.get("reason") or "").strip().upper()
                    if (
                        reported_output == "OFF"
                        and contactor_ok
                        and (
                            off_sent is not None
                            or completion_reason in {"DURATION_COMPLETED", "MANUAL_OFF"}
                            or event == "PROCESS_ABORTED"
                        )
                    ):
                        physical_off = True

                linked_off = bool(
                    physical_off
                    and off_sent
                    and off_sent.timestamp() <= completed_ts + 1
                    and pending_off.get("log_id")
                    and pending_off.get("phase")
                    in {"OFF_SENT", "OFF_ACKNOWLEDGED", "OFF_ACK_TIMEOUT"}
                    and (
                        not pending_on
                        or (
                            matches(pending_on, "ON")
                            and pending_on.get("superseded_by_off") is True
                            and pending_on.get("superseded_by_request_id")
                            == pending_off.get("request_id")
                        )
                    )
                )
                if not manual_execution_id and not batch_execution_id and linked_off:
                    manual_execution_id = pending_off["log_id"]

                if not manual_execution_id and not batch_execution_id and physical_off:
                    open_batch_exec = (
                        StageBatchEquipmentExecution.objects.select_for_update()
                        .filter(
                            equipment=equipment,
                            stage_batch__stage=stage,
                            status="RUNNING",
                            completed_at__isnull=True,
                        )
                        .order_by("-started_at", "-id")
                        .first()
                    )
                    if open_batch_exec:
                        batch_execution_id = open_batch_exec.id
                    else:
                        open_manual_exec = (
                            _physical_manual_executions()
                            .select_for_update()
                            .filter(
                                equipment=equipment,
                                stage=stage,
                                action="ON",
                                ended_at__isnull=True,
                            )
                            .order_by("-started_at", "-id")
                            .first()
                        )
                        if open_manual_exec:
                            manual_execution_id = open_manual_exec.id

                manual_execution = None
                batch_execution = None

                if manual_execution_id:

                    manual_qs = (
                        _physical_manual_executions()
                        .select_for_update()
                        .filter(
                            id=manual_execution_id,
                            equipment=equipment,
                            stage=stage,
                        )
                    )
                    if not is_motor_off_completion:
                        manual_qs = manual_qs.filter(action="ON")
                    manual_execution = manual_qs.first()

                if batch_execution_id:

                    batch_execution = (
                        StageBatchEquipmentExecution.objects.select_for_update()
                        .filter(
                            id=batch_execution_id,
                            equipment=equipment,
                            stage_batch__stage=stage,
                            status="RUNNING",
                            completed_at__isnull=True,
                        )
                        .first()
                    )

                # Completion is not independent physical feedback unless confirmed OFF.
                if not physical_off:
                    logger.warning(
                        "COMPLETION awaiting verified OFF | Asset: %s | Event ID: %s",
                        asset_id,
                        event_log.id,
                    )
                    return

                if manual_execution:

                    if manual_execution.started_at > received_at:
                        return
                    if completed_ts < manual_execution.started_at.timestamp() - 1:
                        return
                    if manual_execution.ended_at is None or (
                        is_motor_off_completion
                        and duration_valid
                        and duration > 0
                        and manual_execution.duration_seconds in (None, 0)
                    ):
                        manual_execution.ended_at = received_at

                    manual_execution.duration_seconds = (
                        duration
                        if duration_valid
                        else max(
                            0,
                            int(
                                (
                                    received_at - manual_execution.started_at
                                ).total_seconds()
                            ),
                        )
                    )
                    manual_execution.action = "OFF"

                    manual_execution.save(
                        update_fields=[
                            "action",
                            "ended_at",
                            "duration_seconds",
                        ]
                    )

                # Close any remaining open manual execution for this asset once physical OFF is confirmed.
                remaining_open = list(
                    EquipmentManualExecution.objects.select_for_update().filter(
                        stage=stage,
                        equipment=equipment,
                        action="ON",
                        ended_at__isnull=True,
                        started_at__lte=received_at,
                    )
                )
                for open_exec in remaining_open:
                    open_exec.ended_at = received_at
                    open_exec.action = "OFF"
                    open_exec.duration_seconds = (
                        duration
                        if duration_valid
                        else max(
                            0,
                            int((received_at - open_exec.started_at).total_seconds()),
                        )
                    )
                    open_exec.save(
                        update_fields=["action", "ended_at", "duration_seconds"]
                    )

                # =====================================
                # MANUAL MOTOR COMPLETION CONFIG UPDATE
                # =====================================

                if is_motor_off_completion:
                    config.current_state = "OFF"
                    config.end_time = timezone.localtime(received_at).time()

                    config.save(
                        update_fields=[
                            "current_state",
                            "end_time",
                            "updated_at",
                        ]
                    )

                    logger.info(
                        "MANUAL MOTOR CONFIG UPDATED TO OFF | "
                        "Event: %s | Reason: %s | Config ID: %s",
                        event,
                        data.get("reason"),
                        config.id,
                    )

                if batch_execution:

                    if (
                        not batch_execution.started_at
                        or completed_ts < batch_execution.started_at.timestamp() - 1
                    ):
                        return
                    batch_execution.completed_at = received_at

                    batch_execution.end_event = event

                    batch_execution.status = (
                        "STOPPED" if event == "PROCESS_ABORTED" else "COMPLETED"
                    )

                    batch_execution.remarks = (
                        "Controller completion received."
                        if duration_valid
                        else "Controller duration is unverified."
                    )

                    update_fields = [
                        "completed_at",
                        "end_event",
                        "status",
                        "remarks",
                        "updated_at",
                    ]

                    if duration_valid:
                        batch_execution.duration_seconds = duration
                        update_fields.append("duration_seconds")

                    batch_execution.save(update_fields=update_fields)

                    event_log.stage_batch_id = batch_execution.stage_batch_id

                # Ensure StageEquipmentConfig is set to OFF when no newer execution is active.
                newer_manual = (
                    _physical_manual_executions()
                    .filter(
                        stage=stage,
                        equipment=equipment,
                        action="ON",
                        ended_at__isnull=True,
                    )
                    .exists()
                )
                active_batch_exec = StageBatchEquipmentExecution.objects.filter(
                    stage_batch__stage=stage,
                    equipment=equipment,
                    status="RUNNING",
                ).exists()
                if not newer_manual and not active_batch_exec:
                    if config.current_state != "OFF":
                        config.current_state = "OFF"
                        config.end_time = timezone.localtime(received_at).time()
                        config.save(
                            update_fields=["current_state", "end_time", "updated_at"]
                        )
                    records = []
                    if matches(pending_off, "OFF") and pending_off.get("request_id"):
                        records.append((off_key, pending_off["request_id"]))
                    if (
                        matches(pending_on, "ON")
                        and pending_on.get("request_id")
                        and (
                            not pending_off
                            or pending_on.get("superseded_by_off") is True
                        )
                    ):
                        records.append((on_key, pending_on["request_id"]))

                    if records:

                        def finalize_completion(records=tuple(records)):
                            with transaction.atomic():
                                StageEquipmentConfig.objects.select_for_update().get(
                                    pk=config.pk
                                )
                                for key, request_id in records:
                                    current = cache.get(key)
                                    if (
                                        isinstance(current, dict)
                                        and current.get("request_id") == request_id
                                    ):
                                        cache.delete(key)

                        transaction.on_commit(finalize_completion)

                event_log.reason = (
                    "EXECUTION_CLOSED_DURATION_VERIFIED"
                    if duration_valid
                    else "EXECUTION_CLOSED_DURATION_UNVERIFIED"
                )

                event_log.save(
                    update_fields=[
                        "stage_batch",
                        "reason",
                    ]
                )

                # Clear any prior unresolved completion/command markers for this asset if no open execution remains.
                if not newer_manual and not active_batch_exec:
                    removed = auto_remove_unresolved_records(
                        stage=stage,
                        equipment=equipment,
                        before_dt=received_at,
                        exclude_pk=event_log.pk,
                    )
                    if removed:
                        logger.info(
                            "COMPLETION AUTO REMOVED UNRESOLVED | Asset: %s | Removed: %s",
                            asset_id,
                            removed,
                        )

                logger.info(
                    "COMPLETION EXECUTION CLOSED | "
                    "Controller: %s | Asset: %s | "
                    "Duration: %s | Timestamp: %s",
                    controller_id,
                    asset_id,
                    duration if duration_valid else "UNVERIFIED",
                    completion_timestamp,
                )

        except Exception:

            logger.exception(
                "Completion processing failed | " "Controller: %s | Asset: %s",
                controller_id,
                asset_id,
            )

    # ------------------------------------------------------------------
    # STATUS Handler
    # ------------------------------------------------------------------
    @measure_execution
    def handle_heartbeat_message(self, payload, controller_id, received_at=None):
        """
        Process controller heartbeat and refresh its Redis TTL.
        Heartbeats are not stored individually in the database.
        """
        try:
            data = json.loads(payload) if isinstance(payload, (str, bytes)) else payload

            if not isinstance(data, dict):
                logger.warning(
                    "Invalid heartbeat payload | Controller: %s",
                    controller_id,
                )
                return

            payload_controller = str(data.get("controller_id", "")).strip()

            heartbeat = (
                str(data.get("Heartbeat") or data.get("heartbeat") or "")
                .strip()
                .upper()
            )

            if payload_controller.casefold() != controller_id.casefold():
                logger.warning(
                    "Heartbeat controller mismatch | Topic: %s | Payload: %s",
                    controller_id,
                    payload_controller,
                )
                return

            if controller_id == "Controller009":
                from .heartbeat import store_sensing_heartbeat

                store_sensing_heartbeat(data, heartbeat, received_at or timezone.now())

            if heartbeat not in {"ALIVE", "FAULT"}:
                logger.warning(
                    "Invalid heartbeat state | Controller: %s | State: %s",
                    controller_id,
                    heartbeat,
                )
                return

            stage = TreatmentStage.objects.filter(
                controller_id__iexact=controller_id,
                is_active=True,
            ).first()

            if not stage:
                logger.warning(
                    "No active treatment stage found | Controller: %s",
                    controller_id,
                )
                return

            redis_key = f"iocl:controller:heartbeat:{controller_id.casefold()}"
            prev_heartbeat = redis_bus.client.get(redis_key)

            # Refresh heartbeat TTL using configured timeout.
            redis_bus.client.set(
                redis_key,
                heartbeat,
                ex=CONTROLLER_HEARTBEAT_TIMEOUT_SECONDS,
            )

            target = (
                "ONLINE"
                if controller_is_online(controller_id, heartbeat)
                else "OFFLINE"
            )
            stage_updated = 0
            if stage.controller_status != target:
                stage_updated = (
                    TreatmentStage.objects.filter(pk=stage.pk)
                    .exclude(controller_status=target)
                    .update(controller_status=target)
                )

            if heartbeat == "ALIVE":
                updated_configs = StageEquipmentConfig.objects.filter(
                    stage_id=stage.pk,
                    is_active=True,
                    status="INACTIVE",
                ).update(status="ACTIVE")

                if (
                    stage_updated > 0
                    or prev_heartbeat == "FAULT"
                    or updated_configs > 0
                ):
                    logger.info(
                        "CONTROLLER ONLINE | Stage: %s | Activated Configurations: %s",
                        stage.name,
                        updated_configs,
                    )
            elif stage_updated > 0:
                logger.info(
                    "CONTROLLER %s (FAULT HEARTBEAT) | Stage: %s",
                    target,
                    stage.name,
                )

        except redis.RedisError:
            logger.exception(
                "Redis error while processing heartbeat | Controller: %s",
                controller_id,
            )

        except Exception:
            logger.exception(
                "Error processing heartbeat | Controller: %s",
                controller_id,
            )

    # ------------------------------------------------------------------
    # STATUS Handler
    # ------------------------------------------------------------------

    def _store_unverified_status(
        self, topic, data, controller_id, event, device_id, reason
    ):
        """Keep reported telemetry separate from verified physical state."""
        try:
            stage = TreatmentStage.objects.filter(
                controller_id__iexact=controller_id, is_active=True
            ).first()
            if not stage:
                return
            mapping = (
                StageEquipmentConfig.objects.filter(
                    stage=stage, equipment__code__iexact=device_id, is_active=True
                ).first()
                if device_id
                else None
            )
            StageBatchEventLog.objects.create(
                stage=stage,
                equipment_id=mapping.equipment_id if mapping else None,
                controller_id=controller_id,
                device_id=device_id,
                topic=topic,
                message_type="STATUS",
                event=event,
                state=data.get("state"),
                reason=reason,
                raw_payload=json.dumps(data),
                parsed_payload=data,
            )
            logger.warning(
                "STATUS UNVERIFIED | Controller: %s | Asset: %s | Reason: %s",
                controller_id,
                device_id,
                reason,
            )
        except Exception:
            logger.exception("Failed to store unverified STATUS")

    def _store_server_received_telemetry(self, data, controller_id, event, received_at):
        """Record reported state using Django time, never as verified feedback."""
        from django.core.cache import cache

        stage = TreatmentStage.objects.filter(
            controller_id__iexact=controller_id, is_active=True
        ).first()
        if not stage:
            logger.warning(
                "TELEMETRY SKIPPED | No active stage | Controller: %s", controller_id
            )
            return
        assets = data.get("assets") if event == "SYSTEM_STATUS" else [data]
        if not isinstance(assets, list):
            return
        for asset in assets:
            if not isinstance(asset, dict):
                continue
            asset_id = str(
                asset.get("asset_id") or asset.get("device_id") or ""
            ).strip()
            if not asset_id:
                continue
            config = StageEquipmentConfig.objects.filter(
                stage=stage, equipment__code__iexact=asset_id, is_active=True
            ).first()
            if not config:
                # Registered stage membership permits reported telemetry only.
                # Never create or activate configurations from MQTT messages.
                equipment_ids = list(
                    stage.equipments.filter(
                        code__iexact=asset_id, is_active=True, user_id=stage.user_id
                    ).values_list("pk", flat=True)[:2]
                )
                if len(equipment_ids) != 1:
                    logger.warning(
                        "TELEMETRY SKIPPED | Mapping count: %s | Controller: %s | Asset: %s",
                        len(equipment_ids),
                        controller_id,
                        asset_id,
                    )
                    continue
                if (
                    TreatmentStage.objects.filter(
                        controller_id__iexact=controller_id
                    ).count()
                    != 1
                ):
                    logger.warning(
                        "TELEMETRY SKIPPED | Ambiguous controller: %s", controller_id
                    )
                    continue
                config = StageEquipmentConfig.objects.filter(
                    stage=stage, equipment_id=equipment_ids[0]
                ).first()
            key = (
                f"mqtt_reported_state:{controller_id.casefold()}:{asset_id.casefold()}"
            )
            state = str(asset.get("state") or "").strip().upper()
            output = (
                str(
                    asset.get("pump")
                    or asset.get("Inlet_Pump")
                    or asset.get("Outlet_Pump")
                    or asset.get("motor")
                    or asset.get("compressor")
                    or asset.get("stepper")
                    or asset.get("stepper_motor")
                    or ""
                )
                .strip()
                .upper()
            )
            valve_output = str(asset.get("valve") or "").strip().upper()
            contactor = str(asset.get("contactor") or "").strip().upper()
            level_state = str(asset.get("level") or "").strip().upper()
            enabled_flag = asset.get("enabled")
            reported_output_state = None
            if output == contactor == "ON" and state in {"ON", "RUNNING"}:
                reported_output_state = "ON"
            elif output == contactor == "OFF" and state in {"OFF", "IDLE", "STOPPED"}:
                reported_output_state = "OFF"
            elif (
                not output
                and not contactor
                and (valve_output or "enabled" in asset or level_state)
            ):
                if valve_output in {"ON", "OPEN"} or (
                    not valve_output and enabled_flag is True
                ):
                    reported_output_state = "ON"
                elif (
                    valve_output in {"OFF", "CLOSE", "CLOSED"}
                    or enabled_flag is False
                    or level_state == "DISABLED"
                ):
                    reported_output_state = "OFF"
            cache.set(
                key,
                {
                    "controller_id": controller_id,
                    "asset_id": asset_id,
                    "config_id": config.id if config else None,
                    "event": event,
                    "received_at": received_at.isoformat(),
                    "received_timestamp": received_at.timestamp(),
                    "timestamp_source": "DJANGO_SERVER_RECEIPT",
                    "reported_state": asset.get("state"),
                    "reported_output_state": reported_output_state,
                    "device_timestamp": data.get("timestamp"),
                    "feedback_valid": asset.get("feedback_valid"),
                    "pump": asset.get("pump"),
                    "motor": asset.get("motor"),
                    "valve": asset.get("valve"),
                    "contactor": asset.get("contactor"),
                    "enabled": enabled_flag,
                    "level": asset.get("level"),
                    "physical_state_confirmed": False,
                    "payload": asset,
                },
                timeout=15,
            )
            if config and asset.get("feedback_valid") is not False:
                StageEquipmentConfig.record_enabled(
                    stage.pk,
                    config.equipment_id,
                    enabled_flag,
                    received_at,
                    "telemetry",
                )
            logger.info(
                "REPORTED TELEMETRY CACHED | Controller: %s | Asset: %s | Key: %s | Config: %s",
                controller_id,
                asset_id,
                cache.make_key(key),
                config.id if config else None,
            )

    @measure_execution
    def handle_status_message(self, topic, payload, controller_id, received_at=None):

        status_received_at = received_at or timezone.now()

        from django.core.cache import cache
        from django.utils.dateparse import parse_datetime
        from django.contrib.auth import get_user_model

        # =====================================================
        # 1. VALIDATE PAYLOAD
        # =====================================================

        try:

            data = json.loads(payload) if isinstance(payload, (str, bytes)) else payload

        except (json.JSONDecodeError, TypeError, UnicodeDecodeError):

            logger.exception(
                "Invalid STATUS JSON from %s",
                controller_id,
            )

            return

        if not isinstance(data, dict):

            logger.warning("STATUS payload must be a JSON object")

            return

        # =====================================================
        # 2. VALIDATE CONTROLLER
        # =====================================================

        payload_controller = str(data.get("controller_id") or "").strip()

        if (
            not payload_controller
            or payload_controller.casefold() != controller_id.casefold()
        ):

            logger.warning(
                "STATUS controller ID mismatch | "
                "Topic Controller: %s | Payload Controller: %s",
                controller_id,
                payload_controller,
            )

            return

        # =====================================================
        # 3. GET EVENT DETAILS
        # =====================================================

        event = str(data.get("event") or "").strip().upper()

        device_id = str(data.get("asset_id") or data.get("device_id") or "").strip()

        if not event:

            logger.warning(
                "STATUS event is missing from %s",
                controller_id,
            )

            return

        # =====================================================
        # 4. GET DEVICE TIMESTAMP
        # =====================================================

        # Server receipt telemetry is independent of the firmware clock.
        try:
            self._store_server_received_telemetry(
                data, controller_id, event, status_received_at
            )
        except Exception:
            logger.exception("Failed to cache reported STATUS telemetry")

        # Keep independent freshness checks for physical state and restart safety.
        device_datetime = None

        timestamp = data.get("timestamp")

        if timestamp not in (None, 0, "0", "") and not isinstance(timestamp, bool):

            try:

                device_datetime = datetime.fromtimestamp(
                    float(timestamp),
                    tz=timezone.get_current_timezone(),
                )

            except (
                ValueError,
                TypeError,
                OverflowError,
                OSError,
            ):

                logger.warning(
                    "Invalid Unix timestamp | " "Controller: %s | Timestamp: %s",
                    controller_id,
                    timestamp,
                )

        if device_datetime is None and data.get("date") and data.get("time"):

            try:

                device_datetime = datetime.strptime(
                    f"{data.get('date')} {data.get('time')}",
                    "%Y-%m-%d %H:%M:%S",
                )

                if timezone.is_naive(device_datetime):

                    device_datetime = timezone.make_aware(
                        device_datetime,
                        timezone.get_current_timezone(),
                    )

            except (ValueError, TypeError):

                logger.warning(
                    "Invalid device date/time | " "Date: %s | Time: %s",
                    data.get("date"),
                    data.get("time"),
                )

        # Clockless or stale-RTC telemetry uses server receipt time with strict
        # command/state validation below instead of being dropped altogether.
        clockless = device_datetime is None or data.get("rtc_valid") is False
        stale_rtc = False
        if not clockless:
            age = (status_received_at - device_datetime).total_seconds()
            if not -5 <= age <= 30:
                stale_rtc = True

        effective_clockless = clockless or stale_rtc
        effective_datetime = (
            status_received_at if effective_clockless else device_datetime
        )

        received_time = timezone.localtime(status_received_at).time()

        # =====================================================
        # 6. GET TREATMENT STAGE
        # =====================================================

        stage = TreatmentStage.objects.filter(
            controller_id__iexact=controller_id,
        ).first()

        if not stage:

            logger.warning(
                "No treatment stage found for %s",
                controller_id,
            )

            return

        # =====================================================
        # 7. GET EQUIPMENT
        # =====================================================

        equipment = None

        if device_id:

            mapping = (
                StageEquipmentConfig.objects.select_related("equipment")
                .filter(
                    stage=stage,
                    equipment__code__iexact=device_id,
                    is_active=True,
                )
                .first()
            )

            equipment = mapping.equipment if mapping else None

        # =====================================================
        # 8. RAW PAYLOAD
        # =====================================================

        raw_payload = payload if isinstance(payload, str) else json.dumps(data)

        # =====================================================
        # 9. LEGACY EVENT MAPPING
        # =====================================================

        event_mapping = {
            "VALVE_OPENED": {
                "operation": "VALVE",
                "payload_field": "valve",
                "expected_state": "ON",
                "new_state": "ON",
            },
            "VALVE_CLOSED": {
                "operation": "VALVE",
                "payload_field": "valve",
                "expected_state": "OFF",
                "new_state": "OFF",
            },
            "PUMP_STARTED": {
                "operation": "PUMP",
                "payload_field": "pump",
                "expected_state": "ON",
                "new_state": "ON",
            },
            "PUMP_STOPPED": {
                "operation": "PUMP",
                "payload_field": "pump",
                "expected_state": "OFF",
                "new_state": "OFF",
            },
            "COMPRESSOR_STARTED": {
                "operation": "PUMP",
                "payload_field": "compressor",
                "expected_state": "ON",
                "new_state": "ON",
            },
            "COMPRESSOR_STOPPED": {
                "operation": "PUMP",
                "payload_field": "compressor",
                "expected_state": "OFF",
                "new_state": "OFF",
            },
            "STEPPER_STARTED": {
                "operation": "PUMP",
                "payload_field": "stepper",
                "expected_state": "ON",
                "new_state": "ON",
            },
            "STEPPER_STOPPED": {
                "operation": "PUMP",
                "payload_field": "stepper",
                "expected_state": "OFF",
                "new_state": "OFF",
            },
        }

        # =====================================================
        # 10. DATABASE TRANSACTION
        # =====================================================

        try:

            with transaction.atomic():

                # =============================================
                # GET LATEST ACTIVE BATCH
                # =============================================

                batch = (
                    StageBatch.objects.select_for_update()
                    .filter(
                        stage=stage,
                        status__in=[
                            "SENT",
                            "PENDING",
                            "RUNNING",
                        ],
                    )
                    .order_by("-created_at")
                    .first()
                )

                # =============================================
                # STORE STATUS EVENT
                # =============================================

                event_log = StageBatchEventLog.objects.create(
                    stage_batch=batch,
                    stage=stage,
                    equipment=equipment,
                    controller_id=controller_id,
                    device_id=device_id,
                    topic=topic,
                    message_type="STATUS",
                    event=event,
                    state=data.get("state"),
                    reason=data.get("reason"),
                    device_date=data.get("date"),
                    device_time=data.get("time"),
                    raw_payload=raw_payload,
                    parsed_payload=data,
                )

                if (
                    equipment
                    and not batch
                    and controller_id.casefold() in DOSING_CONTROLLERS
                    and confirmed_off(data, device_id.casefold())
                ):
                    transaction.on_commit(
                        lambda pk=mapping.pk: reconcile_after_status(pk), robust=True
                    )

                # =============================================
                # PREPARE EQUIPMENT TRANSITIONS
                # =============================================

                transitions = []

                # =============================================
                # 11. HANDLE SYSTEM_STATUS
                # =============================================

                if event == "SYSTEM_STATUS":

                    assets = data.get("assets") or []

                    if not isinstance(assets, list):

                        logger.warning("Invalid SYSTEM_STATUS assets format")

                        assets = []

                    for asset in assets:

                        if not isinstance(asset, dict):

                            continue

                        asset_id = str(asset.get("asset_id") or "").strip()

                        asset_type = str(asset.get("asset_type") or "").strip().upper()

                        asset_state = str(asset.get("state") or "").strip().upper()

                        if not asset_id:

                            continue

                        mapping = (
                            StageEquipmentConfig.objects.select_related("equipment")
                            .filter(
                                stage=stage,
                                equipment__code__iexact=asset_id,
                                is_active=True,
                            )
                            .first()
                        )

                        asset_equipment = mapping.equipment if mapping else None

                        if not asset_equipment:

                            logger.warning(
                                "SYSTEM_STATUS EQUIPMENT NOT FOUND | "
                                "Asset: %s | Stage: %s",
                                asset_id,
                                stage.name,
                            )

                            continue

                        new_state = None
                        operation = None
                        transition_event = None

                        # -------------------------------------
                        # PUMP / MOTOR STATE
                        # -------------------------------------

                        if asset_type in {
                            "PUMP",
                            "MOTOR",
                            "COMPRESSOR",
                            "STEPPER",
                            "STEPPER_MOTOR",
                        }:

                            operation = "PUMP"

                            if asset.get("feedback_valid") is not True:
                                logger.warning(
                                    "INVALID PUMP FEEDBACK | Asset: %s", asset_id
                                )
                                continue

                            contactor_active = asset.get("contactor_active")

                            if (
                                asset_state
                                in {
                                    "ON",
                                    "RUNNING",
                                }
                                and contactor_active is True
                            ):

                                new_state = "ON"

                                transition_event = "PUMP_STARTED"

                            elif (
                                asset_state
                                in {
                                    "OFF",
                                    "IDLE",
                                    "STOPPED",
                                }
                                and contactor_active is False
                            ):

                                new_state = "OFF"

                                transition_event = "PUMP_STOPPED"

                        # -------------------------------------
                        # VALVE STATE
                        # -------------------------------------

                        elif asset_type == "VALVE":

                            operation = "VALVE"

                            if asset.get("feedback_valid") is False:
                                logger.warning(
                                    "INVALID VALVE FEEDBACK | Asset: %s", asset_id
                                )
                                continue

                            if asset_state in {"ON", "OPEN"}:

                                new_state = "ON"

                                transition_event = "VALVE_OPENED"

                            elif asset_state in {"OFF", "CLOSED"}:

                                new_state = "OFF"

                                transition_event = "VALVE_CLOSED"

                        # -------------------------------------
                        # IGNORE UNCONFIRMED STATES
                        # -------------------------------------

                        if new_state is None:

                            logger.info(
                                "ASSET STATE NOT CONFIRMED | "
                                "Asset: %s | Type: %s | "
                                "State: %s | Contactor: %r",
                                asset_id,
                                asset_type,
                                asset_state,
                                asset.get("contactor_active"),
                            )

                            continue

                        transitions.append(
                            {
                                "equipment": asset_equipment,
                                "operation": operation,
                                "new_state": new_state,
                                "event": transition_event,
                            }
                        )

                # =============================================
                # 12. HANDLE LEGACY EQUIPMENT EVENTS
                # =============================================

                elif (
                    event
                    in {
                        "ASSET_STATUS",
                        "MOTOR_STATUS",
                        "COMPRESSOR_STATUS",
                        "STEPPER_STATUS",
                    }
                    and equipment
                ):
                    state = str(data.get("state") or "").strip().upper()
                    pump = (
                        str(
                            data.get("pump")
                            or data.get("motor")
                            or data.get("compressor")
                            or data.get("stepper")
                            or data.get("stepper_motor")
                            or ""
                        )
                        .strip()
                        .upper()
                    )
                    contactor_present = "contactor" in data
                    contactor = str(data.get("contactor") or "").strip().upper()
                    feedback_valid_ok = data.get("feedback_valid") is not False
                    contactor_ok = (not contactor_present) or (contactor == pump)
                    contactor_active_ok = "contactor_active" not in data or data[
                        "contactor_active"
                    ] is (pump == "ON")
                    valid_states = (
                        {"ON", "RUNNING"}
                        if pump == "ON"
                        else {"OFF", "IDLE", "STOPPED", "FAULT"}
                    )
                    if (
                        feedback_valid_ok
                        and pump in {"ON", "OFF"}
                        and contactor_ok
                        and contactor_active_ok
                        and state in valid_states
                    ):
                        transitions.append(
                            {
                                "equipment": equipment,
                                "operation": "PUMP",
                                "new_state": pump,
                                "event": (
                                    "PUMP_STARTED" if pump == "ON" else "PUMP_STOPPED"
                                ),
                            }
                        )
                    else:
                        logger.info(
                            "ASSET TELEMETRY ONLY | Asset: %s | Event: %s",
                            device_id,
                            event,
                        )

                elif event in event_mapping:

                    transition = event_mapping[event]

                    if not equipment:

                        logger.warning(
                            "STATUS EQUIPMENT NOT FOUND | " "Device: %s | Event: %s",
                            device_id,
                            event,
                        )

                    else:

                        reported_state = (
                            str(
                                data.get(transition["payload_field"])
                                or data.get("state")
                                or ""
                            )
                            .strip()
                            .upper()
                        )

                        if transition["operation"] == "PUMP" and (
                            data.get("feedback_valid") is False
                            or (
                                "contactor_active" in data
                                and data.get("contactor_active")
                                is not (transition["new_state"] == "ON")
                            )
                        ):
                            logger.warning(
                                "LEGACY PUMP FEEDBACK NOT VERIFIED | %s", device_id
                            )
                        elif (
                            transition["operation"] == "VALVE"
                            and data.get("feedback_valid") is False
                        ):
                            logger.warning(
                                "INVALID LEGACY VALVE FEEDBACK | %s", device_id
                            )
                        elif reported_state == transition["expected_state"] or (
                            transition["operation"] == "VALVE"
                            and reported_state
                            == ("OPEN" if transition["new_state"] == "ON" else "CLOSED")
                        ):

                            transitions.append(
                                {
                                    "equipment": equipment,
                                    "operation": transition["operation"],
                                    "new_state": transition["new_state"],
                                    "event": event,
                                }
                            )

                        else:

                            logger.warning(
                                "EVENT STATE MISMATCH | "
                                "Event: %s | Device: %s | "
                                "Expected: %s | Received: %s",
                                event,
                                device_id,
                                transition["expected_state"],
                                reported_state,
                            )

                # =============================================
                # 13. PROCESS EQUIPMENT STATE TRANSITIONS
                # =============================================

                for transition in transitions:

                    current_equipment = transition["equipment"]

                    operation = transition["operation"]

                    new_state = transition["new_state"]

                    transition_event = transition["event"]

                    # -----------------------------------------
                    # GET STAGE EQUIPMENT CONFIGURATION
                    # -----------------------------------------

                    config = (
                        StageEquipmentConfig.objects.select_for_update()
                        .filter(
                            stage=stage,
                            equipment=current_equipment,
                            is_active=True,
                        )
                        .first()
                    )

                    if not config:

                        logger.warning(
                            "ACTIVE EQUIPMENT CONFIG NOT FOUND | "
                            "Stage: %s | Equipment: %s",
                            stage.name,
                            current_equipment.code,
                        )

                        continue

                    previous_state = config.current_state

                    asset_code = str(current_equipment.code).casefold()

                    controller_code = controller_id.casefold()

                    # =========================================
                    # 14. PREPARE CACHE KEYS
                    # =========================================

                    pending_on_key = f"mqtt_pending:{controller_code}:" f"{asset_code}"

                    pending_off_key = (
                        f"mqtt_pending:{controller_code}:" f"{asset_code}:OFF"
                    )

                    on_ack_key = f"mqtt_ack:{controller_code}:" f"ON:{asset_code}"

                    state_timestamp_key = (
                        f"mqtt_state_timestamp:" f"{controller_code}:{asset_code}"
                    )

                    pending_on = None
                    pending_off = None
                    on_ack = None
                    off_ack = None
                    last_state = None

                    try:

                        pending_on = cache.get(pending_on_key)

                        pending_off = cache.get(pending_off_key)

                        on_ack = cache.get(on_ack_key)
                        off_ack = cache.get(
                            f"mqtt_ack:{controller_code}:OFF:{asset_code}"
                        )

                        last_state = cache.get(state_timestamp_key)

                    except Exception:

                        logger.exception(
                            "CACHE READ FAILED | Asset: %s",
                            asset_code,
                        )
                        continue

                    # =========================================
                    # 15. CHECK STALE STATUS
                    # =========================================

                    last_timestamp = None

                    if isinstance(last_state, dict):

                        last_timestamp = last_state.get("timestamp")

                    elif isinstance(last_state, (int, float)):

                        last_timestamp = last_state

                    if (
                        isinstance(last_timestamp, (int, float))
                        and effective_datetime.timestamp() < last_timestamp
                    ):

                        logger.warning(
                            "STALE STATUS IGNORED | " "Asset: %s | Timestamp: %s",
                            asset_code,
                            effective_datetime,
                        )

                        continue

                    # Conflicting states with identical timestamps
                    # cannot be reliably ordered.

                    if (
                        isinstance(last_state, dict)
                        and last_timestamp == effective_datetime.timestamp()
                        and last_state.get("state") != new_state
                    ):

                        logger.warning(
                            "CONFLICTING STATUS TIMESTAMP | " "Asset: %s | State: %s",
                            asset_code,
                            new_state,
                        )

                        continue

                    # =========================================
                    # 16. VALIDATE PENDING COMMAND
                    # =========================================

                    def matches_pending(record, command):

                        return (
                            isinstance(record, dict)
                            and record.get("command") == command
                            and record.get("equipment_id") == current_equipment.id
                            and record.get("stage_id") == stage.id
                            and record.get("config_id") == config.id
                            and str(record.get("controller_id") or "").casefold()
                            == controller_code
                            and str(record.get("asset_id") or "").casefold()
                            == asset_code
                        )

                    def confirmed(record, command, ack):
                        if not matches_pending(record, command) or not record.get(
                            "request_id"
                        ):
                            return False
                        if record.get("phase") not in {
                            f"{command}_SENT",
                            f"{command}_ACKNOWLEDGED",
                            f"{command}_ACK_TIMEOUT",
                            f"{command}_SUPERSEDED",
                        }:
                            return False
                        if command == "ON" and (
                            record.get("superseded_by_off") or pending_off
                        ):
                            return False
                        try:
                            sent = parse_datetime(record[f"{command.lower()}_sent_at"])
                            if (
                                isinstance(ack, dict)
                                and ack.get("accepted") is True
                                and ack.get("command") == command
                                and ack.get("stage_id") == stage.id
                                and str(ack.get("controller_id") or "").casefold()
                                == controller_code
                                and str(ack.get("asset_id") or "").casefold()
                                == asset_code
                            ):
                                ack_received = parse_datetime(ack["received_at"])
                                ack_device = (
                                    None
                                    if effective_clockless
                                    else ack.get("controller_timestamp")
                                )
                                ack_device = (
                                    float(ack_device)
                                    if ack_device is not None
                                    else None
                                )
                            elif record.get("command_status") == "ACKNOWLEDGED":
                                ack_received = parse_datetime(record["ack_received_at"])
                                ack_event = StageBatchEventLog.objects.filter(
                                    pk=record.get("ack_event_log_id"),
                                    stage=stage,
                                    message_type="ACK",
                                    controller_id__iexact=controller_id,
                                    device_id__iexact=asset_code,
                                ).first()
                                if not ack_event or not isinstance(
                                    ack_event.parsed_payload, dict
                                ):
                                    return False
                                original_ack = ack_event.parsed_payload
                                original_command = (
                                    str(
                                        original_ack.get("command")
                                        or original_ack.get("acked_command")
                                        or ""
                                    )
                                    .strip()
                                    .upper()
                                )
                                original_status = (
                                    str(original_ack.get("status") or "")
                                    .strip()
                                    .upper()
                                )
                                accepted_statuses = {
                                    "SUCCESS",
                                    "ACCEPTED",
                                    "ALREADY_IN_STATE",
                                }
                                if "accepted" in original_ack:
                                    original_accepted = original_ack[
                                        "accepted"
                                    ] is True and (
                                        not original_status
                                        or original_status in accepted_statuses
                                    )
                                else:
                                    original_accepted = (
                                        original_status in accepted_statuses
                                    )
                                if original_command != command or not original_accepted:
                                    return False
                                ack_device = (
                                    None
                                    if effective_clockless
                                    else (original_ack.get("timestamp") or None)
                                )
                                ack_device = (
                                    float(ack_device)
                                    if ack_device is not None
                                    else None
                                )
                            else:
                                return False
                            return (
                                sent is not None
                                and timezone.is_aware(sent)
                                and ack_received is not None
                                and timezone.is_aware(ack_received)
                                and sent <= ack_received <= status_received_at
                                and (ack_received - sent).total_seconds() <= 5
                                and (
                                    effective_clockless
                                    or (
                                        (
                                            ack_device is None
                                            or effective_datetime.timestamp()
                                            >= ack_device
                                        )
                                        and effective_datetime.timestamp()
                                        >= sent.timestamp() - 5
                                    )
                                )
                            )
                        except (KeyError, TypeError, ValueError, OverflowError):
                            return False

                    manual_pending = operation in {"PUMP", "VALVE"} and matches_pending(
                        pending_on, "ON"
                    )
                    on_confirmed = manual_pending and confirmed(
                        pending_on, "ON", on_ack
                    )
                    off_confirmed = operation in {"PUMP", "VALVE"} and confirmed(
                        pending_off, "OFF", off_ack
                    )
                    if operation in {"PUMP", "VALVE"} and (pending_on or pending_off):
                        logger.info(
                            "COMMAND CONFIRMATION | Asset: %s | State: %s | ON: %s | OFF: %s | Server receipt: %s",
                            asset_code,
                            new_state,
                            on_confirmed,
                            off_confirmed,
                            status_received_at,
                        )
                    if effective_clockless:
                        # Never accept explicitly invalid feedback.
                        feedback = [
                            a
                            for a in (
                                data.get("assets", [])
                                if event == "SYSTEM_STATUS"
                                else [data]
                            )
                            if isinstance(a, dict)
                            and str(
                                a.get("asset_id") or a.get("device_id") or ""
                            ).casefold()
                            == asset_code
                        ]
                        if (
                            len(feedback) != 1
                            or feedback[0].get("feedback_valid") is False
                        ):
                            continue
                        has_open_manual_on = (
                            new_state == "ON"
                            and previous_state != "ON"
                            and not batch
                            and not on_confirmed
                            and EquipmentManualExecution.objects.filter(
                                stage=stage,
                                equipment=current_equipment,
                                action="ON",
                                ended_at__isnull=True,
                            ).exists()
                        )
                        if (
                            new_state == "ON"
                            and previous_state != "ON"
                            and not batch
                            and not on_confirmed
                            and not has_open_manual_on
                        ):
                            if (
                                event == "ASSET_STATUS"
                                and not stale_rtc
                                and not pending_on
                                and not pending_off
                                and asset_code.endswith("_compressor")
                                and reconcile_running_compressor(config)
                            ):
                                continue
                            cache.delete(state_timestamp_key)
                            continue
                    finalize = []

                    # =========================================
                    # 17. GET ACTIVE MANUAL EXECUTIONS
                    # =========================================

                    manual_executions = list(
                        _physical_manual_executions()
                        .select_for_update()
                        .filter(
                            stage=stage,
                            equipment=current_equipment,
                            action="ON",
                            ended_at__isnull=True,
                        )
                        .order_by("-started_at", "-id")
                    )

                    # =========================================
                    # 18. HANDLE CONFIRMED ON STATE
                    # =========================================

                    if new_state == "ON":

                        # -------------------------------------
                        # CREATE MANUAL EXECUTION
                        # -------------------------------------

                        if manual_pending and not manual_executions and not batch:

                            performed_by_id = pending_on.get("performed_by_id")

                            valid_confirmation = on_confirmed

                            user_exists = False

                            if valid_confirmation and performed_by_id:

                                user_exists = (
                                    get_user_model()
                                    .objects.filter(
                                        pk=performed_by_id,
                                    )
                                    .exists()
                                )

                            if valid_confirmation and user_exists:

                                manual_execution = (
                                    EquipmentManualExecution.objects.create(
                                        equipment=current_equipment,
                                        stage=stage,
                                        action="ON",
                                        started_at=status_received_at,
                                        performed_by_id=performed_by_id,
                                    )
                                )

                                manual_executions.append(manual_execution)

                                logger.info(
                                    "MANUAL EXECUTION CREATED | "
                                    "Log ID: %s | Asset: %s | "
                                    "User: %s | Started At: %s",
                                    manual_execution.id,
                                    asset_code,
                                    performed_by_id,
                                    status_received_at,
                                )

                            else:

                                logger.warning(
                                    "MANUAL ON ATTRIBUTION PENDING | "
                                    "Asset: %s | ACK Valid: %s",
                                    asset_code,
                                    valid_confirmation,
                                )

                        # -------------------------------------
                        # UPDATE EQUIPMENT CONFIGURATION
                        # -------------------------------------

                        if previous_state != "ON":

                            config.current_state = "ON"

                            config.start_time = received_time

                            config.end_time = None

                            config.save(
                                update_fields=[
                                    "current_state",
                                    "start_time",
                                    "end_time",
                                    "updated_at",
                                ]
                            )

                            logger.info(
                                "EQUIPMENT STATE UPDATED | "
                                "Config ID: %s | Asset: %s | "
                                "%s -> ON",
                                config.id,
                                asset_code,
                                previous_state,
                            )

                        if asset_code.endswith("_motor1") and not manual_executions:
                            motor_active_cache = cache.get(
                                f"manual_motor_active:{controller_code}:{asset_code}"
                            )
                            if (
                                isinstance(motor_active_cache, dict)
                                and motor_active_cache.get("on_confirmed")
                                and motor_active_cache.get("manual_execution_id")
                            ):
                                active_exec = (
                                    _physical_manual_executions()
                                    .select_for_update()
                                    .filter(
                                        id=motor_active_cache["manual_execution_id"],
                                        equipment=current_equipment,
                                        stage=stage,
                                    )
                                    .first()
                                )
                                if active_exec and (
                                    active_exec.action != "ON"
                                    or active_exec.ended_at is not None
                                ):
                                    active_exec.action = "ON"
                                    active_exec.ended_at = None
                                    active_exec.duration_seconds = None
                                    active_exec.save(
                                        update_fields=[
                                            "action",
                                            "ended_at",
                                            "duration_seconds",
                                        ]
                                    )
                                    manual_executions.append(active_exec)

                        # -------------------------------------
                        # MANUAL EXECUTION CONFIRMED
                        # -------------------------------------

                        if manual_executions:

                            logger.debug(
                                "MANUAL ON CONFIRMED | " "Asset: %s | Log ID: %s",
                                asset_code,
                                manual_executions[0].id,
                            )

                        # -------------------------------------
                        # AUTOMATIC BATCH EXECUTION
                        # -------------------------------------

                        elif (
                            batch
                            and batch.status in {"PENDING", "RUNNING"}
                            and not manual_pending
                            and previous_state != "ON"
                        ):

                            existing_execution = (
                                StageBatchEquipmentExecution.objects.select_for_update()
                                .filter(
                                    stage_batch=batch,
                                    equipment=current_equipment,
                                    operation_name=operation,
                                    status="RUNNING",
                                )
                                .first()
                            )

                            if not existing_execution:

                                StageBatchEquipmentExecution.objects.create(
                                    stage_batch=batch,
                                    equipment=current_equipment,
                                    operation_name=operation,
                                    start_event=transition_event,
                                    started_at=status_received_at,
                                    status="RUNNING",
                                )

                                logger.info(
                                    "%s EXECUTION STARTED | "
                                    "Batch: %s | Equipment: %s",
                                    operation,
                                    batch.batch_number,
                                    asset_code,
                                )

                            if batch.status in {
                                "SENT",
                                "PENDING",
                            }:

                                batch.status = "RUNNING"

                                if not batch.started_at:

                                    batch.started_at = status_received_at

                                batch.save(
                                    update_fields=[
                                        "status",
                                        "started_at",
                                        "updated_at",
                                    ]
                                )

                    # =========================================
                    # 19. HANDLE CONFIRMED OFF STATE
                    # =========================================

                    elif new_state == "OFF":

                        duration_seconds = None

                        starting_manual_exec_id = None
                        if asset_code.endswith("_motor1"):
                            motor_pending_cache = cache.get(
                                f"manual_motor_pending:{controller_code}:{asset_code}"
                            )
                            motor_active_cache = cache.get(
                                f"manual_motor_active:{controller_code}:{asset_code}"
                            )
                            if isinstance(motor_pending_cache, dict):
                                starting_manual_exec_id = motor_pending_cache.get(
                                    "manual_execution_id"
                                )
                            elif isinstance(
                                motor_active_cache, dict
                            ) and not motor_active_cache.get("on_confirmed"):
                                starting_manual_exec_id = motor_active_cache.get(
                                    "manual_execution_id"
                                )

                        # -------------------------------------
                        # COMPLETE MANUAL EXECUTION RECORDS
                        # -------------------------------------

                        for manual_execution in manual_executions:

                            if (
                                starting_manual_exec_id is not None
                                and manual_execution.id == starting_manual_exec_id
                            ):
                                logger.debug(
                                    "PENDING MOTOR STARTUP STATUS IGNORED | "
                                    "Asset: %s | Log ID: %s",
                                    asset_code,
                                    manual_execution.id,
                                )
                                continue

                            if not manual_execution.started_at:

                                logger.warning(
                                    "MANUAL START TIME MISSING | " "Log ID: %s",
                                    manual_execution.id,
                                )

                                continue

                            if effective_datetime < manual_execution.started_at:

                                logger.warning(
                                    "STALE OFF STATUS IGNORED | "
                                    "Asset: %s | Log ID: %s",
                                    asset_code,
                                    manual_execution.id,
                                )

                                continue

                            manual_duration = max(
                                0,
                                int(
                                    (
                                        status_received_at - manual_execution.started_at
                                    ).total_seconds()
                                ),
                            )

                            manual_execution.ended_at = status_received_at

                            manual_execution.duration_seconds = manual_duration

                            manual_execution.save(
                                update_fields=[
                                    "ended_at",
                                    "duration_seconds",
                                ]
                            )

                            if duration_seconds is None:

                                duration_seconds = manual_duration

                            logger.info(
                                "MANUAL EXECUTION COMPLETED | "
                                "Log ID: %s | Asset: %s | "
                                "Duration: %s seconds",
                                manual_execution.id,
                                asset_code,
                                manual_duration,
                            )

                        # -------------------------------------
                        # COMPLETE AUTOMATIC BATCH EXECUTION
                        # -------------------------------------

                        if batch:

                            execution = (
                                StageBatchEquipmentExecution.objects.select_for_update()
                                .filter(
                                    stage_batch=batch,
                                    equipment=current_equipment,
                                    operation_name=operation,
                                    status="RUNNING",
                                )
                                .order_by("-started_at")
                                .first()
                            )

                            if (
                                execution
                                and execution.started_at
                                and effective_datetime >= execution.started_at
                            ):

                                execution.end_event = transition_event

                                execution.completed_at = status_received_at

                                execution.duration_seconds = max(
                                    0,
                                    int(
                                        (
                                            status_received_at - execution.started_at
                                        ).total_seconds()
                                    ),
                                )

                                execution.status = "COMPLETED"

                                execution.save(
                                    update_fields=[
                                        "end_event",
                                        "completed_at",
                                        "duration_seconds",
                                        "status",
                                        "updated_at",
                                    ]
                                )

                                if duration_seconds is None:

                                    duration_seconds = execution.duration_seconds

                                logger.info(
                                    "%s EXECUTION COMPLETED | "
                                    "Batch: %s | Equipment: %s | "
                                    "Duration: %s seconds",
                                    operation,
                                    batch.batch_number,
                                    asset_code,
                                    execution.duration_seconds,
                                )

                        # -------------------------------------
                        # CHECK REMAINING OPEN EXECUTIONS
                        # -------------------------------------

                        unfinished_manual = (
                            _physical_manual_executions()
                            .filter(
                                stage=stage,
                                equipment=current_equipment,
                                action="ON",
                                ended_at__isnull=True,
                            )
                            .exists()
                        )

                        unfinished_batch = False

                        if batch:

                            unfinished_batch = (
                                StageBatchEquipmentExecution.objects.filter(
                                    stage_batch=batch,
                                    equipment=current_equipment,
                                    status="RUNNING",
                                ).exists()
                            )

                        if unfinished_manual or unfinished_batch:

                            logger.warning(
                                "OFF STATE NOT APPLIED | "
                                "Asset: %s | "
                                "Unresolved execution exists",
                                asset_code,
                            )

                            continue

                        # -------------------------------------
                        # UPDATE EQUIPMENT CONFIGURATION
                        # -------------------------------------

                        if previous_state != "OFF" or duration_seconds is not None:

                            config.current_state = "OFF"

                            config.end_time = received_time

                            config.save(
                                update_fields=[
                                    "current_state",
                                    "end_time",
                                    "updated_at",
                                ]
                            )

                            logger.info(
                                "EQUIPMENT STATE UPDATED | "
                                "Config ID: %s | Asset: %s | "
                                "%s -> OFF | Duration: %s",
                                config.id,
                                asset_code,
                                previous_state,
                                duration_seconds,
                            )

                    if (
                        new_state == "ON"
                        and on_confirmed
                        and manual_executions
                        and not batch
                    ):
                        finalize.append((pending_on_key, pending_on["request_id"]))
                    if new_state == "OFF" and off_confirmed:
                        finalize.append((pending_off_key, pending_off["request_id"]))
                        if (
                            matches_pending(pending_on, "ON")
                            and pending_on.get("request_id")
                            and pending_on.get("superseded_by_request_id")
                            == pending_off.get("request_id")
                            and pending_on.get("superseded_by_off") is True
                        ):
                            finalize.append((pending_on_key, pending_on["request_id"]))

                    unresolved_commands = StageBatchEventLog.objects.filter(
                        stage=stage,
                        equipment=current_equipment,
                        message_type="ACK",
                        event__in=[
                            "OFF_ACK_TIMEOUT",
                            "OFF_REJECTED",
                            "ON_ACK_TIMEOUT",
                            "ON_REJECTED",
                        ],
                        reason="RECONCILIATION_REQUIRED",
                    ).exists()
                    if unresolved_commands:
                        logger.info(
                            "ASSET RECONCILIATION CHECK | Asset: %s | Event: %s | State: %s | Controller state: %r | Ready: %r | Fault: %r | Completion pending: %r | Locked: %r | Pending ON: %s | Pending OFF: %s | Active batch: %s",
                            asset_code,
                            event,
                            new_state,
                            data.get("controller_state"),
                            data.get("system_ready"),
                            data.get("fault_active"),
                            data.get("completion_pending"),
                            data.get("configuration_locked"),
                            bool(pending_on),
                            bool(pending_off),
                            bool(batch),
                        )

                    # Resolve archived commands and unclosed completions from an explicit safe OFF snapshot.
                    if (
                        event
                        in {
                            "SYSTEM_STATUS",
                            "ASSET_STATUS",
                            "MOTOR_STATUS",
                            "VALVE_CLOSED",
                        }
                        and new_state == "OFF"
                        and config.current_state == "OFF"
                        and stage.is_active
                        and batch is None
                        and data.get("controller_state", "IDLE") in {"READY", "IDLE"}
                        and data.get("system_ready", True) is True
                        and data.get("fault_active", False) is False
                        and data.get("completion_pending", False) is False
                        and data.get("configuration_locked", False) is False
                        and not pending_on
                        and not pending_off
                    ):
                        feedback = [
                            a
                            for a in (
                                data.get("assets", [])
                                if event == "SYSTEM_STATUS"
                                else [data]
                            )
                            if isinstance(a, dict)
                            and str(
                                a.get("asset_id") or a.get("device_id") or ""
                            ).casefold()
                            == asset_code
                        ]
                        if (
                            len(feedback) == 1
                            and feedback[0].get("feedback_valid") is not False
                            and feedback[0].get("fault_active", False) is False
                            and feedback[0].get("completion_pending", False) is False
                            and not _physical_manual_executions()
                            .filter(
                                stage=stage,
                                equipment=current_equipment,
                                action="ON",
                                ended_at__isnull=True,
                            )
                            .exists()
                            and not StageBatchEquipmentExecution.objects.filter(
                                stage_batch__stage=stage,
                                equipment=current_equipment,
                                status="RUNNING",
                            ).exists()
                        ):
                            removed = auto_remove_unresolved_records(
                                stage=stage,
                                equipment=current_equipment,
                                controller_id=controller_id,
                                device_id=asset_code,
                                before_dt=effective_datetime,
                            )
                            if removed:
                                logger.info(
                                    "ASSET UNRESOLVED RECORDS REMOVED | Asset: %s | Removed: %s | STATUS ID: %s",
                                    asset_code,
                                    removed,
                                    event_log.id,
                                )

                    def finalize_pending(records=tuple(finalize), config_id=config.id):
                        if not records:
                            return
                        try:
                            with transaction.atomic():
                                StageEquipmentConfig.objects.select_for_update().get(
                                    pk=config_id
                                )
                                for key, request_id in records:
                                    current = cache.get(key)
                                    if (
                                        isinstance(current, dict)
                                        and current.get("request_id") == request_id
                                    ):
                                        cache.delete(key)
                                        logger.info(
                                            "PENDING COMMAND FINALIZED | %s | %s",
                                            key,
                                            request_id,
                                        )
                        except Exception:
                            logger.exception(
                                "PENDING COMMAND FINALIZATION FAILED | Config: %s",
                                config_id,
                            )

                    # =========================================
                    # 20. STORE LAST PROCESSED STATUS
                    # =========================================

                    def store_state_timestamp(
                        key=state_timestamp_key,
                        timestamp=effective_datetime.timestamp(),
                        state=new_state,
                    ):

                        try:

                            cache.set(
                                key,
                                {
                                    "timestamp": timestamp,
                                    "state": state,
                                },
                                timeout=30,
                            )

                        except Exception:

                            logger.exception(
                                "Failed to store state timestamp | " "Key: %s",
                                key,
                            )

                    transaction.on_commit(store_state_timestamp)
                    transaction.on_commit(finalize_pending)

                # =============================================
                # 21. UPDATE OVERALL BATCH STATUS
                # =============================================

                if batch:

                    # -----------------------------------------
                    # CYCLE COMPLETED
                    # -----------------------------------------

                    if event == "CYCLE_COMPLETED":

                        if batch.status in {
                            "SENT",
                            "PENDING",
                            "RUNNING",
                        }:

                            batch.status = "COMPLETED"

                            batch.completed_at = status_received_at

                            if not batch.started_at:

                                batch.started_at = batch.created_at

                            batch.save(
                                update_fields=[
                                    "status",
                                    "started_at",
                                    "completed_at",
                                    "updated_at",
                                ]
                            )

                            logger.info(
                                "STAGE BATCH COMPLETED | Batch: %s",
                                batch.batch_number,
                            )

                    # -----------------------------------------
                    # CYCLE ABORTED / RECOVERY BLOCKED
                    # -----------------------------------------

                    elif event in {
                        "CYCLE_ABORTED",
                        "RECOVERY_BLOCKED",
                    }:

                        if batch.status in {
                            "SENT",
                            "PENDING",
                            "RUNNING",
                        }:

                            batch.status = "STOPPED"

                            batch.completed_at = status_received_at

                            batch.save(
                                update_fields=[
                                    "status",
                                    "completed_at",
                                    "updated_at",
                                ]
                            )

                            logger.info(
                                "STAGE BATCH STOPPED | " "Batch: %s | Event: %s",
                                batch.batch_number,
                                event,
                            )

                # =============================================
                # 22. FINAL STATUS LOG
                # =============================================

                logger.info(
                    "STATUS EVENT STORED | "
                    "Log ID: %s | Controller: %s | "
                    "Event: %s | Batch: %s | Transitions: %s",
                    event_log.id,
                    controller_id,
                    event,
                    (batch.batch_number if batch else "NO_ACTIVE_BATCH"),
                    len(transitions),
                )

        except Exception:

            logger.exception(
                "STATUS MESSAGE PROCESSING FAILED | " "Controller: %s | Event: %s",
                controller_id,
                event,
            )

    # ------------------------------------------------------------------
    # POWER Handler  ←  METHOD
    # ------------------------------------------------------------------
    @measure_execution
    def handle_power_message(self, topic, payload, controller_id):

        try:
            data = json.loads(payload) if isinstance(payload, (str, bytes)) else payload
        except (json.JSONDecodeError, TypeError):
            logger.exception("Invalid POWER JSON from %s", controller_id)
            return

        if not isinstance(data, dict):
            logger.warning("POWER payload must be a JSON object")
            return

        if not controller_id:
            logger.warning("Controller ID missing in POWER message")
            return

        event = str(data.get("event", "")).strip().upper()
        reason = str(data.get("reason", "")).strip().upper()
        status_value = str(data.get("status", "")).strip().upper()
        device_id = str(data.get("device_id") or controller_id).strip()

        stage = TreatmentStage.objects.filter(
            controller_id__iexact=controller_id
        ).first()

        triggered_at = timezone.now()

        # ======================================================
        # MQTT CONNECTION RESTORED - ONLINE
        # ======================================================

        if status_value == "ONLINE":

            alert_type = AlertType.objects.filter(
                code="MQTT_CONNECTION_RESTORED",
                category="SYSTEM",
                is_active=True,
            ).first()

            if not alert_type:
                logger.error("MQTT_CONNECTION_RESTORED AlertType not found")
                return

            title = "Controller ONLINE"

            message = (
                f"Controller {device_id} is back ONLINE. "
                "MQTT communication has been restored."
            )

            remarks = (
                f"Controller: {controller_id}\n"
                f"Device: {device_id}\n"
                f"Status: {status_value}\n"
                f"Topic: {topic}\n"
                "Event: MQTT_CONNECTION_RESTORED"
            )

            alert = Alert.objects.create(
                stage=stage,
                alert_type=alert_type,
                title=title,
                message=message,
                source="SYSTEM",
                severity="MEDIUM",
                status="ACTIVE",
                triggered_at=triggered_at,
                remarks=remarks,
            )

            logger.info(
                "CONTROLLER ONLINE ALERT CREATED | Alert ID: %s | Device: %s",
                alert.id,
                device_id,
            )

            return

        # ======================================================
        # MQTT CONNECTION LOST - OFFLINE
        # ======================================================

        if status_value == "OFFLINE" or reason == "MQTT_CONNECTION_LOST":

            alert_type = AlertType.objects.filter(
                code="MQTT_CONNECTION_LOST",
                category="SYSTEM",
                is_active=True,
            ).first()

            if not alert_type:
                logger.error("MQTT_CONNECTION_LOST AlertType not found")
                return

            title = "Controller OFFLINE"

            message = (
                f"Controller {device_id} is OFFLINE. "
                "MQTT communication has been interrupted."
            )

            remarks = (
                f"Controller: {controller_id}\n"
                f"Device: {device_id}\n"
                f"Status: {status_value or 'UNKNOWN'}\n"
                f"Reason: {reason.replace('_', ' ').title() if reason else 'Not provided'}\n"
                f"Topic: {topic}\n"
                "Event: MQTT_CONNECTION_LOST"
            )

            alert = Alert.objects.create(
                stage=stage,
                alert_type=alert_type,
                title=title,
                message=message,
                source="SYSTEM",
                severity="HIGH",
                status="ACTIVE",
                triggered_at=triggered_at,
                remarks=remarks,
            )

            logger.info(
                "CONTROLLER OFFLINE ALERT CREATED | Alert ID: %s | Device: %s",
                alert.id,
                device_id,
            )

            return

        # ======================================================
        # ACTUAL POWER ON / OFF
        # ======================================================

        if event in ("POWER_ON", "ON", "POWERON", "POWER_RESTORED"):

            alert_code = "POWER_ON"
            title = "Stage Power ON"
            severity = "MEDIUM"

            message = f"Power supply has been restored to device {device_id}."

        elif event in ("POWER_OFF", "OFF", "POWEROFF", "POWER_LOST"):

            alert_code = "POWER_OFF"
            title = "Stage Power OFF"
            severity = "HIGH"

            message = f"Power supply to device {device_id} has been interrupted."

        else:

            logger.warning(
                "Unknown POWER event '%s' from controller %s",
                event,
                controller_id,
            )
            return

        # ======================================================
        # FETCH STAGE ALERT TYPE
        # ======================================================

        alert_type = AlertType.objects.filter(
            code=alert_code,
            category="STAGE",
            is_active=True,
        ).first()

        if not alert_type:
            logger.error(
                "AlertType with code=%s and category=STAGE not found",
                alert_code,
            )
            return

        # ======================================================
        # BUILD LINE-BY-LINE REMARKS
        # ======================================================

        remarks = (
            f"Controller: {controller_id}\n"
            f"Stage: {stage.name if stage else 'Not mapped'}\n"
            f"Device: {device_id}\n"
            f"Status: {status_value or 'Not provided'}\n"
            f"Topic: {topic}\n"
            f"Event: {event}"
        )

        if reason:
            remarks += f"\nReason: {reason.replace('_', ' ').title()}"

        # ======================================================
        # CREATE POWER ALERT
        # ======================================================

        alert = Alert.objects.create(
            stage=stage,
            alert_type=alert_type,
            title=title,
            message=message,
            source="SYSTEM",
            severity=severity,
            status="ACTIVE",
            triggered_at=triggered_at,
            remarks=remarks,
        )

        logger.info(
            "%s ALERT CREATED | Alert ID: %s | Device: %s | Stage: %s",
            alert_code,
            alert.id,
            device_id,
            stage.name if stage else "Not mapped",
        )

        # ======================================================
        # FETCH STAGE ALERT TYPE
        # ======================================================

        alert_type = AlertType.objects.filter(
            code=alert_code,
            category="STAGE",
            is_active=True,
        ).first()

        if not alert_type:
            logger.error(
                "AlertType with code=%s and category=STAGE not found",
                alert_code,
            )
            return

        # ======================================================
        # CREATE POWER ALERT
        # ======================================================

        alert = Alert.objects.create(
            stage=stage,
            alert_type=alert_type,
            title=title,
            message=message,
            source="SYSTEM",
            severity=severity,
            status="ACTIVE",
            triggered_at=triggered_at,
            remarks=remarks,
        )

        logger.info(
            "%s ALERT CREATED | Alert ID: %s | Device: %s | Stage: %s",
            alert_code,
            alert.id,
            device_id,
            stage.name if stage else "Not mapped",
        )

    # ------------------------------------------------------------------
    # ALERT Handler
    # ------------------------------------------------------------------

    def handle_alert_message(self, topic, payload, controller_id):

        try:
            data = json.loads(payload) if isinstance(payload, (str, bytes)) else payload
        except (json.JSONDecodeError, TypeError):
            logger.exception("Invalid ALERT JSON from %s", controller_id)
            return

        if not isinstance(data, dict):
            logger.warning("ALERT payload must be a JSON object")
            return

        if not controller_id:
            logger.warning("Controller ID missing in ALERT message")
            return

        event = str(data.get("event", "")).strip().upper()

        supported_events = {
            "RTC_DISCONNECTED": {
                "alert_code": "RTC_DISCONNECTED",
                "title": "RTC Disconnected",
                "message": "Controller RTC is disconnected.",
                "default_severity": "CRITICAL",
            },
            "RTC_FAILURE": {
                "alert_code": "RTC_FAILURE",
                "title": "RTC Failure",
                "message": "Controller RTC has failed.",
                "default_severity": "CRITICAL",
            },
            "RTC_CYCLE_PAUSED": {
                "alert_code": "RTC_CYCLE_PAUSED",
                "title": "Cycle Paused",
                "message": "Treatment cycle paused due to invalid RTC data.",
                "default_severity": "CRITICAL",
            },
            "RECOVERY_BLOCKED": {
                "alert_code": "RECOVERY_BLOCKED",
                "title": "Recovery Blocked",
                "message": "Cycle recovery blocked due to invalid RTC data.",
                "default_severity": "HIGH",
            },
            "UART_HANDOFF_BLOCKED": {
                "alert_code": "UART_HANDOFF_BLOCKED",
                "title": "Next Cycle Start Blocked",
                "message": "The next treatment cycle cannot start because the previous cycle is still incomplete.",
                "default_severity": "CRITICAL",
            },
            "COMMAND_REJECTED": {
                "alert_code": "COMMAND_REJECTED",
                "title": "Equipment Command Rejected",
                "message": "Controller rejected an equipment command.",
                "default_severity": "WARNING",
            },
            "CYCLE_ABORTED": {
                "alert_code": "CYCLE_ABORTED",
                "title": "Treatment Cycle Aborted",
                "message": "Treatment cycle was aborted because no water flow was detected.",
                "default_severity": "CRITICAL",
            },
            "WIRELESS_HANDOFF_BLOCKED": {
                "alert_code": "WIRELESS_HANDOFF_BLOCKED",
                "title": "Wireless Handoff Blocked",
                "message": "Wireless handoff blocked because the previous treatment cycle is unresolved.",
                "default_severity": "CRITICAL",
            },
            "FLOW_CHECK_FAILED": {
                "alert_code": "FLOW_CHECK_FAILED",
                "title": "Flow Check Failed",
                "message": "No valid water flow was detected during the flow-check operation.",
                "default_severity": "CRITICAL",
            },
        }

        if event not in supported_events:
            logger.info(
                "No Alert configured for event: %s | Controller: %s",
                event,
                controller_id,
            )
            return

        config = supported_events[event]

        alert_type = AlertType.objects.filter(
            code=config["alert_code"],
            category="SYSTEM",
            is_active=True,
        ).first()

        if not alert_type:
            logger.error(
                "AlertType with code=%s not found.",
                config["alert_code"],
            )
            return

        stage = TreatmentStage.objects.filter(
            controller_id__iexact=controller_id
        ).first()

        device_id = str(data.get("device_id") or controller_id).strip()
        reason = str(data.get("reason") or "").strip()

        severity = (
            str(data.get("severity") or config["default_severity"]).strip().upper()
        )

        if severity not in ["LOW", "MEDIUM", "HIGH", "CRITICAL"]:
            severity = config["default_severity"]

        remarks = config["message"]

        if event == "COMMAND_REJECTED" and reason:
            remarks = (
                f"Controller {controller_id} rejected the requested command. "
                f"Reason: {reason.replace('_', ' ').title()}."
            )

        elif event == "FLOW_CHECK_FAILED" and reason:
            remarks = (
                f"Controller {controller_id} failed the water flow check. "
                f"Reason: {reason.replace('_', ' ').title()}."
            )

        elif event == "POWER_ON":
            remarks = (
                f"Controller {controller_id} reported that the equipment "
                "is ONLINE. Power ON event received successfully through MQTT."
            )

        elif event == "POWER_OFF":
            remarks = (
                f"Controller {controller_id} reported that the equipment "
                "is OFFLINE. Power OFF event received through MQTT."
            )

        remarks = (
            f"{remarks} "
            f"Device: {device_id}. "
            f"Communication: MQTT. "
            f"Topic: {topic}."
        )

        try:
            alert = Alert.objects.create(
                stage=stage,
                alert_type=alert_type,
                title=config["title"],
                message=f"Controller {device_id}: {config['message']}",
                source="SYSTEM",
                severity=severity,
                status="ACTIVE",
                triggered_at=timezone.now(),
                remarks=remarks,
            )

            logger.info(
                "ALERT CREATED | ID: %s | Event: %s | Controller: %s | Severity: %s",
                alert.id,
                event,
                controller_id,
                severity,
            )

        except Exception:
            logger.exception(
                "FAILED TO CREATE ALERT | Event: %s | Controller: %s",
                event,
                controller_id,
            )

    # ------------------------------------------------------------------
    #                               Main message router
    # ------------------------------------------------------------------
    def handle_device_message(self, message):
        """Ensure DB connections are fresh around each MQTT callback."""
        close_old_connections()
        try:
            self._dispatch_device_message(message)
        finally:
            close_old_connections()

    def _dispatch_device_message(self, message):

        received_at = getattr(message, "received_at", None) or timezone.now()
        topic = message.topic
        payload = self.subscriber.decode_message(message)

        topic_parts = topic.split("/")

        if (
            len(topic_parts) != 4
            or not topic_parts[2]
            or topic_parts[0:2] != ["aquapod", "test"]
        ):
            logger.warning("Unknown MQTT topic received: %s", topic)
            return

        if getattr(message, "retain", False) and topic_parts[3].lower() in {
            "ack",
            "status",
            "completion",
            "heartbeat",
            "power",
        }:
            logger.warning("Retained control telemetry ignored | Topic: %s", topic)
            return

        controller_id = topic_parts[2]

        if topic_parts[3].lower() == "completion":
            message_type = "completion_ack"
        else:
            message_type = topic_parts[3].lower()

        if controller_id == "Controller009" and message_type in {
            "data",
            "alert",
            "status",
        }:
            from water_quality.telemetry import handle_sensor_message

            if getattr(message, "retain", False):
                return
            try:
                if handle_sensor_message(message_type, payload, received_at):
                    return
            except Exception:
                logger.exception("Failed to process sensor message on %s", topic)
                return

        suppress_status_output = is_print_suppressed_topic(topic)

        if not suppress_status_output:
            logger.debug(
                "MQTT MESSAGE RECEIVED | Controller: %s | Type: %s | Payload: %s",
                controller_id,
                message_type,
                payload,
            )

        # =====================================================
        #                COMPLETION ACK
        # =====================================================

        if message_type == "completion_ack":

            print(
                "\n========== COMPLETION ACK RECEIVED ==========",
                flush=True,
            )

            print(f"Topic         : {topic}", flush=True)
            print(f"Controller ID : {controller_id}", flush=True)

            try:
                data = (
                    json.loads(payload)
                    if isinstance(payload, (str, bytes))
                    else payload
                )

                print(
                    "Payload       :",
                    json.dumps(data, indent=4, default=str),
                    flush=True,
                )

            except (json.JSONDecodeError, TypeError, UnicodeDecodeError):

                print(f"Raw Payload   : {payload}", flush=True)

            print(
                "=============================================\n",
                flush=True,
            )

            self.handle_completion_message(
                topic=topic,
                payload=payload,
                controller_id=controller_id,
                received_at=received_at,
            )

        # =====================================================
        #                     NORMAL ACK
        # =====================================================

        elif message_type == "ack":

            self.handle_ack_message(
                topic=topic,
                payload=payload,
                controller_id=controller_id,
                received_at=received_at,
            )

            logger.debug(
                "CONTROLLER ACK RECEIVED | %s",
                controller_id,
            )

        # =====================================================
        #                        STATUS
        # =====================================================

        elif message_type == "status":

            self.handle_status_message(
                topic=topic,
                payload=payload,
                controller_id=controller_id,
                received_at=received_at,
            )

            if not suppress_status_output:
                logger.info(
                    "CONTROLLER STATUS RECEIVED | %s",
                    controller_id,
                )

        # =====================================================
        #                         ALERT
        # =====================================================

        elif message_type == "alert":

            self.handle_alert_message(
                topic=topic,
                payload=payload,
                controller_id=controller_id,
            )

            logger.info(
                "CONTROLLER ALERT PROCESSED | %s",
                controller_id,
            )

        # =====================================================
        #                         POWER
        # =====================================================

        elif message_type == "power":

            self.handle_power_message(
                topic=topic,
                payload=payload,
                controller_id=controller_id,
            )

            logger.info(
                "CONTROLLER POWER RECEIVED | %s",
                controller_id,
            )

        # =====================================================
        #                       HEARTBEAT
        # =====================================================

        elif message_type == "heartbeat":

            self.handle_heartbeat_message(
                received_at=received_at,
                payload=payload,
                controller_id=controller_id,
            )

            logger.info(
                "CONTROLLER HEARTBEAT RECEIVED | %s",
                controller_id,
            )

        else:

            logger.warning(
                "Unsupported MQTT message type: %s",
                message_type,
            )

    # ------------------------------------------------------------------
    #                               Properties
    # ------------------------------------------------------------------
    @property
    def is_running(self):
        return self._started

    @property
    def is_connected(self):
        return self.command_client.subscriptions_ready and self.client.is_connected
