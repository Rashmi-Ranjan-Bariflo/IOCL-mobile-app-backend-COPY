"""Reconcile dosing manual timeouts and eligible pump rejections without acknowledging the command."""

from datetime import timedelta

from django.core.cache import cache
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from redis import RedisError

from equipment.models import EquipmentManualExecution
from treatment_process.models import (
    StageBatch,
    StageBatchEquipmentExecution,
    StageBatchEventLog,
    StageEquipmentConfig,
)
from .heartbeat import DOSING_CONTROLLERS
from .redis_bus import redis_bus

OUTPUTS = {
    f"{controller}_{asset}": field
    for controller in DOSING_CONTROLLERS
    for asset, field in (
        ("inletpump", "Inlet_Pump"),
        ("outletpump", "Outlet_Pump"),
        ("compressor", "compressor"),
        ("stepper", "stepper"),
    )
}
PUMP_IDS = [asset for asset in OUTPUTS if asset.endswith("pump")]
PUMP_CONTACTOR_FAULT = Q(
    event="OFF_REJECTED",
    parsed_payload__ack__accepted=False,
    parsed_payload__ack__command="OFF",
    parsed_payload__ack__reason="CONTACTOR_FAULT",
    device_id__in=PUMP_IDS,
)
RECOVERABLE_COMMANDS = Q(event__in=("ON_ACK_TIMEOUT", "OFF_ACK_TIMEOUT")) | Q(
    event="ON_REJECTED",
    parsed_payload__ack__accepted=False,
    parsed_payload__ack__command="ON",
    parsed_payload__ack__reason__in=("PUMP_BUSY", "PUMP002_BUSY", "ASSET_DISABLED"),
    device_id__in=PUMP_IDS,
) | Q(
    event="OFF_REJECTED",
    parsed_payload__ack__accepted=False,
    parsed_payload__ack__command="OFF",
    parsed_payload__ack__reason__in=("ASSET_DISABLED", "PUMP_ALREADY_OFF"),
    device_id__in=PUMP_IDS,
)


def confirmed_off(data, asset):
    if not isinstance(data, dict) or asset not in OUTPUTS:
        return False
    return (
        str(data.get("controller_id")).casefold() == asset.partition("_")[0]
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
            row.topic == f"aquapod/test/{asset.partition('_')[0].capitalize()}/status"
            and row.event == "ASSET_STATUS"
            and confirmed_off(row.parsed_payload, asset)
            for row in samples
        )
    )


def enablement_confirmed(records, samples, enabled):
    for record in records:
        ack = record.parsed_payload.get("ack")
        if not isinstance(ack, dict) or ack.get("reason") != "ASSET_DISABLED":
            continue
        # A rejected stop can be reconciled while disabled. A start needs re-enabling.
        if record.event == "ON_REJECTED" and enabled is not True:
            return False
        if not isinstance(enabled, bool) or any(
            row.parsed_payload.get("enabled") is not enabled for row in samples
        ):
            return False
    return True


def live_and_idle(asset, config_id, after):
    controller = asset.partition("_")[0]
    key = f"mqtt_pending:{controller}:{asset}"
    try:
        report = cache.get(f"mqtt_reported_state:{controller}:{asset}")
        return (
            isinstance(report, dict)
            and report.get("config_id") == config_id
            and after.timestamp() < report["received_timestamp"]
            and 0 <= timezone.now().timestamp() - report["received_timestamp"] <= 6
            and confirmed_off(report.get("payload"), asset)
            and cache.get(key) is None
            and cache.get(key + ":OFF") is None
            and redis_bus.client.get(f"iocl:controller:heartbeat:{controller}")
            == "ALIVE"
        )
    except (RedisError, KeyError, TypeError):
        return False


def reconcile_dosing(config_id):
    return _reconcile_off(config_id, RECOVERABLE_COMMANDS)


def reconcile_verified_fault(config_id, event_id, user):
    if not user.is_active or not user.is_staff:
        return False
    return _reconcile_off(config_id, PUMP_CONTACTOR_FAULT & Q(pk=event_id), user.pk)


@transaction.atomic
def _reconcile_off(config_id, eligible, verified_by=None):
    events = StageBatchEventLog.objects
    config = (
        StageEquipmentConfig.objects.select_for_update(of=("self",))
        .select_related("stage", "equipment")
        .filter(
            pk=config_id,
            is_active=True,
            status="ACTIVE",
            current_state="OFF",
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
    if asset not in OUTPUTS or stage.controller_id.casefold() != asset.partition("_")[0]:
        return False
    logs = events.filter(stage=stage, equipment=equipment)
    records = list(
        logs.select_for_update()
        .filter(
            eligible,
            message_type="ACK",
            reason="RECONCILIATION_REQUIRED",
            controller_id__iexact=stage.controller_id,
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
    if not enablement_confirmed(records, samples, config.enabled):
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
        if verified_by is not None:
            record.parsed_payload["reconciliation"].update(
                source="MAINTENANCE_VERIFIED", verified_by_id=verified_by,
            )
        record.reason = "RECONCILED_OFF"
        record.save(update_fields=["reason", "parsed_payload"])
    return True


def reconcile_after_status(config_id):
    # Avoid locking equipment on every routine status message.
    if StageBatchEventLog.objects.filter(
        RECOVERABLE_COMMANDS,
        parsed_payload__config_id=config_id,
        reason="RECONCILIATION_REQUIRED",
    ).exists():
        reconcile_dosing(config_id)
