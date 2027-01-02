import json
from statistics import mean

from django.core.cache import cache
from django.db import transaction
from django.db.models import Count
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from redis.exceptions import RedisError
from rest_framework import serializers
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from mqtt.heartbeat import SENSING_HEARTBEAT_TTL, sensing_heartbeat, sensing_ready
from mqtt.redis_bus import publish_mqtt_command
from mqtt.topics import ASSET_CONTROL
from treatment_process.models import StageBatchEventLog, TreatmentStage
from .serializers import WaterQualityReadingSerializer
from .telemetry import (
    PARAMETERS, SENSING_ASSETS, STATUS_KEY, live_key, sensor_equipment, stage_equipment,
)


class InactiveStageEquipment(Exception):
    pass


def get_device(user, equipment_id, stage_id=None, asset=None):
    stages = TreatmentStage.objects.filter(
        controller_id="Controller009",
        stage_type="SENSING",
        is_active=True,
    )
    if not user.is_staff:
        stages = stages.filter(user=user)
    if stage_id is not None:
        stages = stages.filter(pk=stage_id)
    stage = get_object_or_404(stages)
    if asset is None or asset == "water-quality-sensor":
        devices = sensor_equipment(stage)
    else:
        devices = stage_equipment(stage)
    if asset:
        devices = devices.filter(code=SENSING_ASSETS[asset])
    try:
        device = devices.get(pk=equipment_id)
    except devices.model.DoesNotExist:
        if asset:
            inactive = stage.equipment_configurations.filter(
                equipment_id=equipment_id,
                equipment__user_id=stage.user_id,
                equipment__code=SENSING_ASSETS[asset],
                is_active=False,
            ).first()
            if inactive:
                raise InactiveStageEquipment(inactive)
        raise Http404("No Equipment matches the given query.")
    return stage, device


def active_errors(stage, device):
    return device.alerts.filter(
        stage=stage,
        alert_type__code="SENSOR_ERROR",
        status__in=["ACTIVE", "ACKNOWLEDGED"],
    )


class CommandInput(serializers.Serializer):
    stage_id = serializers.IntegerField(
        required=False, min_value=1, max_value=2**63 - 1
    )


class SensorCommand(APIView):
    permission_classes = [IsAuthenticated]
    command = None
    asset = None

    def post(self, request, equipment_id):
        if not 0 < equipment_id < 2**63:
            return Response({"detail": "Invalid equipment ID."}, status=400)
        if (
            isinstance(request.data, dict)
            and "equipment_id" in request.data
            and str(request.data["equipment_id"]) != str(equipment_id)
        ):
            return Response({"detail": "Conflicting equipment IDs."}, status=400)
        form = CommandInput(data=request.data)
        form.is_valid(raise_exception=True)
        try:
            stage, device = get_device(
                request.user, equipment_id, asset=self.asset, **form.validated_data
            )
        except InactiveStageEquipment as exc:
            config = exc.args[0]
            return Response({
                "detail": "Equipment configuration is inactive for this stage.",
                "code": "INACTIVE_STAGE_EQUIPMENT",
                "config_id": config.pk,
                "stage_id": config.stage_id,
                "equipment_id": config.equipment_id,
                "configuration_status": config.status,
                "current_state": config.current_state,
            }, status=409)
        payload = {"asset_id": device.code, "command": self.command}
        if self.asset is None:
            # Preserve the original /sensor/ command format.
            payload["controller_id"] = stage.controller_id

        if self.command in {"ENABLE", "ON"}:
            config = stage.equipment_configurations.filter(equipment=device).first()
            if config and config.status == "INACTIVE":
                from equipment.views import _reactivate_config_if_heartbeat_alive

                # Recheck under lock so a concurrent fault or maintenance change wins.
                with transaction.atomic():
                    config = stage.equipment_configurations.select_for_update().get(pk=config.pk)
                    _reactivate_config_if_heartbeat_alive(stage, config, stage.controller_id)
            if config and (not config.is_active or config.status != "ACTIVE"):
                return Response({
                    "detail": "Equipment configuration is not active.",
                    "configuration_status": config.status,
                    "current_state": config.current_state,
                }, status=409)
            fault = active_errors(stage, device).order_by("-triggered_at", "-pk").first()
            if fault:
                return Response({
                    "detail": "An unresolved sensor alert blocks this command.",
                    "alert_id": fault.pk,
                    "reason": fault.message,
                    "triggered_at": fault.triggered_at,
                }, status=409)

        try:
            if self.command == "ON":
                report = sensing_heartbeat()
                if not report:
                    return Response({
                        "detail": "Waiting for a fresh Controller009 heartbeat.",
                        "code": "HEARTBEAT_UNAVAILABLE",
                        "timeout_seconds": SENSING_HEARTBEAT_TTL,
                    }, status=409)
                if not sensing_ready(report):
                    return Response({
                        "detail": "Controller has not confirmed readiness.",
                        "code": "CONTROLLER_NOT_READY",
                        **report,
                    }, status=409)
                if not config or config.enabled is not True:
                    return Response({"detail": "Enable the equipment first."}, status=409)
            if self.asset:
                from equipment.views import sensing_command_response

                return sensing_command_response(request, stage, device, self.asset, self.command)

            listeners = publish_mqtt_command(
                topic=ASSET_CONTROL.format(stage.controller_id),
                payload=json.dumps(payload),
                qos=1,
            )
        except RedisError:
            listeners = 0
        if not listeners:
            return Response({"detail": "MQTT worker unavailable."}, status=503)
        return Response(
            {"success": True, "status": "submitted", "data": payload}, status=202
        )


class LiveReading(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, equipment_id):
        _, device = get_device(request.user, equipment_id)
        try:
            sample = cache.get(live_key(device))
        except RedisError:
            return Response({"detail": "Live readings unavailable."}, status=503)
        if not sample:
            return Response({"detail": "No fresh reading."}, status=404)
        return Response(
            {"success": True, "data": sample}, headers={"Cache-Control": "no-store"}
        )


def reading_summary(rows):
    samples = {}
    for timestamp, code, value in rows:
        sample = samples.setdefault(timestamp, {"recorded_at": timestamp})
        sample[code.lower()] = value

    average = {}
    for field in PARAMETERS:
        values = [sample[field] for sample in samples.values() if field in sample]
        average[field] = float(round(mean(values), 4)) if values else None
        for sample in samples.values():
            if field in sample:
                sample[field] = float(sample[field])

    interval = None
    if len(samples) > 1:
        span = next(reversed(samples)) - next(iter(samples))
        interval = round(span.total_seconds() / (len(samples) - 1), 2)

    return {
        "reading_interval_seconds": interval,
        "total_readings": len(samples),
        "average": average,
        "count": len(samples),
        "readings": list(samples.values()),
    }


def cycle_info(cycle, device):
    end = cycle.ended_at
    if cycle.status == "RUNNING":
        end = timezone.now()
    return {
        "cycle_id": cycle.pk,
        "equipment_id": device.pk,
        "asset_id": device.code,
        "request_id": cycle.request_id,
        "started_at": cycle.started_at,
        "ended_at": cycle.ended_at,
        "status": cycle.status,
        "duration_seconds": round((end - cycle.started_at).total_seconds(), 2) if end else None,
    }


def cycle_response(cycle, device):
    rows = cycle.readings.filter(equipment=device, source="SENSOR").order_by(
        "recorded_at", "pk"
    ).values_list("recorded_at", "parameter__code", "value")
    data = {**cycle_info(cycle, device), **reading_summary(rows)}
    return Response({"success": True, "data": data}, headers={"Cache-Control": "no-store"})


class CycleList(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, equipment_id):
        stage, device = get_device(request.user, equipment_id)
        cycles = device.water_quality_cycles.filter(stage=stage).annotate(
            total_readings=Count("readings__recorded_at", distinct=True)
        ).order_by("-started_at", "-pk")
        pages = PageNumberPagination()
        pages.page_size = 50
        page = pages.paginate_queryset(cycles, request)
        return pages.get_paginated_response([
            {**cycle_info(cycle, device), "total_readings": cycle.total_readings}
            for cycle in page
        ])


class CycleDetail(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, equipment_id, cycle_id=None):
        stage, device = get_device(request.user, equipment_id)
        cycles = device.water_quality_cycles.filter(stage=stage)
        cycle = cycles.first() if cycle_id is None else get_object_or_404(cycles, pk=cycle_id)
        if not cycle:
            return Response({"detail": "No sensor cycles found."}, status=404)
        return cycle_response(cycle, device)


class RunReadings(APIView):
    """Return the samples between one acknowledged ON and its completion."""

    permission_classes = [IsAuthenticated]

    def get(self, request, equipment_id):
        stage, device = get_device(request.user, equipment_id)
        requested = request.query_params.get("request_id")
        cycles = device.water_quality_cycles.filter(stage=stage)
        if requested is not None:
            cycles = cycles.filter(request_id=requested)
        cycle = cycles.first()
        if cycle:
            return cycle_response(cycle, device)

        # Compatibility for historical commands without a persisted cycle.
        events = StageBatchEventLog.objects.filter(stage=stage, equipment=device)
        starts = events.filter(
            message_type="ACK", event="BACKEND_COMMAND_TIMING_ON", reason="COMMAND_ACK_TIMING",
        )
        selected = starts if requested is None else starts.filter(parsed_payload__request_id=requested)
        run = selected.order_by("-received_at", "-pk").first()
        if not run:
            return Response({"detail": "No matching acknowledged ON command."}, status=404)

        started_at = parse_datetime(run.parsed_payload["ack_received_at"])
        # A missing completion must never include samples from a later command.
        following = starts.filter(pk__gt=run.pk).order_by("pk").first()
        cutoff = parse_datetime(following.parsed_payload["ack_received_at"]) if following else timezone.now()
        completion = events.filter(
            message_type="COMPLETION", event="SENSOR_COMPLETED",
            parsed_payload__state="IDLE", parsed_payload__reason="TIME_COMPLETED",
            received_at__gte=started_at, received_at__lt=cutoff,
        ).order_by("received_at").first()
        ended_at = completion.received_at if completion else None
        rows = device.water_quality_readings.filter(
            source="SENSOR", recorded_at__gte=started_at, recorded_at__lt=ended_at or cutoff,
        ).order_by("recorded_at", "pk").values_list("recorded_at", "parameter__code", "value")

        duration = None
        run_status = "INCOMPLETE"
        if ended_at:
            run_status = "COMPLETED"
            duration = round((ended_at - started_at).total_seconds(), 2)
        elif not following and stage.equipment_configurations.filter(
            equipment=device, current_state="ON",
        ).exists():
            run_status = "RUNNING"
            duration = round((cutoff - started_at).total_seconds(), 2)

        return Response({
            "success": True,
            "data": {
                "equipment_id": device.pk,
                "asset_id": device.code,
                "request_id": run.parsed_payload["request_id"],
                "started_at": started_at,
                "ended_at": ended_at,
                "status": run_status,
                "duration_seconds": duration,
                "cycle_id": None,
                **reading_summary(rows),
            },
        }, headers={"Cache-Control": "no-store"})


class ReadingHistory(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, equipment_id):
        _, device = get_device(request.user, equipment_id)
        rows = device.water_quality_readings.select_related("parameter").order_by(
            "-recorded_at", "-pk"
        )
        pages = PageNumberPagination()
        pages.page_size = 100
        page = pages.paginate_queryset(rows, request)
        return pages.get_paginated_response(
            WaterQualityReadingSerializer(page, many=True).data
        )


def sensor_status(stage, device):
    config = stage.equipment_configurations.filter(equipment=device).first()
    try:
        report = cache.get(STATUS_KEY) or {}
        heartbeat = sensing_heartbeat()
        sample = cache.get(live_key(device))
    except RedisError:
        return Response({"detail": "Sensor status unavailable."}, status=503)
    ack = (
        StageBatchEventLog.objects.filter(
            stage=stage,
            equipment=device,
            message_type="ACK",
        )
        .order_by("-received_at", "-pk")
        .first()
    )
    alert = active_errors(stage, device).order_by("-triggered_at").first()
    return Response(
        {
            "success": True,
            "data": {
                "stage_id": stage.pk,
                "equipment_id": device.pk,
                "asset_id": device.code,
                "controller_id": stage.controller_id,
                "controller_status": stage.controller_status,
                "configuration_status": config.status if config else None,
                "current_state": config.current_state if config else None,
                "controller_state": report.get("controller_state"),
                "system_ready": heartbeat.get("system_ready"),
                "heartbeat": heartbeat.get("heartbeat"),
                "heartbeat_received_at": heartbeat.get("received_at"),
                "last_ack": ack.parsed_payload if ack else None,
                "last_ack_at": ack.received_at if ack else None,
                "fault_active": True if alert else heartbeat.get("fault_active"),
                "reason": alert.message if alert else None,
                "received_at": sample["recorded_at"] if sample else None,
            },
        },
        headers={"Cache-Control": "no-store"},
    )
