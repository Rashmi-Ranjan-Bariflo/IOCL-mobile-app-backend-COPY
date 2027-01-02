from django.db import migrations
from django.db.models import Q


def backfill(apps, schema_editor):
    db = schema_editor.connection.alias
    events = apps.get_model("treatment_process", "StageBatchEventLog").objects.using(db)
    cycles = apps.get_model("water_quality", "WaterQualityCycle").objects.using(db)
    readings = apps.get_model("water_quality", "WaterQualityReading").objects.using(db)
    history = events.filter(
        controller_id="Controller009", stage_id__isnull=False, equipment_id__isnull=False,
        device_id__iexact="Controller009_Water_Quality_Check_Sensor1",
    ).filter(
        Q(message_type="ACK", parsed_payload__command="ON", parsed_payload__accepted=True)
        | Q(event="BACKEND_COMMAND_TIMING_ON", reason="COMMAND_ACK_TIMING")
        | Q(message_type="COMPLETION", event="SENSOR_COMPLETED")
    ).order_by("received_at", "pk")

    # Only backfill bounded runs. Leave ambiguous samples unassigned.
    pending = {}
    for event in history.iterator():
        key = (event.stage_id, event.equipment_id)
        payload = event.parsed_payload or {}
        start = pending.get(key)
        if event.event == "BACKEND_COMMAND_TIMING_ON":
            if start and (event.received_at - start["started_at"]).total_seconds() <= 5:
                start["request_id"] = payload.get("request_id")
        elif event.message_type == "ACK":
            if payload.get("status") not in (None, "ACCEPTED", "SUCCESS"):
                continue
            tick = payload.get("timestamp")
            if start and tick is not None and tick == start["start_tick"]:
                continue
            pending[key] = dict(
                stage_id=event.stage_id, equipment_id=event.equipment_id,
                started_at=event.received_at, start_tick=tick if type(tick) is int else None,
                request_id=payload.get("request_id"),
            )
        elif start and payload.get("state") == "IDLE" and payload.get("reason") == "TIME_COMPLETED":
            end_tick = payload.get("timestamp")
            if type(end_tick) is int and start["start_tick"] is not None and end_tick < start["start_tick"]:
                continue
            cycle = cycles.create(**start, ended_at=event.received_at, status="COMPLETED")
            readings.filter(
                equipment_id=event.equipment_id, cycle_id__isnull=True, source="SENSOR",
                recorded_at__gte=cycle.started_at, recorded_at__lt=cycle.ended_at,
            ).update(cycle_id=cycle.pk)
            del pending[key]


class Migration(migrations.Migration):
    dependencies = [("water_quality", "0003_water_quality_cycles")]
    operations = [migrations.RunPython(backfill, migrations.RunPython.noop)]
