import json
import logging
from decimal import Decimal

from django.core.cache import cache
from django.db import transaction
from django.db.models import Q

from equipment.models import Equipment

from alerts.models import Alert, AlertType
from treatment_process.models import TreatmentStage
from .models import WaterQualityParameter, WaterQualityReading

logger = logging.getLogger(__name__)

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
def save_readings(equipment, data, received_at):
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
                parameter=parameter,
                value=value,
                unit=parameter.unit or unit,
                recorded_at=received_at,
                source="SENSOR",
                status=status,
            )
        )
    WaterQualityReading.objects.bulk_create(readings)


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

    save_readings(equipment, data, received_at)
    sample = {field: data[field] for field in PARAMETERS}
    sample.update(
        equipment_id=equipment.pk,
        asset_id=equipment.code,
        controller_id=stage.controller_id,
        recorded_at=received_at.isoformat(),
        valid=True,
    )
    cache.set(key, sample, timeout=60)
    return True


def sensor_equipment(stage):
    configs = stage.equipment_configurations.all()
    enabled = configs.filter(is_active=True).values("equipment_id")
    disabled = configs.filter(is_active=False).values("equipment_id")
    return (
        Equipment.objects.filter(
            Q(treatment_stages=stage) | Q(pk__in=enabled),
            Q(equipment_type__name__iexact="Sensor")
            | Q(equipment_type__name__iexact="Water Quality Sensor"),
            user_id=stage.user_id,
            is_active=True,
            equipment_type__is_active=True,
        )
        .exclude(pk__in=disabled)
        .distinct()
    )


def live_key(equipment):
    return f"water_quality:controller009:{equipment.pk}:latest"
