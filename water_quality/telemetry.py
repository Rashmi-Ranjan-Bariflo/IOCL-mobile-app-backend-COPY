import json
import logging
from decimal import Decimal

from django.core.cache import cache
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from equipment.models import Equipment

from alerts.models import Alert, AlertType
from treatment_process.models import StageBatchEventLog, StageEquipmentConfig, TreatmentStage
from .models import WaterQualityCycle, WaterQualityParameter, WaterQualityReading

logger = logging.getLogger(__name__)

# Firmware asset IDs are case sensitive.
SENSING_ASSETS = {
    "waste-water-inlet-pump": "Controller009_Waste_Water_InLet_Pump1",
    "outlet-pump": "Controller009_OutLet_Pump1",
    "treated-water-inlet-pump": "Controller009_Treated_Water_InLet_Pump1",
    "level-sensor": "Controller009_Level_Sensor1",
    "water-quality-sensor": "Controller009_Water_Quality_Check_Sensor1",
}

STATUS_KEY = "water_quality:controller009:status"
STATUS_TTL = 60

# Default units for new parameters. Existing database settings take priority.
PARAMETERS = {
    "temperature": ("Temperature", "°C"),
    "cod": ("Chemical Oxygen Demand", "mg/L"),
    "bod": ("Biochemical Oxygen Demand", "mg/L"),
    "toc": ("Total Organic Carbon", "mg/L"),
    "turbidity": ("Turbidity", "NTU"),
}


@transaction.atomic
def save_readings(stage, equipment, data, received_at):
    # Serialize packet assignment with the ACK and completion handlers.
    StageEquipmentConfig.objects.select_for_update().filter(stage=stage, equipment=equipment).first()
    cycle = WaterQualityCycle.objects.select_for_update().filter(
        stage=stage, equipment=equipment, status="RUNNING", started_at__lte=received_at,
    ).first()
    tick = data.get("timestamp")
    if type(tick) is not int or not 0 <= tick < 2**63:
        tick = None
    if cycle and tick is not None:
        if cycle.start_tick is not None and tick < cycle.start_tick:
            return False
        if cycle.readings.filter(device_tick=tick).exists():
            return False
    readings = []
    for code, (name, unit) in PARAMETERS.items():
        parameter, _ = WaterQualityParameter.objects.get_or_create(
            code__iexact=code,
            defaults={"code": code.upper(), "name": name, "unit": unit},
        )
        if not parameter.is_active:
            continue
        value = Decimal(str(data[code]))
        status = "NORMAL"
        if parameter.min_value is not None and value < parameter.min_value:
            status = "WARNING"
        if parameter.max_value is not None and value > parameter.max_value:
            status = "WARNING"
        readings.append(
            WaterQualityReading(
                equipment=equipment,
                cycle=cycle, device_tick=tick,
                parameter=parameter,
                value=value,
                unit=parameter.unit or unit,
                recorded_at=received_at,
                source="SENSOR",
                status=status,
            )
        )
    WaterQualityReading.objects.bulk_create(readings)
    return cycle.pk if cycle else None


@transaction.atomic
def save_error(stage, equipment, data, received_at):
    alert_type, _ = AlertType.objects.get_or_create(
        code="SENSOR_ERROR", defaults={"name": "Sensor error", "category": "SENSOR"}
    )
    Alert.objects.create(
        stage=stage,
        equipment=equipment,
        alert_type=alert_type,
        source="SENSOR",
        title="Water quality sensor error",
        message=data.get("reason") or "Unknown sensor error",
        remarks=json.dumps(data),
        triggered_at=received_at,
    )


def handle_sensor_message(kind, payload, received_at):
    """Return False to let the existing MQTT handler process other events."""
    data = json.loads(payload)
    if not isinstance(data, dict) or data.get("controller_id") != "Controller009":
        return True

    event = data.get("event")
    if kind == "status":
        if event == "SYSTEM_STATUS":
            cache.set(STATUS_KEY, data, timeout=STATUS_TTL)
        return False
    if kind == "alert" and event != "SENSOR_ERROR":
        return False

    stage = TreatmentStage.objects.filter(
        controller_id="Controller009",
        stage_type="SENSING",
        is_active=True,
    ).first()
    if not stage:
        logger.warning("Controller009 has no active sensing stage")
        return True

    devices = sensor_equipment(stage)
    if "asset_id" in data:
        devices = devices.filter(code=data["asset_id"])
    # With no asset ID, never guess between multiple sensors.
    matches = list(devices[:2])
    if len(matches) != 1:
        logger.warning("Cannot identify a unique Controller009 sensor")
        return True

    equipment = matches[0]
    key = live_key(equipment)
    if kind == "alert":
        save_error(stage, equipment, data, received_at)
        cache.delete(key)
        return True

    if event != "WATER_QUALITY_DATA":
        return True
    if data.get("valid") is not True:
        cache.delete(key)
        return True
    for field in PARAMETERS:
        value = data.get(field)
        if type(value) not in (int, float) or not -1e8 < value < 1e8:
            logger.warning("Invalid water quality value for %s", field)
            return True

    cycle_id = save_readings(stage, equipment, data, received_at)
    if cycle_id is False:
        return True
    sample = {field: data[field] for field in PARAMETERS}
    sample.update(
        cycle_id=cycle_id,
        equipment_id=equipment.pk,
        asset_id=equipment.code,
        controller_id=stage.controller_id,
        recorded_at=received_at.isoformat(),
        valid=True,
    )
    cache.set(key, sample, timeout=60)
    return True


def stage_equipment(stage):
    configs = stage.equipment_configurations.all()
    enabled = configs.filter(is_active=True).values("equipment_id")
    disabled = configs.filter(is_active=False).values("equipment_id")
    return (
        Equipment.objects.filter(
            Q(treatment_stages=stage) | Q(pk__in=enabled),
            user_id=stage.user_id,
            is_active=True,
            equipment_type__is_active=True,
        )
        .exclude(pk__in=disabled)
        .distinct()
    )


def sensor_equipment(stage):
    # A level sensor may also be registered under the generic Sensor type.
    return stage_equipment(stage).filter(
        Q(equipment_type__name__iexact="Sensor")
        | Q(equipment_type__name__iexact="Water Quality Sensor")
    ).exclude(code__iexact=SENSING_ASSETS["level-sensor"])


def live_key(equipment):
    return f"water_quality:controller009:{equipment.pk}:latest"


def start_sensing_run(stage, equipment_id, log, received_at):
    """Record an accepted ON, independently of physical feedback."""
    if stage.stage_type != "SENSING" or not stage.is_active:
        return
    config = StageEquipmentConfig.objects.select_for_update().filter(
        stage=stage, equipment_id=equipment_id, is_active=True,
        equipment__is_active=True, equipment__user_id=stage.user_id,
    ).first()
    if not config:
        return
    code = config.equipment.code
    if code not in SENSING_ASSETS.values() or code == SENSING_ASSETS["level-sensor"]:
        return

    # A redelivered ACK must not reopen a run after its completion.
    history = StageBatchEventLog.objects.filter(stage=stage, equipment_id=equipment_id)
    completed = history.filter(
        message_type="COMPLETION", reason="DEVICE_REPORTED_IDLE",
    ).order_by("-pk").first()
    if completed:
        if completed.received_at >= received_at:
            return
        if history.filter(
            message_type="ACK", pk__lt=completed.pk, parsed_payload=log.parsed_payload,
        ).exists():
            return

    if code == SENSING_ASSETS["water-quality-sensor"]:
        tick = log.parsed_payload.get("timestamp")
        if type(tick) is not int or not 0 <= tick < 2**63:
            tick = None
        current = WaterQualityCycle.objects.select_for_update().filter(
            equipment_id=equipment_id, status="RUNNING",
        ).first()
        if current:
            if current.started_at >= received_at or current.start_tick == tick:
                return
            if tick is not None and current.start_tick is not None and tick < current.start_tick:
                return
            current.status = "INCOMPLETE"
            current.save(update_fields=["status"])
        WaterQualityCycle.objects.create(
            stage=stage, equipment_id=equipment_id, started_at=received_at, start_tick=tick,
            request_id=log.parsed_payload.get("request_id") or None,
        )
    elif config.current_state == "ON":
        return

    config.current_state = "ON"
    config.start_time = timezone.localtime(received_at).time()
    config.end_time = None
    config.save(update_fields=["current_state", "start_time", "end_time", "updated_at"])


def complete_sensing_run(config, log, received_at):
    """Apply a timed IDLE report while the MQTT handler holds the config row lock."""
    from datetime import timedelta
    from equipment.models import EquipmentManualExecution

    data = log.parsed_payload
    stage = log.stage
    device = log.equipment
    if (
        log.topic != "aquapod/test/Controller009/completion"
        or stage.stage_type != "SENSING" or not stage.is_active
        or not config.is_active or not device.is_active or device.user_id != stage.user_id
        or data.get("state") != "IDLE" or data.get("reason") != "TIME_COMPLETED"
        or any(data.get(field, "OFF") != "OFF" for field in ("pump", "contactor", "motor"))
    ):
        return

    if log.event == "PUMP_COMPLETED":
        if device.code not in [code for name, code in SENSING_ASSETS.items() if name.endswith("-pump")]:
            return
    elif device.code != SENSING_ASSETS["water-quality-sensor"]:
        return

    seconds = data.get("total_running_time_sec")
    if type(seconds) is not int or not 0 <= seconds <= 2147483647:
        return

    # Device timestamps are uptime, not Unix time. Compare only with the
    # same device's ON ACK and guard against a delayed previous cycle.
    last_on = StageBatchEventLog.objects.filter(
        stage=stage, equipment=device, message_type="ACK",
        parsed_payload__command="ON", parsed_payload__accepted=True,
    ).order_by("-received_at", "-pk").first()
    latest_start = received_at - timedelta(seconds=max(0, seconds - 1))
    if last_on:
        start_tick = last_on.parsed_payload.get("timestamp")
        end_tick = data.get("timestamp")
        if type(start_tick) is int and type(end_tick) is int:
            # Both ticks are device uptime in milliseconds. MQTT delivery can
            # delay the start ACK, so server arrival times may be closer together.
            if end_tick - start_tick < max(1, (seconds - 1) * 1000):
                return
        elif last_on.received_at > latest_start:
            return

    runs = EquipmentManualExecution.objects.select_for_update().filter(
        stage=stage, equipment=device, action="ON", ended_at__isnull=True,
    )
    if runs.filter(started_at__gt=latest_start).exists():
        return

    if log.event == "SENSOR_COMPLETED":
        WaterQualityCycle.objects.filter(
            stage=stage, equipment=device, status="RUNNING", started_at__lte=received_at,
        ).update(status="COMPLETED", ended_at=received_at)

    runs.update(action="OFF", ended_at=received_at, duration_seconds=seconds)
    config.current_state = "OFF"
    config.end_time = timezone.localtime(received_at).time()
    config.save(update_fields=["current_state", "end_time", "updated_at"])
    log.reason = "DEVICE_REPORTED_IDLE"
    log.save(update_fields=["reason"])
