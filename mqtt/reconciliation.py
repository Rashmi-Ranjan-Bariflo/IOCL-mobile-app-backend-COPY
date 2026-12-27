"""Reconcile Controller006 manual timeouts without acknowledging the command."""

from datetime import timedelta

from django.core.cache import cache
from django.db import transaction
from django.utils import timezone
from redis import RedisError

from equipment.models import EquipmentManualExecution
from treatment_process.models import (
    StageBatch,
    StageBatchEquipmentExecution,
    StageBatchEventLog,
    StageEquipmentConfig,
)
from .redis_bus import redis_bus

OUTPUTS = {
    "controller006_inletpump": "Inlet_Pump",
    "controller006_outletpump": "Outlet_Pump",
    "controller006_compressor": "compressor",
    "controller006_stepper": "stepper",
}
TIMEOUTS = ("ON_ACK_TIMEOUT", "OFF_ACK_TIMEOUT")


def confirmed_off(data, asset):
    if not isinstance(data, dict) or asset not in OUTPUTS:
        return False
    return (
        str(data.get("controller_id")).casefold() == "controller006"
        and str(data.get("asset_id")).casefold() == asset
        and data.get("event") == "ASSET_STATUS"
        and data.get("state") == "IDLE"
        and data.get("controller_state", "IDLE") in ("READY", "IDLE")
        and data.get(OUTPUTS[asset]) == "OFF"
        and data.get("contactor") == "OFF"
        and data.get("fault_active") is False
        and data.get("completion_pending") is False
        and data.get("feedback_valid", True) is True
        and data.get("contactor_active", False) is False
        and data.get("reason", "NONE") in ("NONE", "MANUAL_OFF")
        and data.get("start_delay_cleared", True) is True
        and data.get("delay_remaining_ms", 0) == 0
        and data.get("system_ready", True) is True
        and data.get("configuration_locked", False) is False
        and all(
            data.get(key, "OFF") == "OFF" for key in ("pump", "motor", "stepper_motor")
        )
    )


def stable_off(samples, asset, now):
    # Ordered by server receipt. Duplicate deliveries cannot satisfy the time span.
    return (
        len(samples) >= 3
        and 0 <= (now - samples[-1].received_at).total_seconds() <= 6
        and (samples[-1].received_at - samples[0].received_at).total_seconds() >= 10
        and all(
            (b.received_at - a.received_at).total_seconds() <= 7
            for a, b in zip(samples, samples[1:])
        )
        and all(
            row.topic == "aquapod/test/Controller006/status"
            and row.event == "ASSET_STATUS"
            and confirmed_off(row.parsed_payload, asset)
            for row in samples
        )
    )


def live_and_idle(asset, config_id, after):
    key = f"mqtt_pending:controller006:{asset}"
    try:
        report = cache.get(f"mqtt_reported_state:controller006:{asset}")
        return (
            isinstance(report, dict)
            and report.get("config_id") == config_id
            and after.timestamp() < report["received_timestamp"]
            and 0 <= timezone.now().timestamp() - report["received_timestamp"] <= 6
            and confirmed_off(report.get("payload"), asset)
            and cache.get(key) is None
            and cache.get(key + ":OFF") is None
            and redis_bus.client.get("iocl:controller:heartbeat:controller006")
            == "ALIVE"
        )
    except (RedisError, KeyError, TypeError):
        return False


@transaction.atomic
def reconcile_controller006(config_id):
    events = StageBatchEventLog.objects
    config = (
        StageEquipmentConfig.objects.select_for_update(of=("self",))
        .select_related("stage", "equipment")
        .filter(
            pk=config_id,
            is_active=True,
            status="ACTIVE",
            current_state="OFF",
            stage__controller_id__iexact="Controller006",
            stage__controller_status="ONLINE",
            stage__is_active=True,
            equipment__is_active=True,
        )
        .first()
    )
    if not config:
        return False
    stage, equipment = config.stage, config.equipment
    asset = equipment.code.casefold()
    if asset not in OUTPUTS:
        return False
    logs = events.filter(stage=stage, equipment=equipment)
    records = list(
        logs.select_for_update()
        .filter(
            message_type="ACK",
            reason="RECONCILIATION_REQUIRED",
            event__in=TIMEOUTS,
            controller_id__iexact="Controller006",
            device_id__iexact=asset,
            parsed_payload__config_id=config_id,
        )
        .order_by("received_at", "pk")
    )
    if not records:
        return False
    after = records[-1].received_at
    now = timezone.now()
    samples = list(
        logs.filter(
            message_type="STATUS",
            received_at__gt=max(after, now - timedelta(seconds=20)),
        ).order_by("received_at", "pk")
    )
    if not stable_off(samples, asset, now):
        return False
    if (
        EquipmentManualExecution.objects.filter(
            stage=stage, equipment=equipment, action="ON", ended_at__isnull=True
        ).exists()
        or StageBatch.objects.filter(
            stage=stage, status__in=["SENT", "PENDING", "RUNNING"]
        ).exists()
        or StageBatchEquipmentExecution.objects.filter(
            stage_batch__stage=stage, equipment=equipment, status="RUNNING"
        ).exists()
        or not live_and_idle(asset, config_id, after)
    ):
        return False
    for record in records:
        record.parsed_payload["reconciliation"] = {
            "original_reason": record.reason,
            "confirmed_state": "OFF",
            "at": now.isoformat(),
            "status_event_id": samples[-1].pk,
            "first_status_event_id": samples[0].pk,
            "source": "AUTO_TELEMETRY",
        }
        record.reason = "RECONCILED_OFF"
        record.save(update_fields=["reason", "parsed_payload"])
    return True


def reconcile_after_status(config_id):
    # Avoid locking equipment on every routine status message.
    if StageBatchEventLog.objects.filter(
        parsed_payload__config_id=config_id,
        controller_id__iexact="Controller006",
        reason="RECONCILIATION_REQUIRED",
        event__in=TIMEOUTS,
    ).exists():
        reconcile_controller006(config_id)
