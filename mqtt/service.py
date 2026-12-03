import logging
import json

from .client import MQTTClient
from .publisher import MQTTPublisher
from .subscriber import MQTTSubscriber
from .topics import MQTT_SUBSCRIPTION_TOPICS
from django.utils import timezone
from django.db import transaction
from .topics import (
    MQTT_SUBSCRIPTION_TOPICS,
    DEVICE_STATUS,
)
from treatment_process.models import (
    TreatmentStage,
    StageBatch,
    StageBatchEventLog,
    StageBatchEquipmentExecution,
    StageEquipmentConfig,
    StageEquipmentConfig
)
from mqtt.redis_bus import redis_bus
from treatment_process.models import TreatmentStage
import redis
from datetime import datetime

# Import Alert models (adjust the path according to your project structure)
from alerts.models import AlertType, Alert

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
            print(
                f"\nMQTT PERFORMANCE | "
                f"Handler: {func.__name__} | "
                f"Execution Time: {elapsed_ms:.3f} ms\n",
                flush=True,
            )

    return wrapper


class MQTTService:
    """
    Main service that connects to MQTT broker, subscribes to topics,
    and processes incoming messages from controllers (ACK, STATUS, POWER, etc.)
    """

    def __init__(self):
        self.client = MQTTClient()
        self._started = False

        self.publisher = MQTTPublisher(self.client)
        self.subscriber = MQTTSubscriber(self.client)

        # Set the main message handler
        self.subscriber.set_message_handler(self.handle_device_message)

        # Subscribe to all configured topics at startup
        for topic in MQTT_SUBSCRIPTION_TOPICS:
            self.subscriber.subscribe(topic, qos=1)

    def start(self):
        """Start the MQTT service (connect + subscribe)."""
        if self._started:
            logger.warning("MQTT service is already running.")
            return

        # Connect to MQTT broker
        self.client.connect()

        # Make sure we subscribe to all required topics
        subscribed_topics = set(MQTT_SUBSCRIPTION_TOPICS)
        subscribed_topics.add(DEVICE_STATUS)

        for topic in subscribed_topics:
            self.subscriber.subscribe(topic, qos=1)

        self._started = True
        logger.info("MQTT service started successfully.")

    def stop(self):
        """Stop the MQTT service and disconnect from broker."""
        if not self._started:
            return

        self.client.disconnect()
        self._started = False
        logger.info("MQTT service stopped successfully.")

    # ------------------------------------------------------------------
    # ACK Handler
    # ------------------------------------------------------------------
    @measure_execution
    def handle_ack_message(self, topic, payload, controller_id):
        """
        Process ACK messages from controller.
        - Stores the ACK in StageBatchEventLog
        - Moves StageBatch from SENT → PENDING when COMMAND_RECEIVED is received
        """
        try:
            data = json.loads(payload) if isinstance(payload, str) else payload
        except (json.JSONDecodeError, TypeError):
            logger.exception("Invalid ACK JSON received from %s", controller_id)
            return

        if not isinstance(data, dict):
            logger.warning("ACK payload must be a JSON object: %s", controller_id)
            return

        payload_controller = str(data.get("controller_id", "")).strip()
        event = str(data.get("event", "")).strip().upper()

        # Validate controller_id
        if (
            not payload_controller
            or payload_controller.lower() != controller_id.lower()
        ):
            logger.warning("ACK controller ID mismatch: %s", controller_id)
            return

        # Find the related TreatmentStage
        stage = TreatmentStage.objects.filter(
            controller_id__iexact=controller_id
        ).first()

        if not stage:
            logger.warning("No treatment stage found for controller %s", controller_id)
            return

        device_id = data.get("device_id")
        device_date = data.get("date")
        device_time = data.get("time")
        reason = data.get("reason")

        with transaction.atomic():
            # Look for the latest batch that is still in SENT status
            batch = (
                StageBatch.objects.select_for_update()
                .filter(stage=stage, status__in=["SENT"])
                .order_by("-created_at")
                .first()
            )

            # Always store the ACK event (even if no batch found)
            event_log = StageBatchEventLog.objects.create(
                stage_batch=batch,
                stage=stage,
                controller_id=controller_id,
                device_id=device_id,
                topic=topic,
                message_type="ACK",
                event=event,
                reason=reason,
                device_date=device_date,
                device_time=device_time,
                raw_payload=(
                    payload if isinstance(payload, str) else json.dumps(payload)
                ),
                parsed_payload=data,
            )

            if not batch:
                logger.warning(
                    "ACK stored without matching active batch. Controller: %s",
                    controller_id,
                )
                return

            # Move batch from SENT → PENDING when we receive COMMAND_RECEIVED
            if event == "COMMAND_RECEIVED" and batch.status == "SENT":
                batch.status = "PENDING"
                batch.save(update_fields=["status", "updated_at"])

                logger.info(
                    "STAGE BATCH UPDATED | Batch: %s | SENT -> PENDING",
                    batch.batch_number,
                )

            elif event == "COMMAND_REJECTED" and batch.status == "SENT":
                batch.status = "REJECTED"
                batch.save(update_fields=["status", "updated_at"])

                logger.info(
                    "STAGE BATCH UPDATED | Batch: %s | SENT -> PENDING",
                    batch.batch_number,
                )


            logger.info(
                "ACK STORED | Event Log ID: %s | Batch: %s",
                event_log.id,
                batch.batch_number,
            )

    # ------------------------------------------------------------------
    # STATUS Handler
    # ------------------------------------------------------------------
    @measure_execution
    def handle_heartbeat_message(self, payload, controller_id):
        """
        Process controller heartbeat and refresh its Redis TTL.
        Heartbeats are not stored individually in the database.
        """
        try:
            data = (
                json.loads(payload)
                if isinstance(payload, str)
                else payload
            )

            if not isinstance(data, dict):
                logger.warning(
                    "Invalid heartbeat payload | Controller: %s",
                    controller_id,
                )
                return

            payload_controller = str(
                data.get("controller_id", "")
            ).strip()

            heartbeat = str(
                data.get("Heartbeat", "")
            ).strip().upper()

            if payload_controller.casefold() != controller_id.casefold():
                logger.warning(
                    "Heartbeat controller mismatch | Topic: %s | Payload: %s",
                    controller_id,
                    payload_controller,
                )
                return

            if heartbeat != "ALIVE":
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

            redis_key = (
                f"iocl:controller:heartbeat:{controller_id.casefold()}"
            )

            # Refresh heartbeat TTL to 15 seconds.
            redis_bus.client.set(
                redis_key,
                "ALIVE",
                ex=15,
            )

            # Update database only if the controller is currently offline.
            # Mark stage ONLINE
            if stage.controller_status != "ONLINE":

                TreatmentStage.objects.filter(
                    pk=stage.pk,
                    controller_status="OFFLINE",
                ).update(
                    controller_status="ONLINE"
                )

                # Activate eligible equipment configurations
                updated_configs = StageEquipmentConfig.objects.filter(
                    stage_id=stage.pk,
                    is_active=True,
                    status="INACTIVE",
                ).update(
                    status="ACTIVE"
                )

                logger.info(
                    "CONTROLLER ONLINE | Stage: %s | Activated Configurations: %s",
                    stage.name,
                    updated_configs,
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

    @measure_execution
    def handle_status_message(self, topic, payload, controller_id):
        """
        Process STATUS messages from controller.
        - Stores every event in StageBatchEventLog
        - Updates StageEquipmentConfig (ON/OFF + timestamps)
        - Creates / completes StageBatchEquipmentExecution records
        - Moves batch to RUNNING or COMPLETED when appropriate
        """
        try:
            data = json.loads(payload) if isinstance(payload, str) else payload
        except (json.JSONDecodeError, TypeError):
            logger.exception("Invalid STATUS JSON from %s", controller_id)
            return

        if not isinstance(data, dict):
            logger.warning("STATUS payload must be a JSON object")
            return

        # Validate controller
        payload_controller = str(data.get("controller_id", "")).strip()
        if (
            not payload_controller
            or payload_controller.lower() != controller_id.lower()
        ):
            logger.warning("STATUS controller ID mismatch: %s", controller_id)
            return

        event = str(data.get("event", "")).strip().upper()
        device_id = str(data.get("device_id", "")).strip()

        if not event:
            logger.warning("STATUS event is missing from %s", controller_id)
            return

        # Find treatment stage
        stage = TreatmentStage.objects.filter(
            controller_id__iexact=controller_id
        ).first()

        if not stage:
            logger.warning("No treatment stage found for %s", controller_id)
            return

        # Try to find the equipment by device_id
        equipment = None
        if device_id:
            equipment = stage.equipments.filter(code__iexact=device_id).first()

        if device_id and not equipment and device_id.lower() != controller_id.lower():
            logger.warning(
                "Equipment %s not found under stage %s",
                device_id,
                stage.name,
            )

        # Mapping of important events → how we should treat them
        event_mapping = {
            "VALVE_OPENED": {
                "operation": "VALVE",
                "payload_field": "valve",
                "expected_state": "ON",
                "new_state": "ON",
                "action": "START",
            },
            "VALVE_CLOSED": {
                "operation": "VALVE",
                "payload_field": "valve",
                "expected_state": "OFF",
                "new_state": "OFF",
                "action": "END",
            },
            "PUMP_STARTED": {
                "operation": "PUMP",
                "payload_field": "pump",
                "expected_state": "ON",
                "new_state": "ON",
                "action": "START",
            },
            "PUMP_STOPPED": {
                "operation": "PUMP",
                "payload_field": "pump",
                "expected_state": "OFF",
                "new_state": "OFF",
                "action": "END",
            },
        }

        raw_payload = payload if isinstance(payload, str) else json.dumps(payload)

        with transaction.atomic():
            # Find latest open batch
            batch = (
                StageBatch.objects.select_for_update()
                .filter(stage=stage, status__in=["SENT", "PENDING", "RUNNING"])
                .order_by("-created_at")
                .first()
            )

            # Always store the event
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

            if not batch:
                logger.warning(
                    "STATUS stored without active batch | Controller: %s | Event: %s",
                    controller_id,
                    event,
                )
                return

            # Update overall batch status
            if event == "CYCLE_COMPLETED":
                print("++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++")

                if batch.status in ["SENT", "PENDING", "RUNNING"]:
                    batch.status = "COMPLETED"
                    batch.completed_at = event_log.received_at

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
                    logger.info("STAGE BATCH COMPLETED | Batch: %s", batch.batch_number)

            elif event in ["CYCLE_ABORTED", "RECOVERY_BLOCKED"]:
                print("--------------------------------------------------------------------------------------------------")
                if batch.status in ["PENDING","RUNNING"]:
                    batch.status = "STOPPED"
                    batch.completed_at = event_log.received_at
    
                    batch.save(
                        update_fields=["status","completed_at","updated_at"]
                    )
                    logger.info("STAGE BATCH ABORTED | Batch: %s", batch.batch_number)


            # Validate the event against the payload field
            transition = event_mapping.get(event)
            valid_transition = False

            if transition and equipment:
                reported_state = (
                    str(data.get(transition["payload_field"], "")).strip().upper()
                )

                if reported_state == transition["expected_state"]:
                    valid_transition = True
                else:
                    logger.warning(
                        "Event/state mismatch | Event: %s | Device: %s | "
                        "Expected: %s | Received: %s",
                        event,
                        device_id,
                        transition["expected_state"],
                        reported_state,
                    )

            # Update StageEquipmentConfig (start/end time + state)
            if valid_transition:
                config = StageEquipmentConfig.objects.filter(
                    stage=stage,
                    equipment=equipment,
                    is_active=True,
                ).first()

                if not config:
                    logger.warning(
                        "Active equipment configuration not found | Stage: %s | Equipment: %s",
                        stage.name,
                        equipment.code,
                    )
                else:
                    # received_time = timezone.localtime(event_log.received_at).time()
                    received_time = datetime.strptime(
                        str(data.get("time")),
                        "%H:%M:%S"
                    ).time()

                    if transition["action"] == "START":
                        # Only set start_time if it was previously OFF
                        if config.current_state != "ON":
                            config.current_state = "ON"
                            config.start_time = received_time
                            config.end_time = None
                            config.duration_seconds = None
                            config.save(
                                update_fields=[
                                    "current_state",
                                    "start_time",
                                    "end_time",
                                    "duration_seconds",
                                    "updated_at",
                                ]
                            )

                    elif transition["action"] == "END":
                        config.current_state = "OFF"
                        config.end_time = received_time
                        config.save(
                            update_fields=["current_state", "end_time", "updated_at"]
                        )

            
            # Get exact device timestamp from STATUS payload
            device_datetime = None

            try:
                device_datetime = datetime.strptime(
                    f"{data.get('date')} {data.get('time')}",
                    "%Y-%m-%d %H:%M:%S"
                )

                # Convert naive device datetime into timezone-aware datetime
                if timezone.is_naive(device_datetime):
                    device_datetime = timezone.make_aware(
                        device_datetime,
                        timezone.get_current_timezone()
                    )

            except (ValueError, TypeError):
                logger.warning(
                    "Invalid device timestamp | Event: %s | Date: %s | Time: %s",
                    event,
                    data.get("date"),
                    data.get("time"),
                )


            if valid_transition:
                operation = transition["operation"]

                if transition["action"] == "START":
                    existing_execution = StageBatchEquipmentExecution.objects.filter(
                        stage_batch=batch,
                        equipment=equipment,
                        operation_name=operation,
                        status="RUNNING",
                    ).first()

                    if not existing_execution:
                        StageBatchEquipmentExecution.objects.create(
                            stage_batch=batch,
                            equipment=equipment,
                            operation_name=operation,
                            start_event=event,
                            started_at=device_datetime,
                            status="RUNNING",
                        )
                        logger.info(
                            "%s EXECUTION STARTED | Batch: %s | Equipment: %s",
                            operation,
                            batch.batch_number,
                            equipment.code,
                        )

                elif transition["action"] == "END":
                    execution = (
                        StageBatchEquipmentExecution.objects.filter(
                            stage_batch=batch,
                            equipment=equipment,
                            operation_name=operation,
                            status="RUNNING",
                        )
                        .order_by("-started_at")
                        .first()
                    )

                    if execution:
                        completed_at = device_datetime
                        execution.end_event = event
                        execution.completed_at = completed_at
                        execution.duration_seconds = max(
                            0,
                            int((completed_at - execution.started_at).total_seconds()),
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

                        StageEquipmentConfig.objects.filter(
                            stage=stage,
                            equipment=equipment,
                            is_active=True,
                        ).update(duration_seconds=execution.duration_seconds)

                        logger.info(
                            "%s EXECUTION COMPLETED | Batch: %s | Equipment: %s | Duration: %s s",
                            
                            batch.batch_number,
                            equipment.code,
                            execution.duration_seconds,
                        )
                    else:
                        logger.warning(
                            "No running %s execution found | Batch: %s | Equipment: %s",
                            operation,
                            batch.batch_number,
                            equipment.code,
                        )

            # # Update overall batch status
            # if event == "CYCLE_COMPLETED":
            #     print("++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++++")

            #     if batch.status in ["SENT", "PENDING", "RUNNING"]:
            #         batch.status = "COMPLETED"
            #         batch.completed_at = event_log.received_at

            #         if not batch.started_at:
            #             batch.started_at = batch.created_at

            #         batch.save(
            #             update_fields=[
            #                 "status",
            #                 "started_at",
            #                 "completed_at",
            #                 "updated_at",
            #             ]
            #         )
            #         logger.info("STAGE BATCH COMPLETED | Batch: %s", batch.batch_number)

            if (
                valid_transition
                and transition["action"] == "START"
                and batch.status == "PENDING"
            ):
                batch.status = "RUNNING"
                if not batch.started_at:
                    batch.started_at = event_log.received_at
                batch.save(update_fields=["status", "started_at", "updated_at"])

            logger.info(
                "STATUS EVENT STORED | Log ID: %s | Event: %s | Batch: %s",
                event_log.id,
                event,
                batch.batch_number,
            )

            # if event == "CYCLE_ABORTED":
            #     print("--------------------------------------------------------------------------------------------------")
            #     if batch.status in ["PENDING","RUNNING"]:
            #         batch.status = "STOPPED"
            #         batch.completed_at = event_log.received_at

            #         batch.save(
            #             update_fields=["status","completed_at","updated_at"]
            #         )
            #         logger.info("STAGE BATCH ABORTED | Batch: %s", batch.batch_number)

    

    # ------------------------------------------------------------------
    # POWER Handler  ←  METHOD
    # ------------------------------------------------------------------
    @measure_execution
    def handle_power_message(self, topic, payload, controller_id):

        try:
            data = json.loads(payload) if isinstance(payload, str) else payload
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
            data = json.loads(payload) if isinstance(payload, str) else payload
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

        topic = message.topic
        payload = self.subscriber.decode_message(message)

        topic_parts = topic.split("/")

        if len(topic_parts) != 4 or topic_parts[0:2] != ["aquapod", "test"]:
            logger.warning("Unknown MQTT topic received: %s", topic)
            return

        controller_id = topic_parts[2]
        message_type = topic_parts[3].lower()

        logger.info(
            "MQTT MESSAGE RECEIVED | Controller: %s | Type: %s | Payload: %s",
            controller_id,
            message_type,
            payload,
        )

        if message_type == "ack":
            self.handle_ack_message(
                topic=topic,
                payload=payload,
                controller_id=controller_id,
            )
            logger.info("CONTROLLER ACK RECEIVED | %s", controller_id)

        elif message_type == "status":
            self.handle_status_message(
                topic=topic,
                payload=payload,
                controller_id=controller_id,
            )
            logger.info("CONTROLLER STATUS RECEIVED | %s", controller_id)

        elif message_type == "alert":
            self.handle_alert_message(
                topic=topic,
                payload=payload,
                controller_id=controller_id,
            )
            logger.info("CONTROLLER ALERT PROCESSED | %s", controller_id)

        elif message_type == "power":
            self.handle_power_message(
                topic=topic,
                payload=payload,
                controller_id=controller_id,
            )
            logger.info("CONTROLLER POWER RECEIVED | %s", controller_id)

        elif message_type == "heartbeat":
            self.handle_heartbeat_message(
                payload=payload,
                controller_id=controller_id,
            )
            logger.info("CONTROLLER HEARTBEAT RECEIVED | %s", controller_id)

        else:
            logger.warning("Unsupported MQTT message type: %s", message_type)

    # ------------------------------------------------------------------
    #                               Properties
    # ------------------------------------------------------------------
    @property
    def is_running(self):
        return self._started

    @property
    def is_connected(self):
        return self.client.is_connected
