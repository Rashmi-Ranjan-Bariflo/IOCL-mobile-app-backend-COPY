import json

from django.core.cache import cache
from django.shortcuts import get_object_or_404
from redis.exceptions import RedisError
from rest_framework import serializers
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from mqtt.redis_bus import publish_mqtt_command
from mqtt.topics import ASSET_CONTROL
from treatment_process.models import StageBatchEventLog, TreatmentStage
from .serializers import WaterQualityReadingSerializer
from .telemetry import STATUS_KEY, STATUS_TTL, live_key, sensor_equipment


def get_device(user, equipment_id, stage_id=None):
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
    return stage, get_object_or_404(sensor_equipment(stage), pk=equipment_id)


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
        stage, device = get_device(request.user, equipment_id, **form.validated_data)
        payload = {
            "controller_id": stage.controller_id,
            "asset_id": device.code,
            "command": self.command,
        }
        try:
            if self.command == "ON":
                config = stage.equipment_configurations.filter(equipment=device).first()
                if (config and config.status != "ACTIVE") or active_errors(
                    stage, device
                ).exists():
                    return Response(
                        {"detail": "Check sensor faults and configuration."}, status=409
                    )
                report = cache.get(STATUS_KEY) or {}
                if not report:
                    last = (
                        StageBatchEventLog.objects.filter(
                            stage=stage,
                            message_type="STATUS",
                            event="SYSTEM_STATUS",
                        )
                        .order_by("-received_at")
                        .first()
                    )
                    return Response(
                        {
                            "detail": f"No fresh SYSTEM_STATUS cached for {stage.controller_id}.",
                            "code": "STATUS_UNAVAILABLE",
                            "last_status_at": last.received_at if last else None,
                            "timeout_seconds": STATUS_TTL,
                        },
                        status=409,
                    )
                if (
                    report.get("system_ready") is not True
                    or report.get("controller_state") != "READY"
                ):
                    return Response(
                        {
                            "detail": "Controller has not confirmed readiness.",
                            "code": "CONTROLLER_NOT_READY",
                            "controller_state": report.get("controller_state"),
                            "system_ready": report.get("system_ready"),
                        },
                        status=409,
                    )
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
    try:
        report = cache.get(STATUS_KEY) or {}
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
                "controller_state": report.get("controller_state"),
                "system_ready": report.get("system_ready"),
                "last_ack": ack.parsed_payload if ack else None,
                "last_ack_at": ack.received_at if ack else None,
                "fault_active": True if alert else (False if sample else None),
                "reason": alert.message if alert else None,
                "received_at": sample["recorded_at"] if sample else None,
            },
        },
        headers={"Cache-Control": "no-store"},
    )
