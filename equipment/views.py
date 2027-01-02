import json
import logging
from datetime import datetime, time, timedelta

from django.core.paginator import (
    EmptyPage,
    PageNotAnInteger,
    Paginator,
)
from django.db import models, transaction
from django.db.models import Q
from django.forms.models import model_to_dict
from django.shortcuts import get_object_or_404
from django.utils import timezone

from redis.exceptions import RedisError
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAdminUser, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from mqtt import topics
from mqtt.heartbeat import DOSING_CONTROLLERS, controller_is_online
from mqtt.redis_bus import publish_mqtt_command

from treatment_process.models import (
    StageEquipmentConfig,
    TreatmentStage,
)

from .models import (
    Equipment,
    EquipmentManualExecution,
    EquipmentType,
)

from .serializers import (
    EquipmentStageIdSerializer,
    EquipmentOnOffSerializer,
    EquipmentSerializer,
    EquipmentTypeSerializer,
    MotorOnSerializer,
    StepperMotorOnSerializer,
)

logger = logging.getLogger(__name__)

import json
import logging

from django.core.cache import cache
from django.db import transaction

from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework import status

from treatment_process.models import (
    TreatmentStage,
    StageBatch,
    StageEquipmentConfig,
)

from equipment.models import (
    EquipmentManualExecution,
)

from equipment.serializers import MotorOnSerializer

from mqtt.redis_bus import publish_mqtt_command

logger = logging.getLogger(__name__)


# ==========================================================
#                  EQUIPMENT TYPE LIST / CREATE
# ==========================================================
class EquipmentTypeListCreateView(APIView):

    permission_classes = [AllowAny]

    # ------------------------------------------------------
    # GET - List Equipment Types
    # ------------------------------------------------------
    def get(self, request):

        equipment_types = EquipmentType.objects.all()

        serializer = EquipmentTypeSerializer(
            equipment_types,
            many=True,
        )

        return Response(
            {
                "success": True,
                "message": "Equipment types retrieved successfully.",
                "data": serializer.data,
            },
            status=status.HTTP_200_OK,
        )

    # ------------------------------------------------------
    # POST - Create Equipment Type
    # ------------------------------------------------------
    def post(self, request):

        serializer = EquipmentTypeSerializer(data=request.data)

        if serializer.is_valid():

            equipment_type = serializer.save()

            return Response(
                {
                    "success": True,
                    "message": "Equipment type created successfully.",
                    "data": EquipmentTypeSerializer(equipment_type).data,
                },
                status=status.HTTP_201_CREATED,
            )

        return Response(
            {
                "success": False,
                "message": "Failed to create equipment type.",
                "errors": serializer.errors,
            },
            status=status.HTTP_400_BAD_REQUEST,
        )


# ==========================================================
#                 EQUIPMENT TYPE DETAIL
# ==========================================================
class EquipmentTypeDetailView(APIView):

    permission_classes = [AllowAny]

    # ------------------------------------------------------
    # GET - Equipment Type Detail
    # ------------------------------------------------------
    def get(self, request, pk):

        try:
            equipment_type = EquipmentType.objects.get(pk=pk)

        except EquipmentType.DoesNotExist:

            return Response(
                {
                    "success": False,
                    "message": "Equipment type not found.",
                },
                status=status.HTTP_404_NOT_FOUND,
            )

        serializer = EquipmentTypeSerializer(equipment_type)

        return Response(
            {
                "success": True,
                "data": serializer.data,
            },
            status=status.HTTP_200_OK,
        )

    # ------------------------------------------------------
    # PUT - Update Equipment Type
    # ------------------------------------------------------
    def put(self, request, pk):

        try:
            equipment_type = EquipmentType.objects.get(pk=pk)

        except EquipmentType.DoesNotExist:

            return Response(
                {
                    "success": False,
                    "message": "Equipment type not found.",
                },
                status=status.HTTP_404_NOT_FOUND,
            )

        serializer = EquipmentTypeSerializer(
            equipment_type,
            data=request.data,
        )

        if serializer.is_valid():

            serializer.save()

            return Response(
                {
                    "success": True,
                    "message": "Equipment type updated successfully.",
                    "data": serializer.data,
                },
                status=status.HTTP_200_OK,
            )

        return Response(
            {
                "success": False,
                "message": "Failed to update equipment type.",
                "errors": serializer.errors,
            },
            status=status.HTTP_400_BAD_REQUEST,
        )

    # ------------------------------------------------------
    # PATCH - Partial Update Equipment Type
    # ------------------------------------------------------
    def patch(self, request, pk):

        try:
            equipment_type = EquipmentType.objects.get(pk=pk)

        except EquipmentType.DoesNotExist:

            return Response(
                {
                    "success": False,
                    "message": "Equipment type not found.",
                },
                status=status.HTTP_404_NOT_FOUND,
            )

        serializer = EquipmentTypeSerializer(
            equipment_type,
            data=request.data,
            partial=True,
        )

        if serializer.is_valid():

            serializer.save()

            return Response(
                {
                    "success": True,
                    "message": "Equipment type updated successfully.",
                    "data": serializer.data,
                },
                status=status.HTTP_200_OK,
            )

        return Response(
            {
                "success": False,
                "message": "Failed to update equipment type.",
                "errors": serializer.errors,
            },
            status=status.HTTP_400_BAD_REQUEST,
        )

    # ------------------------------------------------------
    # DELETE - Delete Equipment Type
    # ------------------------------------------------------
    def delete(self, request, pk):

        try:
            equipment_type = EquipmentType.objects.get(pk=pk)

        except EquipmentType.DoesNotExist:

            return Response(
                {
                    "success": False,
                    "message": "Equipment type not found.",
                },
                status=status.HTTP_404_NOT_FOUND,
            )

        equipment_type.delete()

        return Response(
            {
                "success": True,
                "message": "Equipment type deleted successfully.",
            },
            status=status.HTTP_200_OK,
        )


# ==========================================================
#                  EQUIPMENT LIST / CREATE
# ==========================================================
class EquipmentListCreateView(APIView):

    permission_classes = [AllowAny]

    # ------------------------------------------------------
    # GET - List Equipment
    # ------------------------------------------------------
    def get(self, request):

        equipment = Equipment.objects.select_related(
            "equipment_type",
        ).all()

        serializer = EquipmentSerializer(
            equipment,
            many=True,
        )

        return Response(
            {
                "success": True,
                "message": "Equipment retrieved successfully.",
                "data": serializer.data,
            },
            status=status.HTTP_200_OK,
        )

    # ------------------------------------------------------
    # POST - Create Equipment
    # ------------------------------------------------------

    def post(self, request):
        serializer = EquipmentSerializer(data=request.data)
        if serializer.is_valid():
            serializer.save()
            return Response(
                {
                    "success": True,
                    "message": "Equipment created successfully.",
                    "data": serializer.data,
                },
                status=status.HTTP_201_CREATED,
            )
        return Response(
            {
                "success": False,
                "message": "Failed to create equipment.",
                "errors": serializer.errors,
            },
            status=status.HTTP_400_BAD_REQUEST,
        )


# ==========================================================
#                     EQUIPMENT DETAIL
# ==========================================================
class EquipmentDetailView(APIView):

    permission_classes = [AllowAny]

    # ------------------------------------------------------
    # GET - Equipment Detail
    # ------------------------------------------------------
    def get(self, request, pk):

        try:
            equipment = Equipment.objects.select_related(
                "equipment_type",
            ).get(pk=pk)

        except Equipment.DoesNotExist:

            return Response(
                {
                    "success": False,
                    "message": "Equipment not found.",
                },
                status=status.HTTP_404_NOT_FOUND,
            )

        serializer = EquipmentSerializer(equipment)

        return Response(
            {
                "success": True,
                "data": serializer.data,
            },
            status=status.HTTP_200_OK,
        )

    # ------------------------------------------------------
    # PUT - Update Equipment
    # ------------------------------------------------------
    def put(self, request, pk):

        try:
            equipment = Equipment.objects.get(pk=pk)

        except Equipment.DoesNotExist:

            return Response(
                {
                    "success": False,
                    "message": "Equipment not found.",
                },
                status=status.HTTP_404_NOT_FOUND,
            )

        serializer = EquipmentSerializer(
            equipment,
            data=request.data,
        )

        if serializer.is_valid():

            serializer.save()

            return Response(
                {
                    "success": True,
                    "message": "Equipment updated successfully.",
                    "data": serializer.data,
                },
                status=status.HTTP_200_OK,
            )

        return Response(
            {
                "success": False,
                "message": "Failed to update equipment.",
                "errors": serializer.errors,
            },
            status=status.HTTP_400_BAD_REQUEST,
        )

    # ------------------------------------------------------
    # PATCH - Partial Update Equipment
    # ------------------------------------------------------
    def patch(self, request, pk):

        try:
            equipment = Equipment.objects.get(pk=pk)

        except Equipment.DoesNotExist:

            return Response(
                {
                    "success": False,
                    "message": "Equipment not found.",
                },
                status=status.HTTP_404_NOT_FOUND,
            )

        serializer = EquipmentSerializer(
            equipment,
            data=request.data,
            partial=True,
        )

        if serializer.is_valid():

            serializer.save()

            return Response(
                {
                    "success": True,
                    "message": "Equipment updated successfully.",
                    "data": serializer.data,
                },
                status=status.HTTP_200_OK,
            )

        return Response(
            {
                "success": False,
                "message": "Failed to update equipment.",
                "errors": serializer.errors,
            },
            status=status.HTTP_400_BAD_REQUEST,
        )

    # ------------------------------------------------------
    # DELETE - Delete Equipment
    # ------------------------------------------------------
    def delete(self, request, pk):

        try:
            equipment = Equipment.objects.get(pk=pk)

        except Equipment.DoesNotExist:

            return Response(
                {
                    "success": False,
                    "message": "Equipment not found.",
                },
                status=status.HTTP_404_NOT_FOUND,
            )

        equipment.delete()

        return Response(
            {
                "success": True,
                "message": "Equipment deleted successfully.",
            },
            status=status.HTTP_200_OK,
        )


# ===================================================
#                 VALVE ON VIEW
# ===================================================
def _is_registered_stage_equipment(stage, equipment):
    """Return True when stage and equipment are active, uniquely coded, and linked."""
    controller = str(stage.controller_id or "").strip()
    asset = str(equipment.code or "").strip()
    return (
        stage.is_active
        and equipment.is_active
        and bool(controller)
        and bool(asset)
        and stage.user_id == equipment.user_id
        and stage.equipments.filter(pk=equipment.pk).exists()
        and TreatmentStage.objects.filter(controller_id__iexact=controller).count() == 1
        and Equipment.objects.filter(code__iexact=asset).count() == 1
    )


def _initialize_manual_configuration(stage, equipment):
    """Initialize from registered stage membership, without assuming physical state."""
    if not _is_registered_stage_equipment(stage, equipment):
        return Response(
            {
                "success": False,
                "detail": "Equipment is not registered to this stage.",
                "error_code": "ASSET_MAPPING_REQUIRED",
                "command_sent": False,
            },
            status=status.HTTP_409_CONFLICT,
        )
    with transaction.atomic():
        config, created = StageEquipmentConfig.objects.get_or_create(
            stage=stage,
            equipment=equipment,
            defaults={
                "status": "INACTIVE",
                "is_active": False,
                "duration_seconds": None,
            },
        )
    return Response(
        {
            "success": False,
            "detail": "Configuration initialized or recovered; commissioning and physical state verification are required before operation.",
            "data": {
                "config_id": config.pk,
                "configuration_created": created,
                "error_code": "COMMISSIONING_REQUIRED",
                "command_sent": False,
                "physical_state_confirmed": False,
                "verified_state": None,
            },
        },
        status=status.HTTP_409_CONFLICT,
    )


def _asset_enabled_cache_key(controller_id, asset_id):
    return f"manual:asset_enabled:{str(controller_id or '').strip().casefold()}:{str(asset_id or '').strip().casefold()}"


def _get_fresh_reported_state(controller_id, asset_id, max_age_seconds=20):
    from django.core.cache import cache

    controller_code = str(controller_id or "").strip().casefold()
    asset_code = str(asset_id or "").strip().casefold()
    if not controller_code or not asset_code:
        return None
    reported = cache.get(f"mqtt_reported_state:{controller_code}:{asset_code}")
    if not isinstance(reported, dict):
        return None
    received_ts = reported.get("received_timestamp")
    if isinstance(received_ts, (int, float)):
        if timezone.now().timestamp() - received_ts > max_age_seconds:
            return None
    return reported


def _get_stage_controller_equipment_entries(stage, controller_id, type_keyword):
    """Return (equipment, config_or_none) pairs belonging to stage's active controller."""
    controller_code = str(controller_id or "").strip().casefold()
    configs = list(
        StageEquipmentConfig.objects.select_related(
            "equipment", "equipment__equipment_type"
        ).filter(
            stage=stage,
            is_active=True,
            equipment__is_active=True,
            equipment__equipment_type__name__icontains=type_keyword,
        )
    )
    entries_by_eq_id = {cfg.equipment_id: (cfg.equipment, cfg) for cfg in configs}
    if controller_code:
        prefix = f"{controller_code}_"
        extra_eqs = (
            stage.equipments.select_related("equipment_type")
            .filter(
                is_active=True,
                equipment_type__name__icontains=type_keyword,
                code__istartswith=prefix,
            )
            .exclude(id__in=entries_by_eq_id.keys())
        )
        for eq in extra_eqs:
            cfg = StageEquipmentConfig.objects.filter(stage=stage, equipment=eq).first()
            entries_by_eq_id[eq.id] = (eq, cfg)
    return list(entries_by_eq_id.values())


def _is_valve_currently_active(stage, eq, config, controller_id):
    from django.core.cache import cache

    controller_code = str(controller_id or "").strip().casefold()
    asset_code = str(eq.code or "").strip().casefold()
    if config and config.current_state == "ON":
        return True
    if EquipmentManualExecution.objects.filter(
        stage=stage,
        equipment=eq,
        action="ON",
        ended_at__isnull=True,
    ).exists():
        return True
    if cache.get(_asset_enabled_cache_key(controller_id, eq.code)) is True:
        return True
    if (
        controller_code
        and asset_code
        and cache.get(f"mqtt_pending:{controller_code}:{asset_code}")
    ):
        return True
    reported = _get_fresh_reported_state(controller_id, eq.code)
    if reported:
        if (
            reported.get("enabled") is True
            or str(reported.get("reported_output_state") or "").upper() == "ON"
        ):
            return True
        if str(reported.get("reported_state") or "").strip().upper() in {
            "ON",
            "OPEN",
            "RUNNING",
            "ENABLED",
        }:
            return True
    return False


def _find_other_active_valve(stage, equipment, controller_id):
    """Return (other_equipment, other_config) if another valve on the stage is active/ON."""
    for other_eq, other_cfg in _get_stage_controller_equipment_entries(
        stage, controller_id, "valve"
    ):
        if other_eq.id == equipment.id:
            continue
        if _is_valve_currently_active(stage, other_eq, other_cfg, controller_id):
            return other_eq, other_cfg
    return None


def _ensure_compressor_valve_interlock(stage, controller_id):
    """Require exactly one active valve before enabling/starting a compressor when stage has valves."""
    valve_entries = _get_stage_controller_equipment_entries(
        stage, controller_id, "valve"
    )
    if not valve_entries:
        return None
    active_valves = [
        (eq, cfg)
        for eq, cfg in valve_entries
        if _is_valve_currently_active(stage, eq, cfg, controller_id)
    ]
    if len(active_valves) == 0:
        return Response(
            {
                "success": False,
                "detail": "Enable a valve first before enabling or starting the compressor.",
                "data": {
                    "error_code": "VALVE_INTERLOCK_REQUIRED",
                    "stage_id": stage.id,
                    "controller_id": controller_id,
                    "active_valves": [],
                },
            },
            status=status.HTTP_409_CONFLICT,
        )
    if len(active_valves) > 1:
        return Response(
            {
                "success": False,
                "detail": "Only one valve can run at a time. Disable extra active valves first.",
                "data": {
                    "error_code": "VALVE_MUTUAL_EXCLUSION",
                    "stage_id": stage.id,
                    "controller_id": controller_id,
                    "active_valves": [
                        {"id": eq.id, "name": eq.name, "code": eq.code}
                        for eq, _ in active_valves
                    ],
                },
            },
            status=status.HTTP_409_CONFLICT,
        )
    return None


def _has_running_compressor_on_stage(stage, controller_id):
    """Return (comp_eq, comp_cfg) if any compressor in stage is currently running."""
    for comp_eq, comp_cfg in _get_stage_controller_equipment_entries(
        stage, controller_id, "compressor"
    ):
        if comp_cfg and comp_cfg.current_state == "ON":
            return comp_eq, comp_cfg
        if EquipmentManualExecution.objects.filter(
            stage=stage,
            equipment=comp_eq,
            action="ON",
            ended_at__isnull=True,
        ).exists():
            return comp_eq, comp_cfg
        reported = _get_fresh_reported_state(controller_id, comp_eq.code)
        if reported:
            payload = (
                reported.get("payload")
                if isinstance(reported.get("payload"), dict)
                else {}
            )
            if str(
                reported.get("reported_state") or ""
            ).strip().upper() == "RUNNING" or (
                str(payload.get("compressor") or "").strip().upper() == "ON"
                and str(payload.get("contactor") or "").strip().upper() == "ON"
                and str(reported.get("reported_state") or "").strip().upper() != "FAULT"
            ):
                return comp_eq, comp_cfg
    return None


def _known_no_start_rejection(phase, payload):
    ack = payload.get("ack") if isinstance(payload, dict) else None
    return (
        phase == "ON_REJECTED"
        and isinstance(ack, dict)
        and ack.get("accepted") is False
        and ack.get("command") == "ON"
        and ack.get("reason") == "PUMP001_COMPLETION_OR_DELAY_PENDING"
    )


def _unresolved_asset_commands(stage, equipment):
    from treatment_process.models import StageBatchEventLog

    return StageBatchEventLog.objects.filter(
        stage=stage,
        equipment=equipment,
        message_type="ACK",
        event__in=["OFF_ACK_TIMEOUT", "OFF_REJECTED", "ON_ACK_TIMEOUT", "ON_REJECTED"],
        reason="RECONCILIATION_REQUIRED",
    ).exclude(
        event="ON_REJECTED",
        parsed_payload__ack__accepted=False,
        parsed_payload__ack__command="ON",
        parsed_payload__ack__reason="PUMP001_COMPLETION_OR_DELAY_PENDING",
    )


class VerifyPumpFaultView(APIView):
    permission_classes = [IsAuthenticated, IsAdminUser]

    def post(self, request, config_id, event_id):
        from mqtt.reconciliation import reconcile_verified_fault

        if (
            not isinstance(request.data, dict)
            or request.data.get("maintenance_verified") is not True
        ):
            return Response(
                {
                    "success": False,
                    "detail": "Confirm the pump is physically stopped, contactor OFF and fault repaired.",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        if not reconcile_verified_fault(config_id, event_id, request.user):
            return Response(
                {
                    "success": False,
                    "detail": "No matching open pump fault or safe OFF conditions could not be verified.",
                },
                status=status.HTTP_409_CONFLICT,
            )
        return Response(
            {
                "success": True,
                "data": {
                    "config_id": config_id,
                    "fault_event_id": event_id,
                    "resolution": "RECONCILED_OFF",
                    "on_command_sent": False,
                },
            }
        )


def _pump_reconciliation_error(
    unresolved, controller_id, asset_id, config_id, conflict
):
    detail = "Previous asset command outcome is unresolved. Physical state reconciliation is required before ON."
    data = {
        "controller_id": controller_id,
        "asset_id": asset_id,
        "config_id": config_id,
        "error_code": "PHYSICAL_RECONCILIATION_REQUIRED",
        "reconciliation_required": True,
        "physical_state_confirmed": False,
        "on_command_sent": False,
    }
    if conflict:
        data["conflicting_feedback"] = conflict
    fault = (
        unresolved.filter(
            event="OFF_REJECTED", parsed_payload__ack__reason="CONTACTOR_FAULT"
        )
        .order_by("-received_at")
        .first()
    )
    if fault:
        detail = (
            "The controller rejected OFF due to a contactor fault. "
            "Maintenance verification is required before ON."
        )
        data.update(
            fault_event_id=fault.pk,
            previous_command="OFF",
            rejection_reason="CONTACTOR_FAULT",
            rejected_at=fault.received_at.isoformat(),
        )
    return Response(
        {"success": False, "detail": detail, "data": data},
        status=status.HTTP_409_CONFLICT,
    )


def _telemetry_reports_active_or_fault(reported):
    """Return True when cached live telemetry shows an active, running, or faulted asset."""
    if not isinstance(reported, dict):
        return False

    payload = (
        reported.get("payload") if isinstance(reported.get("payload"), dict) else {}
    )
    reported_state = (
        str(reported.get("reported_state") or payload.get("state") or "")
        .strip()
        .upper()
    )
    reported_output = str(reported.get("reported_output_state") or "").strip().upper()
    pump = str(reported.get("pump") or payload.get("pump") or "").strip().upper()
    motor = str(reported.get("motor") or payload.get("motor") or "").strip().upper()
    compressor = (
        str(reported.get("compressor") or payload.get("compressor") or "")
        .strip()
        .upper()
    )
    stepper = (
        str(
            reported.get("stepper")
            or payload.get("stepper")
            or reported.get("stepper_motor")
            or payload.get("stepper_motor")
            or ""
        )
        .strip()
        .upper()
    )
    valve = str(reported.get("valve") or payload.get("valve") or "").strip().upper()
    contactor = (
        str(reported.get("contactor") or payload.get("contactor") or "").strip().upper()
    )

    return (
        reported_output == "ON"
        or reported_state in {"ON", "STARTING", "RUNNING", "OPEN", "OPENING", "FAULT"}
        or pump == "ON"
        or motor == "ON"
        or compressor == "ON"
        or stepper == "ON"
        or valve in {"ON", "OPEN"}
        or contactor == "ON"
        or payload.get("fault_active") is True
        or payload.get("completion_pending") is True
        or payload.get("feedback_valid") is False
    )


def _fresh_off_telemetry_timestamp(controller_id, asset_id, max_age_seconds=15):
    """Return fresh server timestamp (float) if Redis confirms asset is OFF and fault-free."""
    from django.core.cache import cache

    now_ts = timezone.now().timestamp()
    controller_code = controller_id.casefold()
    asset_code = asset_id.casefold()

    reported = cache.get(f"mqtt_reported_state:{controller_code}:{asset_code}")
    reported_ts = (
        reported.get("received_timestamp") if isinstance(reported, dict) else None
    )
    if isinstance(reported, dict) and _telemetry_reports_active_or_fault(reported):
        return None

    if isinstance(reported, dict):
        reported_state = str(reported.get("reported_state") or "").strip().upper()
        payload = (
            reported.get("payload") if isinstance(reported.get("payload"), dict) else {}
        )
        if (
            type(reported_ts) in (int, float)
            and 0 <= now_ts - reported_ts <= max_age_seconds
            and reported.get("reported_output_state") == "OFF"
            and reported_state in {"OFF", "IDLE", "STOPPED"}
            and payload.get("fault_active") is not True
            and payload.get("completion_pending") is not True
            and payload.get("feedback_valid") is not False
        ):
            return reported_ts

    snapshot = cache.get(f"mqtt_state_timestamp:{controller_code}:{asset_code}")
    if (
        reported is None
        and isinstance(snapshot, dict)
        and snapshot.get("state") == "OFF"
    ):
        ts = snapshot.get("timestamp")
        if type(ts) in (int, float) and 0 <= now_ts - ts <= max_age_seconds:
            return ts

    return None


def _db_fresh_off_telemetry_timestamp(
    controller_id, asset_id, after_ts, max_age_seconds=60
):
    """Fallback to latest DB STATUS log when Redis cache has expired."""
    from treatment_process.models import StageBatchEventLog

    cutoff = timezone.now() - timedelta(seconds=max_age_seconds)
    latest_status = (
        StageBatchEventLog.objects.filter(
            controller_id__iexact=controller_id,
            device_id__iexact=asset_id,
            message_type="STATUS",
            received_at__gte=cutoff,
        )
        .order_by("-received_at", "-id")
        .first()
    )
    if not latest_status or not isinstance(latest_status.parsed_payload, dict):
        return None
    ts = latest_status.received_at.timestamp()
    if ts <= after_ts:
        return None
    payload = latest_status.parsed_payload
    state = str(payload.get("state") or "").strip().upper()
    output = (
        str(
            payload.get("pump")
            or payload.get("motor")
            or payload.get("compressor")
            or payload.get("stepper")
            or payload.get("stepper_motor")
            or payload.get("valve")
            or ""
        )
        .strip()
        .upper()
    )
    contactor = str(payload.get("contactor") or "").strip().upper()
    if (
        output in {"OFF", "CLOSED"}
        and (not contactor or contactor == "OFF")
        and state in {"OFF", "IDLE", "STOPPED", "CLOSED"}
        and payload.get("fault_active") is not True
        and payload.get("completion_pending") is not True
        and payload.get("feedback_valid") is not False
    ):
        return ts
    return None


def _compressor_command_conflict(stage, equipment, config, controller_id):
    """Block starts and enable changes while busy. OFF remains available."""
    from treatment_process.models import StageBatchEventLog

    report = _get_fresh_reported_state(controller_id, equipment.code, 15)
    if not report:
        latest = (
            StageBatchEventLog.objects.filter(
                stage=stage,
                controller_id__iexact=controller_id,
                device_id__iexact=equipment.code,
                message_type="STATUS",
                received_at__gte=timezone.now() - timedelta(seconds=15),
            )
            .order_by("-received_at", "-id")
            .values_list("parsed_payload", flat=True)
            .first()
        )
        report = {"payload": latest} if isinstance(latest, dict) else {}

    payload = report.get("payload") or {}
    fault = (
        payload.get("fault_active") is True
        or payload.get("feedback_valid") is False
        or report.get("feedback_valid") is False
        or str(report.get("reported_state") or payload.get("state")).upper() == "FAULT"
    )
    if (
        fault
        or config.current_state == "ON"
        or _telemetry_reports_active_or_fault(report)
        or EquipmentManualExecution.objects.filter(
            equipment=equipment, stage=stage, action="ON", ended_at__isnull=True
        ).exists()
    ):
        return Response(
            {
                "success": False,
                "detail": (
                    "Compressor feedback is invalid or reports a fault."
                    if fault
                    else "Compressor is busy. Confirm OFF before retrying."
                ),
                "data": {
                    "error_code": "COMPRESSOR_FAULT" if fault else "COMPRESSOR_BUSY",
                    "config_id": config.id,
                    "equipment_id": equipment.id,
                    "asset_id": equipment.code,
                    "current_state": config.current_state,
                    "reported_state": report.get("reported_state")
                    or payload.get("state"),
                    "command_sent": False,
                },
            },
            status=status.HTTP_409_CONFLICT,
        )
    return None


def _recent_compressor_conflict(stage, controller_id, asset_id):
    """Report conflicting compressor feedback within the fresh telemetry window."""
    from treatment_process.models import StageBatchEventLog

    samples = (
        StageBatchEventLog.objects.filter(
            stage=stage,
            controller_id__iexact=controller_id,
            device_id__iexact=asset_id,
            message_type="STATUS",
            received_at__gte=timezone.now() - timedelta(seconds=15),
        )
        .order_by("-received_at", "-id")
        .values_list("received_at", "parsed_payload")
    )
    for received_at, payload in samples:
        if not isinstance(payload, dict):
            continue
        if _telemetry_reports_active_or_fault({"payload": payload}):
            return {
                "received_at": received_at.isoformat(),
                "state": payload.get("state"),
                "reason": payload.get("reason"),
                "compressor": payload.get("compressor"),
                "contactor": payload.get("contactor"),
                "fault_active": payload.get("fault_active"),
            }
    return None


def _reconcile_from_fresh_off_telemetry(
    stage,
    equipment,
    config,
    controller_id,
    asset_id,
    pending_on_key,
    pending_off_key,
):
    """Use controller-specific evidence before clearing a command guard."""
    if controller_id.casefold() in DOSING_CONTROLLERS:
        from mqtt.reconciliation import reconcile_dosing

        return reconcile_dosing(config.pk)

    from django.core.cache import cache
    from mqtt.service import UNRESOLVED_EVENT_REASONS, auto_remove_unresolved_records
    from treatment_process.models import (
        StageBatch,
        StageBatchEquipmentExecution,
        StageBatchEventLog,
    )

    unresolved = StageBatchEventLog.objects.filter(
        stage=stage,
        equipment=equipment,
        reason__in=UNRESOLVED_EVENT_REASONS,
    )
    latest = unresolved.order_by("-received_at", "-id").first()
    if latest is None:
        return False

    if (
        not stage.is_active
        or config.current_state != "OFF"
        or cache.get(pending_on_key)
        or cache.get(pending_off_key)
        or EquipmentManualExecution.objects.filter(
            stage=stage, equipment=equipment, action="ON", ended_at__isnull=True
        ).exists()
        or StageBatch.objects.filter(
            stage=stage, status__in=["SENT", "PENDING", "RUNNING"]
        ).exists()
        or StageBatchEquipmentExecution.objects.filter(
            stage_batch__stage=stage, equipment=equipment, status="RUNNING"
        ).exists()
    ):
        return False

    off_ts = _fresh_off_telemetry_timestamp(controller_id, asset_id)
    if off_ts is None or off_ts <= latest.received_at.timestamp():
        off_ts = _db_fresh_off_telemetry_timestamp(
            controller_id, asset_id, latest.received_at.timestamp()
        )
    if off_ts is None:
        return False

    removed = auto_remove_unresolved_records(
        stage=stage,
        equipment=equipment,
        before_dt=timezone.now(),
    )
    if removed:
        logger.info(
            "AUTO REMOVED UNRESOLVED RECORDS | Asset: %s | Count: %s",
            asset_id,
            removed,
        )
    return bool(removed)


def _check_duplicate_off(
    config,
    stage,
    equipment,
    controller_id,
    asset_id,
    pending_on_key,
    pending_off_key,
    open_log,
    controller_status,
):
    """Called under the configuration row lock, before any command writes."""
    from django.core.cache import cache
    from treatment_process.models import StageBatch, StageBatchEquipmentExecution

    try:
        pending_on = cache.get(pending_on_key)
        pending_off = cache.get(pending_off_key)
        # Do not replace an in-flight OFF request or erase its ACK.
        if isinstance(pending_off, dict) and (
            pending_off.get("config_id") == config.id
            and pending_off.get("command") == "OFF"
            and pending_off.get("phase")
            in {"OFF_PENDING", "OFF_SENT", "OFF_ACKNOWLEDGED"}
        ):
            return Response(
                {
                    "success": False,
                    "detail": "An OFF command is already pending confirmation.",
                    "data": {
                        "request_id": pending_off.get("request_id"),
                        "config_id": config.id,
                        "command_status": "OFF_PENDING",
                        "off_command_sent": False,
                        "physical_state_confirmed": False,
                    },
                },
                status=status.HTTP_409_CONFLICT,
            )

        if (
            config.current_state != "OFF"
            or open_log is not None
            or EquipmentManualExecution.objects.filter(
                stage=stage,
                equipment=equipment,
                action="ON",
                ended_at__isnull=True,
            ).exists()
            or _telemetry_reports_active_or_fault(
                cache.get(
                    f"mqtt_reported_state:{controller_id.casefold()}:{asset_id.casefold()}"
                )
            )
            or pending_on is not None
            or pending_off is not None
            or controller_status != "ONLINE"
        ):
            return None
        _reconcile_from_fresh_off_telemetry(
            stage,
            equipment,
            config,
            controller_id,
            asset_id,
            pending_on_key,
            pending_off_key,
        )
        if _unresolved_asset_commands(stage, equipment).exists():
            return None
        if StageBatch.objects.filter(
            stage=stage, status__in=["SENT", "PENDING", "RUNNING"]
        ).exists():
            return None
        if StageBatchEquipmentExecution.objects.filter(
            stage_batch__stage=stage, equipment=equipment, status="RUNNING"
        ).exists():
            return None

        if _fresh_off_telemetry_timestamp(controller_id, asset_id) is None:
            return None

        logger.info(
            "DUPLICATE OFF SKIPPED | Asset: %s | Config: %s", asset_id, config.id
        )
        return Response(
            {
                "success": True,
                "detail": "Equipment is already OFF.",
                "data": {
                    "equipment_id": equipment.id,
                    "config_id": config.id,
                    "controller_id": controller_id,
                    "asset_id": asset_id,
                    "action": "OFF",
                    "current_state": "OFF",
                    "command_status": "ALREADY_OFF",
                    "command_sent": False,
                    "off_command_sent": False,
                    "pending_command_created": False,
                    "physical_state_confirmed": True,
                },
            },
            status=status.HTTP_200_OK,
        )
    except Exception:
        # A failed read is not evidence of OFF. Preserve the normal stop path.
        logger.exception("Duplicate OFF verification failed | Asset: %s", asset_id)
        return None


def _read_controller_heartbeat(controller_id):
    """Read raw heartbeat state ('ALIVE', 'FAULT', etc.) from Redis, or None if missing/error."""
    import redis
    from django.conf import settings

    heartbeat_key = (
        f"iocl:controller:heartbeat:{str(controller_id or '').strip().casefold()}"
    )
    with redis.Redis.from_url(
        settings.REDIS_URL,
        decode_responses=True,
        socket_connect_timeout=1,
        socket_timeout=1,
    ) as client:
        return client.get(heartbeat_key)


def _read_controller_availability(controller_id):
    """Read live controller availability from its Redis heartbeat key."""
    try:
        heartbeat = _read_controller_heartbeat(controller_id)
        if heartbeat is None:
            return "OFFLINE"
        heartbeat = str(heartbeat).strip().upper()
        if controller_is_online(controller_id, heartbeat):
            return "ONLINE"
        if heartbeat == "FAULT":
            return "OFFLINE"
        return "UNKNOWN"
    except Exception:
        logger.exception(
            "Controller heartbeat read failed | Controller: %s", controller_id
        )
        return "UNKNOWN"


def _reactivate_config_if_heartbeat_alive(stage, config, controller_id):
    """Reactivate INACTIVE config when stage/config are active and live heartbeat is ALIVE."""
    if not stage.is_active or not config.is_active or config.status != "INACTIVE":
        return False
    try:
        heartbeat = _read_controller_heartbeat(controller_id)
    except Exception:
        logger.exception("Live heartbeat check failed | Controller: %s", controller_id)
        return False

    if str(heartbeat or "").strip().upper() != "ALIVE":
        return False

    config.status = "ACTIVE"
    config.save(update_fields=["status", "updated_at"])
    if stage.controller_status != "ONLINE":
        TreatmentStage.objects.filter(pk=stage.pk).exclude(
            controller_status="ONLINE"
        ).update(controller_status="ONLINE")
    return True


def _archive_failed_asset_command(
    key, request_id, config_id, command, phase, topic, details=None
):
    from django.core.cache import cache
    from treatment_process.models import StageBatchEventLog

    result = {"cleared": False, "recorded": False, "reconciliation_required": True}
    try:
        with transaction.atomic():
            config = StageEquipmentConfig.objects.select_for_update().get(pk=config_id)
            record = cache.get(key)
            if not isinstance(record, dict) or (
                record.get("request_id") != request_id
                or record.get("config_id") != config_id
                or record.get("command") != command
            ):
                return result
            archived = dict(record)
            archived.update(details or {})
            archived.update(
                {"phase": phase, "physical_state_confirmed": False, "source": "BACKEND"}
            )
            known_rejection = _known_no_start_rejection(phase, archived)
            StageBatchEventLog.objects.create(
                stage_id=config.stage_id,
                equipment_id=config.equipment_id,
                controller_id=record["controller_id"],
                device_id=record["asset_id"],
                topic=topic,
                message_type="ACK",
                event=phase,
                reason=(
                    "COMMAND_REJECTED" if known_rejection else "RECONCILIATION_REQUIRED"
                ),
                raw_payload=json.dumps(archived, default=str),
                parsed_payload=archived,
            )

            def cleanup():
                result["recorded"] = True
                result["reconciliation_required"] = not known_rejection
                try:
                    with transaction.atomic():
                        StageEquipmentConfig.objects.select_for_update().get(
                            pk=config_id
                        )
                        current = cache.get(key)
                        if isinstance(current, dict) and (
                            current.get("request_id") == request_id
                            and current.get("config_id") == config_id
                            and current.get("command") == command
                        ):
                            result["cleared"] = bool(cache.delete(key))
                except Exception:
                    logger.exception(
                        "Failed to clear archived asset command %s", request_id
                    )

            transaction.on_commit(cleanup)
    except Exception:
        logger.exception("Failed to archive asset command %s", request_id)
    return result


def _clear_off_command_cache(
    pending_off_key,
    off_ack_key,
    pending_on_key,
    request_id,
    config_id,
):
    """Immediately clear OFF command Redis keys after receiving OFF ACK."""
    from django.core.cache import cache

    cleared = False
    try:
        with transaction.atomic():
            StageEquipmentConfig.objects.select_for_update().filter(
                pk=config_id
            ).first()
            pending_off = cache.get(pending_off_key)
            if (
                isinstance(pending_off, dict)
                and pending_off.get("request_id") == request_id
            ):
                cleared = bool(cache.delete(pending_off_key))
            cache.delete(off_ack_key)
            pending_on = cache.get(pending_on_key)
            if (
                isinstance(pending_on, dict)
                and pending_on.get("superseded_by_off") is True
                and pending_on.get("superseded_by_request_id") == request_id
            ):
                cache.delete(pending_on_key)
    except Exception:
        logger.exception(
            "Failed to clear OFF command cache | Request ID: %s", request_id
        )
    return cleared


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


def _record_ack_response_timing(
    config_id,
    controller_id,
    asset_id,
    command,
    ack,
    request_id,
    performed_by_id,
    command_sent_at,
):
    """Persist command timing separately from physical execution history."""
    from treatment_process.models import StageBatchEventLog

    received = datetime.fromisoformat(ack["received_at"])
    local_received = timezone.localtime(received)
    result = {
        "timing_source": "COMMAND_ACK",
        "duration_verified": False,
        "ack_tracking_updated": False,
        "ack_timing_log_id": None,
        "manual_execution_id": None,
        "manual_execution_saved": False,
    }
    if command == "ON":
        result.update(
            start_time=local_received.time().isoformat(),
            started_at=local_received.isoformat(),
        )
    else:
        result.update(
            start_time=None,
            started_at=None,
            end_time=local_received.time().isoformat(),
            ended_at=local_received.isoformat(),
            duration_seconds=None,
        )
    try:
        with transaction.atomic():
            config = StageEquipmentConfig.objects.select_for_update().get(pk=config_id)
            if (
                ack.get("accepted") is not True
                or ack.get("command") != command
                or ack.get("stage_id") != config.stage_id
                or str(ack.get("controller_id", "")).casefold()
                != controller_id.casefold()
                or str(ack.get("asset_id", "")).casefold() != asset_id.casefold()
                or not command_sent_at <= received
                or (received - command_sent_at).total_seconds() > 5
            ):
                return result
            # Link the accepted command even if timing history cannot be recorded.
            if controller_id == "Controller009" and command == "ON":
                from water_quality.models import WaterQualityCycle

                cycle = WaterQualityCycle.objects.filter(
                    stage_id=config.stage_id,
                    equipment_id=config.equipment_id,
                    started_at__lte=received,
                    status="RUNNING",
                ).first()
                if cycle:
                    cycle.request_id = request_id
                    cycle.save(update_fields=["request_id"])
                    result["cycle_id"] = cycle.pk
            history = StageBatchEventLog.objects.filter(
                stage_id=config.stage_id,
                equipment_id=config.equipment_id,
                controller_id__iexact=controller_id,
                device_id__iexact=asset_id,
                message_type="ACK",
                reason="COMMAND_ACK_TIMING",
                parsed_payload__config_id=config_id,
            )
            existing = history.filter(parsed_payload__request_id=request_id).first()
            if existing:
                result.update(existing.parsed_payload["timing"])
                result.update(ack_tracking_updated=True, ack_timing_log_id=existing.id)
                return result
            if history.filter(
                parsed_payload__ack_event_log_id=ack.get("event_log_id")
            ).exists():
                return result
            previous = history.order_by("-id").first()
            start = None
            if previous:
                prior = previous.parsed_payload
                prior_at = datetime.fromisoformat(prior["ack_received_at"])
                if received <= prior_at or command_sent_at < prior_at:
                    return result
                if command == "OFF" and prior["command"] == "ON":
                    start = prior_at
                elif command == "ON" and prior["command"] == "ON":
                    if config.current_state != "OFF":
                        # Do not silently overwrite an unclosed active command interval.
                        return result
                    orphaned_id = prior.get("manual_execution_id")
                    if orphaned_id:
                        EquipmentManualExecution.objects.filter(
                            pk=orphaned_id,
                            equipment_id=config.equipment_id,
                            stage_id=config.stage_id,
                            action="ON",
                            ended_at__isnull=True,
                        ).update(
                            ended_at=received,
                            duration_seconds=max(
                                0, int((received - prior_at).total_seconds())
                            ),
                        )
            if start is not None:
                local_start = timezone.localtime(start)
                result.update(
                    start_time=local_start.time().isoformat(),
                    started_at=local_start.isoformat(),
                    duration_seconds=int((received - start).total_seconds()),
                )
            # Explicitly enabled only for disconnected integration testing.
            from django.conf import settings

            if getattr(settings, "MQTT_ACK_MANUAL_HISTORY_TEST", False):
                if command == "ON":
                    execution = EquipmentManualExecution.objects.create(
                        equipment_id=config.equipment_id,
                        stage_id=config.stage_id,
                        action="ON",
                        started_at=received,
                        performed_by_id=performed_by_id,
                    )
                    result.update(
                        manual_execution_id=execution.pk, manual_execution_saved=True
                    )
                elif start is not None:
                    execution_id = previous.parsed_payload.get("manual_execution_id")
                    execution = (
                        EquipmentManualExecution.objects.select_for_update()
                        .filter(
                            pk=execution_id,
                            equipment_id=config.equipment_id,
                            stage_id=config.stage_id,
                            action="ON",
                            ended_at__isnull=True,
                            started_at=start,
                        )
                        .first()
                    )
                    if execution is not None:
                        execution.ended_at = received
                        execution.duration_seconds = int(
                            (received - start).total_seconds()
                        )
                        execution.save(update_fields=["ended_at", "duration_seconds"])
                        result.update(
                            manual_execution_id=execution.pk,
                            manual_execution_saved=True,
                        )
            payload = {
                "manual_execution_id": result["manual_execution_id"],
                "config_id": config_id,
                "request_id": request_id,
                "command": command,
                "performed_by_id": performed_by_id,
                "ack_event_log_id": ack.get("event_log_id"),
                "ack_received_at": received.isoformat(),
                "command_sent_at": command_sent_at.isoformat(),
                "on_timing_log_id": previous.id if start is not None else None,
                "timing": dict(result),
                "physical_state_confirmed": False,
            }
            row = StageBatchEventLog.objects.create(
                stage_id=config.stage_id,
                equipment_id=config.equipment_id,
                controller_id=controller_id,
                device_id=asset_id,
                topic=ack["topic"],
                message_type="ACK",
                event=f"BACKEND_COMMAND_TIMING_{command}",
                reason="COMMAND_ACK_TIMING",
                raw_payload=json.dumps(payload),
                parsed_payload=payload,
            )
            result.update(ack_tracking_updated=True, ack_timing_log_id=row.id)
    except Exception:
        logger.exception("ACK timing persistence failed | Request: %s", request_id)
    return result


class ValveOnView(APIView):

    permission_classes = [IsAuthenticated]

    def post(self, request, equipment_id):

        import uuid

        from django.core.cache import cache
        from treatment_process.models import StageBatch

        equipment = get_object_or_404(
            Equipment.objects.select_related("equipment_type"),
            id=equipment_id,
        )

        if not equipment.equipment_type:

            return Response(
                {
                    "success": False,
                    "detail": "Equipment type is not configured.",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        equipment_type = equipment.equipment_type.name.lower()

        if "valve" not in equipment_type:

            return Response(
                {
                    "success": False,
                    "detail": "This equipment is not a Valve.",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        serializer = EquipmentOnOffSerializer(data=request.data)

        serializer.is_valid(raise_exception=True)

        stage_id = serializer.validated_data.get("stage_id")

        if not stage_id:

            return Response(
                {
                    "success": False,
                    "detail": "stage_id is required.",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        stage = get_object_or_404(
            TreatmentStage,
            id=stage_id,
        )

        asset_id = str(equipment.code or "").strip()

        controller_id = str(stage.controller_id or "").strip()

        if not asset_id or not controller_id:

            return Response(
                {
                    "success": False,
                    "detail": ("Asset or controller ID is not configured."),
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        controller_code = controller_id.casefold()

        asset_code = asset_id.casefold()

        command_topic = f"aquapod/test/{controller_id}/asset/set"

        pending_key = f"mqtt_pending:" f"{controller_code}:{asset_code}"

        pending_off_key = f"mqtt_pending:" f"{controller_code}:{asset_code}:OFF"

        enable_ack_key = f"mqtt_ack:" f"{controller_code}:ENABLE:{asset_code}"

        on_ack_key = f"mqtt_ack:" f"{controller_code}:ON:{asset_code}"

        request_id = uuid.uuid4().hex

        with transaction.atomic():

            config = (
                StageEquipmentConfig.objects.select_for_update()
                .filter(
                    equipment=equipment,
                    stage=stage,
                )
                .first()
            )

            if not config:
                return _initialize_manual_configuration(stage, equipment)

            if not config.is_active:

                return Response(
                    {
                        "success": False,
                        "detail": ("Equipment configuration is inactive."),
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            if config.status != "ACTIVE":
                _reactivate_config_if_heartbeat_alive(stage, config, controller_id)

            if config.status != "ACTIVE":

                return Response(
                    {
                        "success": False,
                        "detail": (
                            f"Valve is unavailable due to " f"{config.status} status."
                        ),
                        "data": {
                            "config_id": config.id,
                            "status": config.status,
                        },
                    },
                    status=status.HTTP_409_CONFLICT,
                )

            existing_log = (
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

            if config.current_state == "ON":

                return Response(
                    {
                        "success": False,
                        "detail": "Valve is already ON.",
                        "data": {
                            "config_id": config.id,
                            "log_id": (existing_log.id if existing_log else None),
                            "current_state": config.current_state,
                        },
                    },
                    status=status.HTTP_409_CONFLICT,
                )

            if existing_log:

                return Response(
                    {
                        "success": False,
                        "detail": (
                            "An unfinished manual execution "
                            "record already exists for this valve."
                        ),
                        "data": {
                            "log_id": existing_log.id,
                            "started_at": existing_log.started_at,
                        },
                    },
                    status=status.HTTP_409_CONFLICT,
                )

            active_batch = StageBatch.objects.filter(
                stage=stage,
                status__in=[
                    "SENT",
                    "PENDING",
                    "RUNNING",
                ],
            ).exists()

            if active_batch:

                return Response(
                    {
                        "success": False,
                        "detail": (
                            "Manual valve operation is unavailable "
                            "while an automatic batch is active."
                        ),
                    },
                    status=status.HTTP_409_CONFLICT,
                )

            from treatment_process.models import StageBatchEventLog

            _reconcile_from_fresh_off_telemetry(
                stage,
                equipment,
                config,
                controller_id,
                asset_id,
                pending_key,
                pending_off_key,
            )

            if _unresolved_asset_commands(stage, equipment).exists():
                return Response(
                    {
                        "success": False,
                        "detail": "Previous asset command outcome is unresolved. Physical state reconciliation is required before ON.",
                        "data": {
                            "controller_id": controller_id,
                            "asset_id": asset_id,
                            "config_id": config.id,
                            "error_code": "PHYSICAL_RECONCILIATION_REQUIRED",
                            "reconciliation_required": True,
                            "physical_state_confirmed": False,
                            "on_command_sent": False,
                        },
                    },
                    status=status.HTTP_409_CONFLICT,
                )

            blocking_valve = _find_other_active_valve(stage, equipment, controller_id)
            if blocking_valve:
                other_eq, other_cfg = blocking_valve
                return Response(
                    {
                        "success": False,
                        "detail": (
                            f"Only one valve can run at a time. Disable or turn OFF "
                            f"{other_eq.name} ({other_eq.code}) first."
                        ),
                        "data": {
                            "error_code": "VALVE_MUTUAL_EXCLUSION",
                            "stage_id": stage.id,
                            "blocking_valve": {
                                "id": other_eq.id,
                                "name": other_eq.name,
                                "code": other_eq.code,
                                "current_state": (
                                    other_cfg.current_state if other_cfg else None
                                ),
                            },
                        },
                    },
                    status=status.HTTP_409_CONFLICT,
                )

            pending_data = {
                "request_id": request_id,
                "equipment_id": equipment.id,
                "stage_id": stage.id,
                "config_id": config.id,
                "performed_by_id": request.user.id,
                "controller_id": controller_id,
                "asset_id": asset_id,
                "command": "ON",
                "command_status": "PENDING",
                "phase": "ENABLE_PENDING",
                "requested_at": timezone.now().isoformat(),
                "enable_sent_at": None,
                "enable_ack_received_at": None,
                "on_sent_at": None,
                "superseded_by_off": False,
            }

            try:

                availability = self._get_controller_availability(controller_id)
                if availability != "ONLINE":
                    return Response(
                        {
                            "success": False,
                            "detail": "Equipment is unavailable. Check the power supply and network connection.",
                            "data": {
                                "controller_status": availability,
                                "error_code": "CONTROLLER_UNAVAILABLE",
                                "power_loss_confirmed": False,
                                "on_command_sent": False,
                            },
                        },
                        status=status.HTTP_503_SERVICE_UNAVAILABLE,
                    )

                pending_off = cache.get(pending_off_key)

                if (
                    isinstance(pending_off, dict)
                    and pending_off.get("phase") == "OFF_REJECTED"
                ):
                    _archive_failed_asset_command(
                        pending_off_key,
                        pending_off.get("request_id"),
                        config.id,
                        "OFF",
                        "OFF_REJECTED",
                        command_topic,
                    )
                    return Response(
                        {
                            "success": False,
                            "detail": "Rejected OFF requires physical state reconciliation before ON.",
                            "data": {
                                "reconciliation_required": True,
                                "physical_state_confirmed": False,
                            },
                        },
                        status=status.HTTP_409_CONFLICT,
                    )

                if pending_off:

                    pending_off_details = (
                        pending_off if isinstance(pending_off, dict) else {}
                    )

                    return Response(
                        {
                            "success": False,
                            "detail": "An OFF command is pending confirmation.",
                            "data": {
                                "request_id": pending_off_details.get("request_id"),
                                "command_status": pending_off_details.get(
                                    "command_status"
                                ),
                                "phase": pending_off_details.get("phase"),
                                "requested_at": pending_off_details.get("requested_at"),
                                "physical_state_confirmed": False,
                            },
                        },
                        status=status.HTTP_409_CONFLICT,
                    )

                registered = cache.add(
                    pending_key,
                    pending_data,
                    timeout=15,
                )

                if not registered:

                    existing_pending = cache.get(pending_key)

                    existing_pending = (
                        existing_pending if isinstance(existing_pending, dict) else {}
                    )

                    return Response(
                        {
                            "success": False,
                            "detail": (
                                "A valve command is already " "pending confirmation."
                            ),
                            "data": {
                                "request_id": existing_pending.get("request_id"),
                                "command_status": existing_pending.get(
                                    "command_status"
                                ),
                                "phase": existing_pending.get("phase"),
                                "requested_at": existing_pending.get("requested_at"),
                            },
                        },
                        status=status.HTTP_409_CONFLICT,
                    )

                cache.delete(enable_ack_key)

                cache.delete(on_ack_key)

            except Exception:

                logger.exception(
                    "Failed to prepare valve command | Asset: %s",
                    asset_id,
                )

                return Response(
                    {
                        "success": False,
                        "detail": ("Unable to prepare valve command."),
                    },
                    status=status.HTTP_503_SERVICE_UNAVAILABLE,
                )

        enable_payload = {
            "asset_id": asset_id,
            "command": "ENABLE",
        }

        try:

            with transaction.atomic():

                config = StageEquipmentConfig.objects.select_for_update().get(
                    id=config.id
                )

                current_pending = cache.get(pending_key)

                if (
                    not isinstance(current_pending, dict)
                    or current_pending.get("request_id") != request_id
                ):

                    return Response(
                        {
                            "success": False,
                            "detail": ("Pending ON command is no longer valid."),
                        },
                        status=status.HTTP_409_CONFLICT,
                    )

                if (
                    current_pending.get("superseded_by_off")
                    or cache.get(pending_off_key)
                    or _unresolved_asset_commands(stage, equipment).exists()
                    or not config.is_active
                    or config.status != "ACTIVE"
                    or config.current_state != "OFF"
                ):

                    self._release_pending(
                        pending_key,
                        request_id,
                        config.id,
                    )

                    return Response(
                        {
                            "success": False,
                            "detail": (
                                "Valve start request was cancelled " "before ENABLE."
                            ),
                        },
                        status=status.HTTP_409_CONFLICT,
                    )

                enable_sent_at = timezone.now()

                current_pending.update(
                    {
                        "phase": "ENABLE_SENT",
                        "enable_sent_at": (enable_sent_at.isoformat()),
                    }
                )

                cache.set(
                    pending_key,
                    current_pending,
                    timeout=15,
                )

                subscriber_count = publish_mqtt_command(
                    topic=command_topic,
                    payload=json.dumps(enable_payload),
                    qos=1,
                )

                if not subscriber_count:

                    self._release_pending(
                        pending_key,
                        request_id,
                        config.id,
                    )

                    return Response(
                        {
                            "success": False,
                            "detail": ("MQTT worker is not available."),
                        },
                        status=status.HTTP_503_SERVICE_UNAVAILABLE,
                    )

            logger.info(
                "VALVE ENABLE COMMAND QUEUED | " "Asset: %s | Request ID: %s",
                asset_id,
                request_id,
            )

        except Exception:

            logger.exception(
                "ENABLE publish failed | Asset: %s",
                asset_id,
            )

            return Response(
                {
                    "success": False,
                    "detail": ("ENABLE command delivery is uncertain."),
                    "data": {
                        "request_id": request_id,
                        "command_status": "UNKNOWN",
                    },
                },
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        enable_ack = self._wait_for_ack(
            cache_key=enable_ack_key,
            controller_id=controller_id,
            asset_id=asset_id,
            stage_id=stage.id,
            command="ENABLE",
            sent_at=enable_sent_at,
            timeout_seconds=5,
        )

        if not enable_ack:

            cleared = self._release_pending(
                pending_key,
                request_id,
                config.id,
                enable_only=True,
            )
            availability = self._get_controller_availability(controller_id)

            return Response(
                {
                    "success": False,
                    "detail": (
                        "Equipment is not responding. Please check the power "
                        "supply and network connection. ON command was not sent."
                    ),
                    "data": {
                        "request_id": request_id,
                        "config_id": config.id,
                        "equipment_id": equipment.id,
                        "equipment_code": asset_id,
                        "action": "ON",
                        "controller_status": (
                            "UNRESPONSIVE" if availability == "ONLINE" else availability
                        ),
                        "error_code": "ENABLE_ACK_TIMEOUT",
                        "command_status": "ENABLE_TIMEOUT",
                        "enable_acknowledged": False,
                        "on_command_sent": False,
                        "pending_command_cleared": cleared,
                        "power_loss_confirmed": False,
                        "physical_state_confirmed": False,
                    },
                },
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        if not enable_ack.get("accepted"):

            self._release_pending(
                pending_key,
                request_id,
                config.id,
            )

            return Response(
                {
                    "success": False,
                    "detail": ("Controller rejected ENABLE command."),
                    "data": enable_ack,
                },
                status=status.HTTP_409_CONFLICT,
            )

        logger.info(
            "ENABLE ACK ACCEPTED | " "Asset: %s | Request ID: %s",
            asset_id,
            request_id,
        )

        try:

            with transaction.atomic():

                config = StageEquipmentConfig.objects.select_for_update().get(
                    id=config.id
                )

                current_pending = cache.get(pending_key)

                if (
                    not isinstance(current_pending, dict)
                    or current_pending.get("request_id") != request_id
                ):

                    return Response(
                        {
                            "success": False,
                            "detail": ("Pending ON command is no longer valid."),
                        },
                        status=status.HTTP_409_CONFLICT,
                    )

                off_pending = cache.get(pending_off_key)

                active_batch = StageBatch.objects.filter(
                    stage=stage,
                    status__in=[
                        "SENT",
                        "PENDING",
                        "RUNNING",
                    ],
                ).exists()

                open_execution = (
                    _physical_manual_executions()
                    .filter(
                        equipment=equipment,
                        stage=stage,
                        action="ON",
                        ended_at__isnull=True,
                    )
                    .exists()
                )

                if (
                    not config.is_active
                    or config.status != "ACTIVE"
                    or config.current_state != "OFF"
                    or off_pending
                    or _unresolved_asset_commands(stage, equipment).exists()
                    or active_batch
                    or open_execution
                    or current_pending.get("superseded_by_off")
                ):

                    self._release_pending(
                        pending_key,
                        request_id,
                        config.id,
                    )

                    return Response(
                        {
                            "success": False,
                            "detail": (
                                "Equipment conditions changed "
                                "during ENABLE processing. "
                                "ON command was not sent."
                            ),
                        },
                        status=status.HTTP_409_CONFLICT,
                    )

                availability = self._get_controller_availability(controller_id)
                if availability != "ONLINE":
                    cleared = self._release_pending(
                        pending_key, request_id, config.id, enable_only=True
                    )
                    return Response(
                        {
                            "success": False,
                            "detail": "Controller unavailable. ON command was not sent.",
                            "data": {
                                "controller_status": availability,
                                "pending_command_cleared": cleared,
                                "on_command_sent": False,
                                "power_loss_confirmed": False,
                            },
                        },
                        status=status.HTTP_503_SERVICE_UNAVAILABLE,
                    )

                cache.delete(on_ack_key)

                on_sent_at = timezone.now()

                current_pending.update(
                    {
                        "phase": "ON_SENT",
                        "command_status": "PENDING",
                        "enable_ack_received_at": (enable_ack.get("received_at")),
                        "enable_ack_event_log_id": (enable_ack.get("event_log_id")),
                        "on_sent_at": (on_sent_at.isoformat()),
                    }
                )

                cache.set(
                    pending_key,
                    current_pending,
                    timeout=15,
                )

                on_payload = {
                    "asset_id": asset_id,
                    "command": "ON",
                }

                subscriber_count = publish_mqtt_command(
                    topic=command_topic,
                    payload=json.dumps(on_payload),
                    qos=1,
                )

                if not subscriber_count:

                    self._release_pending(
                        pending_key,
                        request_id,
                        config.id,
                    )

                    return Response(
                        {
                            "success": False,
                            "detail": ("MQTT worker unavailable for ON."),
                        },
                        status=status.HTTP_503_SERVICE_UNAVAILABLE,
                    )

            logger.info(
                "VALVE ON COMMAND QUEUED | " "Asset: %s | Request ID: %s",
                asset_id,
                request_id,
            )

        except Exception:

            logger.exception(
                "ON command processing failed | Asset: %s",
                asset_id,
            )

            return Response(
                {
                    "success": False,
                    "detail": ("ON command delivery is uncertain."),
                    "data": {
                        "request_id": request_id,
                        "command_status": "UNKNOWN",
                    },
                },
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        on_ack = self._wait_for_ack(
            cache_key=on_ack_key,
            controller_id=controller_id,
            asset_id=asset_id,
            stage_id=stage.id,
            command="ON",
            sent_at=on_sent_at,
            timeout_seconds=5,
        )

        if not on_ack:
            failure = _archive_failed_asset_command(
                pending_key,
                request_id,
                config.id,
                "ON",
                "ON_ACK_TIMEOUT",
                command_topic,
                {"command_status": "UNKNOWN"},
            )
            return Response(
                {
                    "success": False,
                    "detail": (
                        "ON command was sent, but controller "
                        "acknowledgement was not received."
                    ),
                    "data": {
                        "request_id": request_id,
                        "config_id": config.id,
                        "command_status": "UNKNOWN",
                        "on_command_acknowledged": False,
                        "redis_pending_cleared": failure["cleared"],
                        "reconciliation_required": failure["reconciliation_required"],
                        "physical_state_confirmed": False,
                    },
                },
                status=status.HTTP_504_GATEWAY_TIMEOUT,
            )

        if not on_ack.get("accepted"):
            failure = _archive_failed_asset_command(
                pending_key,
                request_id,
                config.id,
                "ON",
                "ON_REJECTED",
                command_topic,
                {"command_status": "REJECTED", "ack": on_ack},
            )

            return Response(
                {
                    "success": False,
                    "detail": ("Controller rejected ON command."),
                    "data": {
                        **on_ack,
                        "redis_pending_cleared": failure["cleared"],
                        "reconciliation_required": failure["reconciliation_required"],
                    },
                },
                status=status.HTTP_409_CONFLICT,
            )

        superseded = False

        try:

            with transaction.atomic():

                config = StageEquipmentConfig.objects.select_for_update().get(
                    id=config.id
                )

                current_pending = cache.get(pending_key)

                if (
                    isinstance(current_pending, dict)
                    and current_pending.get("request_id") == request_id
                ):

                    superseded = bool(
                        current_pending.get("superseded_by_off")
                        or cache.get(pending_off_key)
                    )

                    current_pending.update(
                        {
                            "phase": (
                                "ON_SUPERSEDED" if superseded else "ON_ACKNOWLEDGED"
                            ),
                            "command_status": (
                                "SUPERSEDED" if superseded else "ACKNOWLEDGED"
                            ),
                            "ack_status": on_ack.get("status"),
                            "ack_reason": on_ack.get("reason"),
                            "ack_timestamp": on_ack.get("received_timestamp"),
                            "ack_received_at": on_ack.get("received_at"),
                            "ack_received_timestamp": on_ack.get("received_timestamp"),
                            "ack_event_log_id": on_ack.get("event_log_id"),
                        }
                    )

                    cache.set(
                        pending_key,
                        current_pending,
                        timeout=15,
                    )

                elif cache.get(pending_off_key):

                    superseded = True

        except Exception:

            logger.exception(
                "Failed to record acknowledged ON | " "Asset: %s | Request ID: %s",
                asset_id,
                request_id,
            )

            return Response(
                {
                    "success": False,
                    "detail": (
                        "Controller acknowledged ON, but "
                        "backend tracking could not be updated."
                    ),
                    "data": {
                        "request_id": request_id,
                        "command_status": "ACKNOWLEDGED",
                        "on_command_acknowledged": True,
                        "physical_state_confirmed": False,
                    },
                },
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        config.refresh_from_db()

        logger.info(
            "VALVE ON ACK ACCEPTED | "
            "Config: %s | Asset: %s | "
            "User: %s | Request ID: %s",
            config.id,
            asset_id,
            request.user.id,
            request_id,
        )

        if superseded:

            return Response(
                {
                    "success": False,
                    "detail": (
                        "ON was acknowledged, but an OFF "
                        "request has superseded this command."
                    ),
                    "data": {
                        "request_id": request_id,
                        "config_id": config.id,
                        "command_status": "SUPERSEDED",
                        "current_state": config.current_state,
                        "on_command_acknowledged": True,
                        "physical_state_confirmed": False,
                    },
                },
                status=status.HTTP_409_CONFLICT,
            )

        ack_timing = _record_ack_response_timing(
            config.id,
            controller_id,
            asset_id,
            "ON",
            on_ack,
            request_id,
            request.user.id,
            on_sent_at,
        )

        execution, config = self._wait_for_physical_start(
            config=config,
            equipment_id=equipment.id,
            stage_id=stage.id,
            user_id=request.user.id,
            request_id=request_id,
            pending_key=pending_key,
            pending_off_key=pending_off_key,
            on_sent_at=on_sent_at,
            timeout_seconds=6,
        )

        physical_state_confirmed = execution is not None

        return Response(
            {
                "success": True,
                "message": ("Valve ON command acknowledged by the controller."),
                "data": {
                    "request_id": request_id,
                    "config_id": config.id,
                    "log_id": ack_timing.get("manual_execution_id")
                    or (execution.id if execution else None),
                    "equipment": {
                        "id": equipment.id,
                        "name": equipment.name,
                        "code": equipment.code,
                        "equipment_type": equipment.equipment_type.name,
                    },
                    "action": "ON",
                    "current_state": "ON",
                    "verified_state": config.current_state,
                    "state_source": "COMMAND_ACK",
                    "status": config.status,
                    **ack_timing,
                    "command_status": "ACKNOWLEDGED",
                    "enable_ack_status": enable_ack.get("status"),
                    "on_ack_status": on_ack.get("status"),
                    "on_command_acknowledged": True,
                    "physical_state_confirmed": physical_state_confirmed,
                    "stage": {
                        "id": stage.id,
                        "name": stage.name,
                    },
                    "performed_by": request.user.id,
                    "commands_sent": [
                        "ENABLE",
                        "ON",
                    ],
                    "controller_timestamp": on_ack.get(
                        "controller_timestamp"
                    ),  # diagnostic only
                    "timestamp_source": "DJANGO_SERVER",
                    "ack_received_at": timezone.localtime(
                        datetime.fromisoformat(on_ack["received_at"])
                    ).isoformat(),
                    "command_sent_at": timezone.localtime(on_sent_at).isoformat(),
                },
            },
            status=status.HTTP_202_ACCEPTED,
        )

    def _wait_for_physical_start(
        self,
        config,
        equipment_id,
        stage_id,
        user_id,
        request_id,
        pending_key,
        pending_off_key,
        on_sent_at,
        timeout_seconds=3,
    ):
        import time
        from django.core.cache import cache

        deadline = time.monotonic() + timeout_seconds

        while True:
            try:
                # Short transaction only; never hold a lock while sleeping.
                with transaction.atomic():
                    config = StageEquipmentConfig.objects.select_for_update().get(
                        id=config.id
                    )
                    pending = cache.get(pending_key)
                    if cache.get(pending_off_key) or (
                        pending is not None
                        and (
                            not isinstance(pending, dict)
                            or pending.get("request_id") != request_id
                            or pending.get("superseded_by_off")
                        )
                    ):
                        return None, config

                    if config.current_state == "ON" and config.start_time:
                        executions = list(
                            _physical_manual_executions()
                            .filter(
                                equipment_id=equipment_id,
                                stage_id=stage_id,
                                performed_by_id=user_id,
                                action="ON",
                                started_at__gte=on_sent_at,
                                ended_at__isnull=True,
                            )
                            .order_by("-started_at", "-id")[:2]
                        )
                        if len(executions) == 1:
                            return executions[0], config
            except Exception:
                logger.exception(
                    "Physical start confirmation failed | Request ID: %s",
                    request_id,
                )
                return None, config

            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return None, config
            time.sleep(min(0.05, remaining))

    def _wait_for_ack(
        self,
        cache_key,
        controller_id,
        asset_id,
        stage_id,
        command,
        sent_at,
        timeout_seconds=5,
    ):

        import time

        from django.core.cache import cache
        from django.utils.dateparse import parse_datetime

        deadline = time.monotonic() + timeout_seconds

        while time.monotonic() < deadline:

            try:

                ack_data = cache.get(cache_key)

            except Exception:

                logger.exception(
                    "ACK cache read failed | " "Controller: %s | Asset: %s",
                    controller_id,
                    asset_id,
                )

                return None

            if isinstance(ack_data, dict):

                ack_controller = (
                    str(ack_data.get("controller_id") or "").strip().casefold()
                )

                ack_asset = str(ack_data.get("asset_id") or "").strip().casefold()

                ack_command = str(ack_data.get("command") or "").strip().upper()

                ack_received_at = None

                try:

                    received_value = ack_data.get("received_at")

                    if received_value:

                        ack_received_at = parse_datetime(received_value)

                except (TypeError, ValueError):

                    ack_received_at = None

                if (
                    ack_data.get("topic") == f"aquapod/test/{controller_id}/ack"
                    and ack_controller == controller_id.casefold()
                    and ack_asset == asset_id.casefold()
                    and ack_data.get("stage_id") == stage_id
                    and ack_command == command.upper()
                    and ack_received_at is not None
                    and timezone.is_aware(ack_received_at)
                    and ack_received_at >= sent_at
                    and ack_received_at <= sent_at + timedelta(seconds=timeout_seconds)
                ):

                    logger.info(
                        "%s ACK RECEIVED | "
                        "Controller: %s | "
                        "Asset: %s | "
                        "Status: %s",
                        command,
                        controller_id,
                        asset_id,
                        ack_data.get("status"),
                    )

                    return ack_data

            time.sleep(0.05)

        logger.warning(
            "%s ACK TIMEOUT | Controller: %s | Asset: %s",
            command,
            controller_id,
            asset_id,
        )

        return None

    def _release_pending(
        self,
        pending_key,
        request_id,
        config_id,
        enable_only=False,
    ):

        from django.core.cache import cache

        try:

            with transaction.atomic():

                config = (
                    StageEquipmentConfig.objects.select_for_update()
                    .filter(id=config_id)
                    .first()
                )

                if not config:

                    return False

                pending = cache.get(pending_key)

                if (
                    isinstance(pending, dict)
                    and pending.get("request_id") == request_id
                ):

                    if enable_only and (
                        pending.get("phase") not in ("ENABLE_PENDING", "ENABLE_SENT")
                        or pending.get("on_sent_at") is not None
                        or pending.get("command") != "ON"
                        or pending.get("config_id") != config_id
                        or pending.get("superseded_by_off")
                    ):
                        return False

                    cache.delete(pending_key)

                    logger.info(
                        "PENDING COMMAND RELEASED | " "Request ID: %s",
                        request_id,
                    )

                    return True

        except Exception:

            logger.exception(
                "Failed to release pending command | " "Request ID: %s",
                request_id,
            )

        return False

    def _get_controller_availability(self, controller_id):
        return _read_controller_availability(controller_id)


# =================================================================
#                   VALVE OFF VIEW
# =================================================================


class ValveOffView(APIView):

    permission_classes = [IsAuthenticated]

    def post(self, request, equipment_id):

        import uuid
        from django.core.cache import cache

        equipment = get_object_or_404(
            Equipment.objects.select_related("equipment_type"),
            id=equipment_id,
        )

        if not equipment.equipment_type:

            return Response(
                {
                    "success": False,
                    "detail": "Equipment type is not configured.",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        equipment_type = equipment.equipment_type.name.lower()

        if "valve" not in equipment_type:

            return Response(
                {
                    "success": False,
                    "detail": "This equipment is not a Valve.",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        serializer = EquipmentOnOffSerializer(data=request.data)

        serializer.is_valid(raise_exception=True)

        stage_id = serializer.validated_data.get("stage_id")

        if not stage_id:

            return Response(
                {
                    "success": False,
                    "detail": "stage_id is required for Valve OFF.",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        stage = get_object_or_404(
            TreatmentStage,
            id=stage_id,
        )

        asset_id = str(equipment.code or "").strip()

        controller_id = str(stage.controller_id or "").strip()

        if not asset_id or not controller_id:

            return Response(
                {
                    "success": False,
                    "detail": ("Asset or controller ID is not configured."),
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        controller_code = controller_id.casefold()

        asset_code = asset_id.casefold()

        command_topic = f"aquapod/test/{controller_id}/asset/set"

        config = StageEquipmentConfig.objects.filter(
            equipment=equipment,
            stage=stage,
        ).first()

        if not config:
            return _initialize_manual_configuration(stage, equipment)

        pending_on_key = f"mqtt_pending:" f"{controller_code}:{asset_code}"

        pending_off_key = f"mqtt_pending:" f"{controller_code}:{asset_code}:OFF"

        off_ack_key = f"mqtt_ack:" f"{controller_code}:OFF:{asset_code}"

        request_id = uuid.uuid4().hex

        requested_at = timezone.now()

        open_log = None

        off_sent_at = None

        cache_available = True

        subscriber_count = None

        off_payload = {
            "asset_id": asset_id,
            "command": "OFF",
        }

        try:

            with transaction.atomic():

                config = StageEquipmentConfig.objects.select_for_update().get(
                    id=config.id
                )

                open_log = (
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

                controller_status = self._get_controller_availability(
                    controller_id=controller_id,
                )

                duplicate_response = _check_duplicate_off(
                    config,
                    stage,
                    equipment,
                    controller_id,
                    asset_id,
                    pending_on_key,
                    pending_off_key,
                    open_log,
                    controller_status,
                )
                if duplicate_response is not None:
                    return duplicate_response

                if not _find_other_active_valve(stage, equipment, controller_id):
                    running_comp = _has_running_compressor_on_stage(
                        stage, controller_id
                    )
                    if running_comp:
                        comp_eq, comp_cfg = running_comp
                        return Response(
                            {
                                "success": False,
                                "detail": (
                                    f"Cannot turn OFF valve while compressor {comp_eq.name} "
                                    f"({comp_eq.code}) is running. Turn OFF the compressor first."
                                ),
                                "data": {
                                    "error_code": "COMPRESSOR_ACTIVE",
                                    "stage_id": stage.id,
                                    "blocking_compressor": {
                                        "id": comp_eq.id,
                                        "name": comp_eq.name,
                                        "code": comp_eq.code,
                                        "current_state": (
                                            comp_cfg.current_state if comp_cfg else None
                                        ),
                                    },
                                },
                            },
                            status=status.HTTP_409_CONFLICT,
                        )

                if controller_status == "OFFLINE":
                    logger.warning(
                        "OFF NOT DISPATCHED | Controller offline | Asset: %s",
                        asset_id,
                    )
                    return Response(
                        {
                            "success": False,
                            "detail": (
                                "Equipment is unavailable. Please check the "
                                "power supply and network connection. "
                                "OFF was not sent. Verify the physical state "
                                "and use the local stop if required."
                            ),
                            "data": {
                                "request_id": request_id,
                                "config_id": config.id,
                                "log_id": open_log.id if open_log else None,
                                "equipment_id": equipment.id,
                                "equipment_code": asset_id,
                                "action": "OFF",
                                "controller_status": "OFFLINE",
                                "error_code": "CONTROLLER_UNAVAILABLE",
                                "command_status": "NOT_DISPATCHED",
                                "off_command_sent": False,
                                "pending_command_created": False,
                                "power_loss_confirmed": False,
                                "physical_state_confirmed": False,
                            },
                        },
                        status=status.HTTP_503_SERVICE_UNAVAILABLE,
                    )

                pending_data = {
                    "request_id": request_id,
                    "equipment_id": equipment.id,
                    "stage_id": stage.id,
                    "config_id": config.id,
                    "log_id": (open_log.id if open_log else None),
                    "performed_by_id": request.user.id,
                    "controller_id": controller_id,
                    "asset_id": asset_id,
                    "command": "OFF",
                    "command_status": "PENDING",
                    "phase": "OFF_PENDING",
                    "requested_at": (requested_at.isoformat()),
                    "off_sent_at": None,
                    "ack_received_at": None,
                }

                try:

                    cache.delete(off_ack_key)

                    cache.set(
                        pending_off_key,
                        pending_data,
                        timeout=15,
                    )

                    pending_on = cache.get(pending_on_key)

                    if isinstance(pending_on, dict):

                        pending_on.update(
                            {
                                "superseded_by_off": True,
                                "superseded_by_request_id": (request_id),
                                "superseded_at": (requested_at.isoformat()),
                            }
                        )

                        cache.set(
                            pending_on_key,
                            pending_on,
                            timeout=15,
                        )

                        logger.info(
                            "PENDING ON SUPERSEDED BY OFF | "
                            "Asset: %s | ON Request: %s | "
                            "OFF Request: %s",
                            asset_id,
                            pending_on.get("request_id"),
                            request_id,
                        )

                    off_sent_at = timezone.now()

                    pending_data.update(
                        {
                            "phase": "OFF_SENT",
                            "off_sent_at": (off_sent_at.isoformat()),
                        }
                    )

                    cache.set(
                        pending_off_key,
                        pending_data,
                        timeout=15,
                    )

                except Exception:

                    cache_available = False

                    logger.exception(
                        "Failed to prepare OFF tracking | "
                        "Asset: %s | Request ID: %s",
                        asset_id,
                        request_id,
                    )

                if off_sent_at is None:

                    off_sent_at = timezone.now()

                subscriber_count = publish_mqtt_command(
                    topic=command_topic,
                    payload=json.dumps(off_payload),
                    qos=1,
                )

        except Exception:

            logger.exception(
                "OFF command processing failed | " "Asset: %s | Request ID: %s",
                asset_id,
                request_id,
            )

            return Response(
                {
                    "success": False,
                    "detail": (
                        "OFF command delivery is uncertain. "
                        "Verify the physical equipment state."
                    ),
                    "data": {
                        "request_id": request_id,
                        "config_id": config.id,
                        "command_status": "UNKNOWN",
                        "physical_state_confirmed": False,
                    },
                },
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        if not subscriber_count:

            logger.error(
                "VALVE OFF FAILED | " "Asset: %s | MQTT worker unavailable",
                asset_id,
            )

            self._update_pending_off(
                pending_off_key=pending_off_key,
                request_id=request_id,
                config_id=config.id,
                updates={
                    "command_status": "NOT_DISPATCHED",
                    "phase": "OFF_NOT_DISPATCHED",
                },
            )

            return Response(
                {
                    "success": False,
                    "detail": (
                        "MQTT worker is not available " "to receive OFF command."
                    ),
                    "data": {
                        "request_id": request_id,
                        "config_id": config.id,
                        "command_status": "NOT_DISPATCHED",
                        "physical_state_confirmed": False,
                    },
                },
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        logger.info(
            "VALVE OFF COMMAND QUEUED | "
            "Equipment: %s | Asset: %s | "
            "Topic: %s | Request ID: %s",
            equipment.id,
            asset_id,
            command_topic,
            request_id,
        )

        off_ack = None

        if cache_available:

            off_ack = self._wait_for_off_ack(
                cache_key=off_ack_key,
                controller_id=controller_id,
                asset_id=asset_id,
                stage_id=stage.id,
                sent_at=off_sent_at,
                timeout_seconds=5,
            )

        if not off_ack:

            pending_cleared, reconciliation_recorded = self._record_off_timeout(
                pending_off_key=pending_off_key,
                request_id=request_id,
                config_id=config.id,
                pending_data=pending_data,
                off_sent_at=off_sent_at,
                topic=command_topic,
            )

            logger.warning(
                "OFF ACK NOT VERIFIED | "
                "Controller: %s | Asset: %s | "
                "Request ID: %s",
                controller_id,
                asset_id,
                request_id,
            )

            controller_status = self._get_controller_availability(
                controller_id=controller_id,
            )

            if controller_status == "OFFLINE":
                detail = (
                    "Equipment is currently unavailable due to a possible "
                    "power or network interruption."
                )
                error_code = "CONTROLLER_UNAVAILABLE"
                response_status = status.HTTP_503_SERVICE_UNAVAILABLE
            else:
                detail = (
                    "Equipment is not responding. Please check the power "
                    "supply and network connection. OFF delivery is uncertain; "
                    "verify the physical equipment state."
                )
                error_code = "OFF_ACK_TIMEOUT"
                response_status = status.HTTP_504_GATEWAY_TIMEOUT

            return Response(
                {
                    "success": False,
                    "detail": detail,
                    "data": {
                        "request_id": request_id,
                        "config_id": config.id,
                        "log_id": (open_log.id if open_log else None),
                        "equipment_id": equipment.id,
                        "equipment_code": asset_id,
                        "action": "OFF",
                        "controller_status": controller_status,
                        "error_code": error_code,
                        "power_loss_confirmed": False,
                        "command_status": "UNKNOWN",
                        "phase": "OFF_ACK_TIMEOUT",
                        "redis_pending_cleared": pending_cleared,
                        "reconciliation_required": True,
                        "reconciliation_recorded": reconciliation_recorded,
                        "off_command_acknowledged": False,
                        "physical_state_confirmed": False,
                    },
                },
                status=response_status,
            )

        if not off_ack.get("accepted"):
            failure = _archive_failed_asset_command(
                pending_off_key,
                request_id,
                config.id,
                "OFF",
                "OFF_REJECTED",
                command_topic,
                {"command_status": "REJECTED", "ack": off_ack},
            )
            _clear_off_command_cache(
                pending_off_key,
                off_ack_key,
                pending_on_key,
                request_id,
                config.id,
            )

            logger.warning(
                "VALVE OFF REJECTED | " "Controller: %s | Asset: %s | Reason: %s",
                controller_id,
                asset_id,
                off_ack.get("reason"),
            )

            return Response(
                {
                    "success": False,
                    "detail": "Controller rejected OFF command.",
                    "data": {
                        "request_id": request_id,
                        "config_id": config.id,
                        "equipment_id": equipment.id,
                        "equipment_code": asset_id,
                        "action": "OFF",
                        "command_status": "REJECTED",
                        "redis_pending_cleared": failure["cleared"],
                        "reconciliation_required": failure["reconciliation_required"],
                        "ack_status": off_ack.get("status"),
                        "reason": off_ack.get("reason"),
                        "off_command_acknowledged": True,
                        "physical_state_confirmed": False,
                    },
                },
                status=status.HTTP_409_CONFLICT,
            )

        ack_timing = _record_ack_response_timing(
            config.id,
            controller_id,
            asset_id,
            "OFF",
            off_ack,
            request_id,
            request.user.id,
            off_sent_at,
        )

        tracking_updated = _clear_off_command_cache(
            pending_off_key,
            off_ack_key,
            pending_on_key,
            request_id,
            config.id,
        )

        config, open_log, physical_state_confirmed = self._wait_for_physical_stop(
            config=config,
            open_log=open_log,
            off_sent_at=off_sent_at,
            timeout_seconds=6,
        )

        logger.info(
            "VALVE OFF ACK ACCEPTED | "
            "Config: %s | Asset: %s | "
            "Status: %s | Request ID: %s",
            config.id,
            asset_id,
            off_ack.get("status"),
            request_id,
        )

        return Response(
            {
                "success": True,
                "message": ("Valve OFF command acknowledged " "by the controller."),
                "data": {
                    "request_id": request_id,
                    "config_id": config.id,
                    "log_id": ack_timing.get("manual_execution_id")
                    or (open_log.id if open_log else None),
                    "equipment": {
                        "id": equipment.id,
                        "name": equipment.name,
                        "code": equipment.code,
                        "equipment_type": (equipment.equipment_type.name),
                    },
                    "action": "OFF",
                    "command_sent": "OFF",
                    "command_status": "ACKNOWLEDGED",
                    "off_command_acknowledged": True,
                    "physical_state_confirmed": physical_state_confirmed,
                    "tracking_updated": physical_state_confirmed,
                    "ack_tracking_updated": tracking_updated,
                    "off_ack_status": off_ack.get("status"),
                    "ack_reason": off_ack.get("reason"),
                    "controller_timestamp": off_ack.get(
                        "controller_timestamp"
                    ),  # diagnostic only
                    "timestamp_source": "DJANGO_SERVER",
                    "ack_received_at": timezone.localtime(
                        datetime.fromisoformat(off_ack["received_at"])
                    ).isoformat(),
                    "command_sent_at": timezone.localtime(off_sent_at).isoformat(),
                    "current_state": "OFF",
                    "verified_state": config.current_state,
                    "state_source": "COMMAND_ACK",
                    "status": config.status,
                    **ack_timing,
                    "stage": {
                        "id": stage.id,
                        "name": stage.name,
                    },
                    "performed_by": request.user.id,
                },
            },
            status=status.HTTP_202_ACCEPTED,
        )

    def _wait_for_physical_stop(
        self,
        config,
        open_log,
        off_sent_at,
        timeout_seconds=3,
    ):
        import time

        # Only inspect the execution captured before OFF dispatch.
        # Do not close records or modify Redis from this polling method.
        if open_log is None:
            config.refresh_from_db()
            return config, None, False

        deadline = time.monotonic() + timeout_seconds
        log_id = open_log.id
        while True:
            # A short transaction gives a consistent configuration/log snapshot.
            # Release the lock before sleeping so MQTT can update the records.
            with transaction.atomic():
                config = StageEquipmentConfig.objects.select_for_update().get(
                    id=config.id
                )
                open_log = (
                    _physical_manual_executions()
                    .filter(
                        id=log_id,
                        equipment_id=config.equipment_id,
                        stage_id=config.stage_id,
                        action="ON",
                    )
                    .first()
                )
                if open_log is None:
                    return config, None, False
                confirmed = (
                    config.current_state == "OFF"
                    and open_log.ended_at is not None
                    and open_log.ended_at >= off_sent_at
                    and open_log.ended_at >= open_log.started_at
                    and config.updated_at >= off_sent_at
                    and not _physical_manual_executions()
                    .filter(
                        equipment_id=config.equipment_id,
                        stage_id=config.stage_id,
                        action="ON",
                        started_at__gt=open_log.started_at,
                    )
                    .exists()
                )
                if confirmed:
                    return config, open_log, True
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return config, open_log, False
            time.sleep(min(0.05, remaining))

    def _wait_for_off_ack(
        self,
        cache_key,
        controller_id,
        asset_id,
        stage_id,
        sent_at,
        timeout_seconds=5,
    ):

        import time

        from django.core.cache import cache
        from django.utils.dateparse import parse_datetime

        deadline = time.monotonic() + timeout_seconds

        while time.monotonic() < deadline:

            try:

                ack_data = cache.get(cache_key)

            except Exception:

                logger.exception(
                    "OFF ACK cache read failed | " "Controller: %s | Asset: %s",
                    controller_id,
                    asset_id,
                )

                return None

            if isinstance(ack_data, dict):

                ack_controller = (
                    str(ack_data.get("controller_id") or "").strip().casefold()
                )

                ack_asset = str(ack_data.get("asset_id") or "").strip().casefold()

                ack_command = str(ack_data.get("command") or "").strip().upper()

                ack_received_at = None

                try:

                    received_value = ack_data.get("received_at")

                    if received_value:

                        ack_received_at = parse_datetime(received_value)

                except (TypeError, ValueError):

                    ack_received_at = None

                if (
                    ack_data.get("topic") == f"aquapod/test/{controller_id}/ack"
                    and ack_controller == controller_id.casefold()
                    and ack_asset == asset_id.casefold()
                    and ack_command == "OFF"
                    and ack_data.get("stage_id") == stage_id
                    and ack_received_at is not None
                    and timezone.is_aware(ack_received_at)
                    and ack_received_at >= sent_at
                    and ack_received_at <= sent_at + timedelta(seconds=timeout_seconds)
                ):

                    logger.info(
                        "OFF ACK RECEIVED | "
                        "Controller: %s | Asset: %s | "
                        "Status: %s | Received At: %s",
                        controller_id,
                        asset_id,
                        ack_data.get("status"),
                        ack_received_at,
                    )

                    return ack_data

            time.sleep(0.05)

        logger.warning(
            "OFF ACK TIMEOUT | " "Controller: %s | Asset: %s",
            controller_id,
            asset_id,
        )

        return None

    def _record_off_timeout(
        self, pending_off_key, request_id, config_id, pending_data, off_sent_at, topic
    ):
        result = _archive_failed_asset_command(
            pending_off_key,
            request_id,
            config_id,
            "OFF",
            "OFF_ACK_TIMEOUT",
            topic,
            {"command_status": "UNKNOWN", "off_sent_at": off_sent_at.isoformat()},
        )
        return result["cleared"], result["recorded"]

    def _update_pending_off(
        self,
        pending_off_key,
        request_id,
        config_id,
        updates,
    ):

        from django.core.cache import cache

        try:

            with transaction.atomic():

                config = (
                    StageEquipmentConfig.objects.select_for_update()
                    .filter(id=config_id)
                    .first()
                )

                if not config:

                    return False

                pending = cache.get(pending_off_key)

                if (
                    not isinstance(pending, dict)
                    or pending.get("request_id") != request_id
                ):

                    return False

                pending.update(updates)

                cache.set(
                    pending_off_key,
                    pending,
                    timeout=15,
                )

                return True

        except Exception:

            logger.exception(
                "Failed to update pending OFF command | " "Request ID: %s",
                request_id,
            )

        return False

    def _get_controller_availability(self, controller_id):
        return _read_controller_availability(controller_id)


# ==========================================================
#                   MOTOR ON VIEW
# ==========================================================


class _BasePumpStyleOnView(APIView):
    """Shared pump-style ENABLE -> ON MQTT workflow for motors/pumps, compressors, and steppers."""

    permission_classes = [IsAuthenticated]
    serializer_class = EquipmentOnOffSerializer
    skipped_enable_status = "ALREADY_ENABLED"
    allowed_type_keywords = ("motor", "pump")
    invalid_type_detail = "This equipment is not a Motor/Pump."
    asset_title = "Motor"
    asset_lower = "motor"
    asset_upper = "MOTOR"

    def _build_on_payload(self, asset_id, validated_data):
        return {
            "asset_id": asset_id,
            "command": "ON",
        }

    def _extra_on_response_data(self, validated_data):
        return {}

    def _validate_stage_interlocks(self, stage, equipment, controller_id):
        return None

    def _should_skip_enable(self, controller_id, asset_id):
        return False

    def _execute_enable_step(
        self,
        *,
        stage,
        equipment,
        config,
        controller_id,
        asset_id,
        pending_key,
        pending_off_key,
        enable_ack_key,
        command_topic,
        request_id,
    ):
        from django.core.cache import cache

        enable_payload = {
            "asset_id": asset_id,
            "command": "ENABLE",
        }

        try:

            with transaction.atomic():

                config = StageEquipmentConfig.objects.select_for_update().get(
                    id=config.id
                )

                current_pending = cache.get(pending_key)

                if (
                    not isinstance(current_pending, dict)
                    or current_pending.get("request_id") != request_id
                ):

                    return None, Response(
                        {
                            "success": False,
                            "detail": ("Pending ON command is no longer valid."),
                        },
                        status=status.HTTP_409_CONFLICT,
                    )

                if (
                    current_pending.get("superseded_by_off")
                    or cache.get(pending_off_key)
                    or _unresolved_asset_commands(stage, equipment).exists()
                    or not config.is_active
                    or config.status != "ACTIVE"
                    or config.current_state != "OFF"
                ):

                    self._release_pending(
                        pending_key,
                        request_id,
                        config.id,
                    )

                    return None, Response(
                        {
                            "success": False,
                            "detail": (
                                f"{self.asset_title} start request was cancelled "
                                "before ENABLE."
                            ),
                        },
                        status=status.HTTP_409_CONFLICT,
                    )

                enable_sent_at = timezone.now()

                current_pending.update(
                    {
                        "phase": "ENABLE_SENT",
                        "enable_sent_at": (enable_sent_at.isoformat()),
                    }
                )

                cache.set(
                    pending_key,
                    current_pending,
                    timeout=15,
                )

                subscriber_count = publish_mqtt_command(
                    topic=command_topic,
                    payload=json.dumps(enable_payload),
                    qos=1,
                )

                if not subscriber_count:

                    self._release_pending(
                        pending_key,
                        request_id,
                        config.id,
                    )

                    return None, Response(
                        {
                            "success": False,
                            "detail": ("MQTT worker is not available."),
                        },
                        status=status.HTTP_503_SERVICE_UNAVAILABLE,
                    )

            logger.info(
                "%s ENABLE COMMAND QUEUED | Asset: %s | Request ID: %s",
                self.asset_upper,
                asset_id,
                request_id,
            )

        except Exception:

            logger.exception(
                "ENABLE publish failed | Asset: %s",
                asset_id,
            )

            return None, Response(
                {
                    "success": False,
                    "detail": ("ENABLE command delivery is uncertain."),
                    "data": {
                        "request_id": request_id,
                        "command_status": "UNKNOWN",
                    },
                },
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        enable_ack = self._wait_for_ack(
            cache_key=enable_ack_key,
            controller_id=controller_id,
            asset_id=asset_id,
            stage_id=stage.id,
            command="ENABLE",
            sent_at=enable_sent_at,
            timeout_seconds=5,
        )

        if not enable_ack:

            cleared = self._release_pending(
                pending_key,
                request_id,
                config.id,
                enable_only=True,
            )
            availability = self._get_controller_availability(controller_id)

            return None, Response(
                {
                    "success": False,
                    "detail": (
                        "Equipment is not responding. Please check the power "
                        "supply and network connection. ON command was not sent."
                    ),
                    "data": {
                        "request_id": request_id,
                        "config_id": config.id,
                        "equipment_id": equipment.id,
                        "equipment_code": asset_id,
                        "action": "ON",
                        "controller_status": (
                            "UNRESPONSIVE" if availability == "ONLINE" else availability
                        ),
                        "error_code": "ENABLE_ACK_TIMEOUT",
                        "command_status": "ENABLE_TIMEOUT",
                        "enable_acknowledged": False,
                        "on_command_sent": False,
                        "pending_command_cleared": cleared,
                        "power_loss_confirmed": False,
                        "physical_state_confirmed": False,
                    },
                },
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        if not enable_ack.get("accepted"):

            self._release_pending(
                pending_key,
                request_id,
                config.id,
            )

            return None, Response(
                {
                    "success": False,
                    "detail": ("Controller rejected ENABLE command."),
                    "data": enable_ack,
                },
                status=status.HTTP_409_CONFLICT,
            )

        logger.info(
            "ENABLE ACK ACCEPTED | " "Asset: %s | Request ID: %s",
            asset_id,
            request_id,
        )
        return enable_ack, None

    def post(self, request, equipment_id, *, assigned_stage_id=None):

        import uuid

        from django.core.cache import cache
        from treatment_process.models import StageBatch

        equipment = get_object_or_404(
            Equipment.objects.select_related("equipment_type"),
            id=equipment_id,
        )

        if not equipment.equipment_type:

            return Response(
                {
                    "success": False,
                    "detail": "Equipment type is not configured.",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        equipment_type = equipment.equipment_type.name.lower()

        if not any(kw in equipment_type for kw in self.allowed_type_keywords):

            return Response(
                {
                    "success": False,
                    "detail": self.invalid_type_detail,
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        serializer = self.serializer_class(
            data=(
                request.data
                if assigned_stage_id is None
                else {"stage_id": assigned_stage_id}
            )
        )

        serializer.is_valid(raise_exception=True)

        stage_id = serializer.validated_data.get("stage_id")

        if not stage_id:

            return Response(
                {
                    "success": False,
                    "detail": "stage_id is required.",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        stage = get_object_or_404(
            TreatmentStage,
            id=stage_id,
        )

        asset_id = str(equipment.code or "").strip()

        controller_id = str(stage.controller_id or "").strip()

        if not asset_id or not controller_id:

            return Response(
                {
                    "success": False,
                    "detail": ("Asset or controller ID is not configured."),
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        controller_code = controller_id.casefold()

        asset_code = asset_id.casefold()

        command_topic = f"aquapod/test/{controller_id}/asset/set"

        pending_key = f"mqtt_pending:" f"{controller_code}:{asset_code}"

        pending_off_key = f"mqtt_pending:" f"{controller_code}:{asset_code}:OFF"

        enable_ack_key = f"mqtt_ack:" f"{controller_code}:ENABLE:{asset_code}"

        on_ack_key = f"mqtt_ack:" f"{controller_code}:ON:{asset_code}"

        request_id = uuid.uuid4().hex

        with transaction.atomic():

            config = (
                StageEquipmentConfig.objects.select_for_update()
                .filter(
                    equipment=equipment,
                    stage=stage,
                )
                .first()
            )

            if not config:
                return _initialize_manual_configuration(stage, equipment)

            if not config.is_active:

                return Response(
                    {
                        "success": False,
                        "detail": ("Equipment configuration is inactive."),
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            if config.status != "ACTIVE":
                _reactivate_config_if_heartbeat_alive(stage, config, controller_id)

            if config.status != "ACTIVE":

                return Response(
                    {
                        "success": False,
                        "detail": (
                            f"{self.asset_title} is unavailable due to "
                            f"{config.status} status."
                        ),
                        "data": {
                            "config_id": config.id,
                            "status": config.status,
                        },
                    },
                    status=status.HTTP_409_CONFLICT,
                )

            existing_log = (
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

            if config.current_state == "ON":

                return Response(
                    {
                        "success": False,
                        "detail": f"{self.asset_title} is already ON.",
                        "data": {
                            "config_id": config.id,
                            "log_id": (existing_log.id if existing_log else None),
                            "current_state": config.current_state,
                        },
                    },
                    status=status.HTTP_409_CONFLICT,
                )

            if existing_log:

                return Response(
                    {
                        "success": False,
                        "detail": (
                            "An unfinished manual execution "
                            f"record already exists for this {self.asset_lower}."
                        ),
                        "data": {
                            "log_id": existing_log.id,
                            "started_at": existing_log.started_at,
                        },
                    },
                    status=status.HTTP_409_CONFLICT,
                )

            active_batch = StageBatch.objects.filter(
                stage=stage,
                status__in=[
                    "SENT",
                    "PENDING",
                    "RUNNING",
                ],
            ).exists()

            if active_batch:

                return Response(
                    {
                        "success": False,
                        "detail": (
                            f"Manual {self.asset_lower} operation is unavailable "
                            "while an automatic batch is active."
                        ),
                    },
                    status=status.HTTP_409_CONFLICT,
                )

            from treatment_process.models import StageBatchEventLog

            conflict = None
            if (
                self.asset_lower == "compressor"
                and _unresolved_asset_commands(stage, equipment).exists()
            ):
                conflict = _recent_compressor_conflict(stage, controller_id, asset_id)
            if not conflict:
                _reconcile_from_fresh_off_telemetry(
                    stage,
                    equipment,
                    config,
                    controller_id,
                    asset_id,
                    pending_key,
                    pending_off_key,
                )

            unresolved = _unresolved_asset_commands(stage, equipment)
            if conflict or unresolved.exists():
                return _pump_reconciliation_error(
                    unresolved, controller_id, asset_id, config.id, conflict
                )

            if self.asset_lower == "compressor":
                busy = _compressor_command_conflict(
                    stage, equipment, config, controller_id
                )
                if busy is not None:
                    return busy

            interlock_error = self._validate_stage_interlocks(
                stage, equipment, controller_id
            )
            if interlock_error is not None:
                return interlock_error

            pending_data = {
                "request_id": request_id,
                "equipment_id": equipment.id,
                "stage_id": stage.id,
                "config_id": config.id,
                "performed_by_id": request.user.id,
                "controller_id": controller_id,
                "asset_id": asset_id,
                "command": "ON",
                "command_status": "PENDING",
                "phase": "ENABLE_PENDING",
                "requested_at": timezone.now().isoformat(),
                "enable_sent_at": None,
                "enable_ack_received_at": None,
                "on_sent_at": None,
                "superseded_by_off": False,
            }

            try:

                availability = self._get_controller_availability(controller_id)
                if availability != "ONLINE":
                    return Response(
                        {
                            "success": False,
                            "detail": "Equipment is unavailable. Check the power supply and network connection.",
                            "data": {
                                "controller_status": availability,
                                "error_code": "CONTROLLER_UNAVAILABLE",
                                "power_loss_confirmed": False,
                                "on_command_sent": False,
                            },
                        },
                        status=status.HTTP_503_SERVICE_UNAVAILABLE,
                    )

                pending_off = cache.get(pending_off_key)

                if (
                    isinstance(pending_off, dict)
                    and pending_off.get("phase") == "OFF_REJECTED"
                ):
                    _archive_failed_asset_command(
                        pending_off_key,
                        pending_off.get("request_id"),
                        config.id,
                        "OFF",
                        "OFF_REJECTED",
                        command_topic,
                    )
                    return Response(
                        {
                            "success": False,
                            "detail": "Rejected OFF requires physical state reconciliation before ON.",
                            "data": {
                                "reconciliation_required": True,
                                "physical_state_confirmed": False,
                            },
                        },
                        status=status.HTTP_409_CONFLICT,
                    )

                if pending_off:

                    pending_off_details = (
                        pending_off if isinstance(pending_off, dict) else {}
                    )

                    return Response(
                        {
                            "success": False,
                            "detail": "An OFF command is pending confirmation.",
                            "data": {
                                "request_id": pending_off_details.get("request_id"),
                                "command_status": pending_off_details.get(
                                    "command_status"
                                ),
                                "phase": pending_off_details.get("phase"),
                                "requested_at": pending_off_details.get("requested_at"),
                                "physical_state_confirmed": False,
                            },
                        },
                        status=status.HTTP_409_CONFLICT,
                    )

                registered = cache.add(
                    pending_key,
                    pending_data,
                    timeout=15,
                )

                if not registered:

                    existing_pending = cache.get(pending_key)

                    existing_pending = (
                        existing_pending if isinstance(existing_pending, dict) else {}
                    )

                    return Response(
                        {
                            "success": False,
                            "detail": (
                                f"A {self.asset_lower} command is already "
                                "pending confirmation."
                            ),
                            "data": {
                                "request_id": existing_pending.get("request_id"),
                                "command_status": existing_pending.get(
                                    "command_status"
                                ),
                                "phase": existing_pending.get("phase"),
                                "requested_at": existing_pending.get("requested_at"),
                            },
                        },
                        status=status.HTTP_409_CONFLICT,
                    )

                cache.delete(enable_ack_key)

                cache.delete(on_ack_key)

            except Exception:

                logger.exception(
                    "Failed to prepare %s command | Asset: %s",
                    self.asset_lower,
                    asset_id,
                )

                return Response(
                    {
                        "success": False,
                        "detail": (f"Unable to prepare {self.asset_lower} command."),
                    },
                    status=status.HTTP_503_SERVICE_UNAVAILABLE,
                )

        skip_enable = self._should_skip_enable(controller_id, asset_id)
        if skip_enable:
            enable_ack = {"status": self.skipped_enable_status, "accepted": True}
        else:
            enable_ack, enable_err = self._execute_enable_step(
                stage=stage,
                equipment=equipment,
                config=config,
                controller_id=controller_id,
                asset_id=asset_id,
                pending_key=pending_key,
                pending_off_key=pending_off_key,
                enable_ack_key=enable_ack_key,
                command_topic=command_topic,
                request_id=request_id,
            )
            if enable_err is not None:
                return enable_err

        try:

            with transaction.atomic():

                config = StageEquipmentConfig.objects.select_for_update().get(
                    id=config.id
                )

                current_pending = cache.get(pending_key)

                if (
                    not isinstance(current_pending, dict)
                    or current_pending.get("request_id") != request_id
                ):

                    return Response(
                        {
                            "success": False,
                            "detail": ("Pending ON command is no longer valid."),
                        },
                        status=status.HTTP_409_CONFLICT,
                    )

                off_pending = cache.get(pending_off_key)

                active_batch = StageBatch.objects.filter(
                    stage=stage,
                    status__in=[
                        "SENT",
                        "PENDING",
                        "RUNNING",
                    ],
                ).exists()

                open_execution = (
                    _physical_manual_executions()
                    .filter(
                        equipment=equipment,
                        stage=stage,
                        action="ON",
                        ended_at__isnull=True,
                    )
                    .exists()
                )

                if (
                    not config.is_active
                    or config.status != "ACTIVE"
                    or config.current_state != "OFF"
                    or off_pending
                    or _unresolved_asset_commands(stage, equipment).exists()
                    or active_batch
                    or open_execution
                    or current_pending.get("superseded_by_off")
                ):

                    self._release_pending(
                        pending_key,
                        request_id,
                        config.id,
                    )

                    return Response(
                        {
                            "success": False,
                            "detail": (
                                "Equipment conditions changed "
                                "during ENABLE processing. "
                                "ON command was not sent."
                            ),
                        },
                        status=status.HTTP_409_CONFLICT,
                    )

                availability = self._get_controller_availability(controller_id)
                if availability != "ONLINE":
                    cleared = self._release_pending(
                        pending_key, request_id, config.id, enable_only=True
                    )
                    return Response(
                        {
                            "success": False,
                            "detail": "Controller unavailable. ON command was not sent.",
                            "data": {
                                "controller_status": availability,
                                "pending_command_cleared": cleared,
                                "on_command_sent": False,
                                "power_loss_confirmed": False,
                            },
                        },
                        status=status.HTTP_503_SERVICE_UNAVAILABLE,
                    )

                cache.delete(on_ack_key)

                on_sent_at = timezone.now()

                current_pending.update(
                    {
                        "phase": "ON_SENT",
                        "command_status": "PENDING",
                        "enable_ack_received_at": (enable_ack.get("received_at")),
                        "enable_ack_event_log_id": (enable_ack.get("event_log_id")),
                        "on_sent_at": (on_sent_at.isoformat()),
                    }
                )

                cache.set(
                    pending_key,
                    current_pending,
                    timeout=15,
                )

                on_payload = self._build_on_payload(asset_id, serializer.validated_data)

                subscriber_count = publish_mqtt_command(
                    topic=command_topic,
                    payload=json.dumps(on_payload),
                    qos=1,
                )

                if not subscriber_count:

                    self._release_pending(
                        pending_key,
                        request_id,
                        config.id,
                    )

                    return Response(
                        {
                            "success": False,
                            "detail": ("MQTT worker unavailable for ON."),
                        },
                        status=status.HTTP_503_SERVICE_UNAVAILABLE,
                    )

            logger.info(
                "%s ON COMMAND QUEUED | Asset: %s | Request ID: %s",
                self.asset_upper,
                asset_id,
                request_id,
            )

        except Exception:

            logger.exception(
                "ON command processing failed | Asset: %s",
                asset_id,
            )

            return Response(
                {
                    "success": False,
                    "detail": ("ON command delivery is uncertain."),
                    "data": {
                        "request_id": request_id,
                        "command_status": "UNKNOWN",
                    },
                },
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        on_ack = self._wait_for_ack(
            cache_key=on_ack_key,
            controller_id=controller_id,
            asset_id=asset_id,
            stage_id=stage.id,
            command="ON",
            sent_at=on_sent_at,
            timeout_seconds=5,
        )

        if not on_ack:
            failure = _archive_failed_asset_command(
                pending_key,
                request_id,
                config.id,
                "ON",
                "ON_ACK_TIMEOUT",
                command_topic,
                {"command_status": "UNKNOWN"},
            )
            return Response(
                {
                    "success": False,
                    "detail": (
                        "ON command was sent, but controller "
                        "acknowledgement was not received."
                    ),
                    "data": {
                        "request_id": request_id,
                        "config_id": config.id,
                        "command_status": "UNKNOWN",
                        "on_command_acknowledged": False,
                        "redis_pending_cleared": failure["cleared"],
                        "reconciliation_required": failure["reconciliation_required"],
                        "physical_state_confirmed": False,
                    },
                },
                status=status.HTTP_504_GATEWAY_TIMEOUT,
            )

        if not on_ack.get("accepted"):
            failure = _archive_failed_asset_command(
                pending_key,
                request_id,
                config.id,
                "ON",
                "ON_REJECTED",
                command_topic,
                {"command_status": "REJECTED", "ack": on_ack},
            )

            return Response(
                {
                    "success": False,
                    "detail": ("Controller rejected ON command."),
                    "data": {
                        **on_ack,
                        "redis_pending_cleared": failure["cleared"],
                        "reconciliation_required": failure["reconciliation_required"],
                    },
                },
                status=status.HTTP_409_CONFLICT,
            )

        superseded = False

        try:

            with transaction.atomic():

                config = StageEquipmentConfig.objects.select_for_update().get(
                    id=config.id
                )

                current_pending = cache.get(pending_key)

                if (
                    isinstance(current_pending, dict)
                    and current_pending.get("request_id") == request_id
                ):

                    superseded = bool(
                        current_pending.get("superseded_by_off")
                        or cache.get(pending_off_key)
                    )

                    current_pending.update(
                        {
                            "phase": (
                                "ON_SUPERSEDED" if superseded else "ON_ACKNOWLEDGED"
                            ),
                            "command_status": (
                                "SUPERSEDED" if superseded else "ACKNOWLEDGED"
                            ),
                            "ack_status": on_ack.get("status"),
                            "ack_reason": on_ack.get("reason"),
                            "ack_timestamp": on_ack.get("received_timestamp"),
                            "ack_received_at": on_ack.get("received_at"),
                            "ack_received_timestamp": on_ack.get("received_timestamp"),
                            "ack_event_log_id": on_ack.get("event_log_id"),
                        }
                    )

                    cache.set(
                        pending_key,
                        current_pending,
                        timeout=15,
                    )

                elif cache.get(pending_off_key):

                    superseded = True

        except Exception:

            logger.exception(
                "Failed to record acknowledged ON | " "Asset: %s | Request ID: %s",
                asset_id,
                request_id,
            )

            return Response(
                {
                    "success": False,
                    "detail": (
                        "Controller acknowledged ON, but "
                        "backend tracking could not be updated."
                    ),
                    "data": {
                        "request_id": request_id,
                        "command_status": "ACKNOWLEDGED",
                        "on_command_acknowledged": True,
                        "physical_state_confirmed": False,
                    },
                },
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        config.refresh_from_db()

        logger.info(
            "%s ON ACK ACCEPTED | "
            "Config: %s | Asset: %s | "
            "User: %s | Request ID: %s",
            self.asset_upper,
            config.id,
            asset_id,
            request.user.id,
            request_id,
        )

        if superseded:

            return Response(
                {
                    "success": False,
                    "detail": (
                        "ON was acknowledged, but an OFF "
                        "request has superseded this command."
                    ),
                    "data": {
                        "request_id": request_id,
                        "config_id": config.id,
                        "command_status": "SUPERSEDED",
                        "current_state": config.current_state,
                        "on_command_acknowledged": True,
                        "physical_state_confirmed": False,
                    },
                },
                status=status.HTTP_409_CONFLICT,
            )

        ack_timing = _record_ack_response_timing(
            config.id,
            controller_id,
            asset_id,
            "ON",
            on_ack,
            request_id,
            request.user.id,
            on_sent_at,
        )

        execution, config = self._wait_for_physical_start(
            config=config,
            equipment_id=equipment.id,
            stage_id=stage.id,
            user_id=request.user.id,
            request_id=request_id,
            pending_key=pending_key,
            pending_off_key=pending_off_key,
            on_sent_at=on_sent_at,
            timeout_seconds=6,
        )

        physical_state_confirmed = execution is not None

        return Response(
            {
                "success": True,
                "message": (
                    f"{self.asset_title} ON command acknowledged by the controller."
                ),
                "data": {
                    "request_id": request_id,
                    "config_id": config.id,
                    "log_id": ack_timing.get("manual_execution_id")
                    or (execution.id if execution else None),
                    "equipment": {
                        "id": equipment.id,
                        "name": equipment.name,
                        "code": equipment.code,
                        "equipment_type": equipment.equipment_type.name,
                    },
                    "action": "ON",
                    "current_state": "ON",
                    "verified_state": config.current_state,
                    "state_source": "COMMAND_ACK",
                    "status": config.status,
                    **ack_timing,
                    "command_status": "ACKNOWLEDGED",
                    "enable_ack_status": enable_ack.get("status"),
                    "on_ack_status": on_ack.get("status"),
                    "on_command_acknowledged": True,
                    "physical_state_confirmed": physical_state_confirmed,
                    "stage": {
                        "id": stage.id,
                        "name": stage.name,
                    },
                    "performed_by": request.user.id,
                    "commands_sent": ["ON"] if skip_enable else ["ENABLE", "ON"],
                    **self._extra_on_response_data(serializer.validated_data),
                    "controller_timestamp": on_ack.get(
                        "controller_timestamp"
                    ),  # diagnostic only
                    "timestamp_source": "DJANGO_SERVER",
                    "ack_received_at": timezone.localtime(
                        datetime.fromisoformat(on_ack["received_at"])
                    ).isoformat(),
                    "command_sent_at": timezone.localtime(on_sent_at).isoformat(),
                },
            },
            status=status.HTTP_202_ACCEPTED,
        )

    def _wait_for_physical_start(
        self,
        config,
        equipment_id,
        stage_id,
        user_id,
        request_id,
        pending_key,
        pending_off_key,
        on_sent_at,
        timeout_seconds=3,
    ):
        import time
        from django.core.cache import cache

        deadline = time.monotonic() + timeout_seconds

        while True:
            try:
                # Short transaction only; never hold a lock while sleeping.
                with transaction.atomic():
                    config = StageEquipmentConfig.objects.select_for_update().get(
                        id=config.id
                    )
                    pending = cache.get(pending_key)
                    if cache.get(pending_off_key) or (
                        pending is not None
                        and (
                            not isinstance(pending, dict)
                            or pending.get("request_id") != request_id
                            or pending.get("superseded_by_off")
                        )
                    ):
                        return None, config

                    if config.current_state == "ON" and config.start_time:
                        executions = list(
                            _physical_manual_executions()
                            .filter(
                                equipment_id=equipment_id,
                                stage_id=stage_id,
                                performed_by_id=user_id,
                                action="ON",
                                started_at__gte=on_sent_at,
                                ended_at__isnull=True,
                            )
                            .order_by("-started_at", "-id")[:2]
                        )
                        if len(executions) == 1:
                            return executions[0], config
            except Exception:
                logger.exception(
                    "Physical start confirmation failed | Request ID: %s",
                    request_id,
                )
                return None, config

            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return None, config
            time.sleep(min(0.05, remaining))

    def _wait_for_ack(
        self,
        cache_key,
        controller_id,
        asset_id,
        stage_id,
        command,
        sent_at,
        timeout_seconds=5,
    ):

        import time

        from django.core.cache import cache
        from django.utils.dateparse import parse_datetime

        deadline = time.monotonic() + timeout_seconds

        while time.monotonic() < deadline:

            try:

                ack_data = cache.get(cache_key)

            except Exception:

                logger.exception(
                    "ACK cache read failed | " "Controller: %s | Asset: %s",
                    controller_id,
                    asset_id,
                )

                return None

            if isinstance(ack_data, dict):

                ack_controller = (
                    str(ack_data.get("controller_id") or "").strip().casefold()
                )

                ack_asset = str(ack_data.get("asset_id") or "").strip().casefold()

                ack_command = str(ack_data.get("command") or "").strip().upper()

                ack_received_at = None

                try:

                    received_value = ack_data.get("received_at")

                    if received_value:

                        ack_received_at = parse_datetime(received_value)

                except (TypeError, ValueError):

                    ack_received_at = None

                if (
                    ack_data.get("topic") == f"aquapod/test/{controller_id}/ack"
                    and ack_controller == controller_id.casefold()
                    and ack_asset == asset_id.casefold()
                    and ack_data.get("stage_id") == stage_id
                    and ack_command == command.upper()
                    and ack_received_at is not None
                    and timezone.is_aware(ack_received_at)
                    and ack_received_at >= sent_at
                    and ack_received_at <= sent_at + timedelta(seconds=timeout_seconds)
                ):

                    logger.info(
                        "%s ACK RECEIVED | "
                        "Controller: %s | "
                        "Asset: %s | "
                        "Status: %s",
                        command,
                        controller_id,
                        asset_id,
                        ack_data.get("status"),
                    )

                    return ack_data

            time.sleep(0.05)

        logger.warning(
            "%s ACK TIMEOUT | Controller: %s | Asset: %s",
            command,
            controller_id,
            asset_id,
        )

        return None

    def _release_pending(
        self,
        pending_key,
        request_id,
        config_id,
        enable_only=False,
    ):

        from django.core.cache import cache

        try:

            with transaction.atomic():

                config = (
                    StageEquipmentConfig.objects.select_for_update()
                    .filter(id=config_id)
                    .first()
                )

                if not config:

                    return False

                pending = cache.get(pending_key)

                if (
                    isinstance(pending, dict)
                    and pending.get("request_id") == request_id
                ):

                    if enable_only and (
                        pending.get("phase") not in ("ENABLE_PENDING", "ENABLE_SENT")
                        or pending.get("on_sent_at") is not None
                        or pending.get("command") != "ON"
                        or pending.get("config_id") != config_id
                        or pending.get("superseded_by_off")
                    ):
                        return False

                    cache.delete(pending_key)

                    logger.info(
                        "PENDING COMMAND RELEASED | " "Request ID: %s",
                        request_id,
                    )

                    return True

        except Exception:

            logger.exception(
                "Failed to release pending command | " "Request ID: %s",
                request_id,
            )

        return False

    def _get_controller_availability(self, controller_id):
        return _read_controller_availability(controller_id)


class MotorOnView(_BasePumpStyleOnView):
    """Turn ON a Motor/Pump via ENABLE -> ON MQTT sequence."""


class CompressorOnView(_BasePumpStyleOnView):
    """Turn ON a Compressor via ENABLE -> ON MQTT sequence."""

    allowed_type_keywords = ("compressor",)
    invalid_type_detail = "This equipment is not a Compressor."
    asset_title = "Compressor"
    asset_lower = "compressor"
    asset_upper = "COMPRESSOR"

    def _validate_stage_interlocks(self, stage, equipment, controller_id):
        return _ensure_compressor_valve_interlock(stage, controller_id)

    def _should_skip_enable(self, controller_id, asset_id):
        from django.core.cache import cache

        if cache.get(_asset_enabled_cache_key(controller_id, asset_id)) is not True:
            return False
        reported = _get_fresh_reported_state(controller_id, asset_id)
        if reported and reported.get("enabled") is False:
            return False
        return True


class StepperMotorOnView(_BasePumpStyleOnView):
    """Turn ON a Stepper Motor via ENABLE -> ON MQTT sequence with delay_us."""

    serializer_class = StepperMotorOnSerializer
    allowed_type_keywords = ("stepper", "motor")
    invalid_type_detail = "This equipment is not a Stepper Motor."
    asset_title = "Stepper Motor"
    asset_lower = "stepper motor"
    asset_upper = "STEPPER_MOTOR"

    def _build_on_payload(self, asset_id, validated_data):
        return {
            "asset_id": asset_id,
            "command": "ON",
            "delay_us": validated_data["delay_us"],
        }

    def _extra_on_response_data(self, validated_data):
        return {"delay_us": validated_data["delay_us"]}


class _BasePumpStyleOffView(APIView):
    """Shared pump-style OFF MQTT workflow for motors/pumps and compressors."""

    permission_classes = [IsAuthenticated]
    allowed_type_keywords = ("motor", "pump")
    invalid_type_detail = "This equipment is not a Motor/Pump."
    asset_title = "Motor"
    asset_lower = "motor"
    asset_upper = "MOTOR"
    telemetry_output_label = "pump"

    def post(self, request, equipment_id):

        import uuid
        from django.core.cache import cache

        equipment = get_object_or_404(
            Equipment.objects.select_related("equipment_type"),
            id=equipment_id,
        )

        if not equipment.equipment_type:

            return Response(
                {
                    "success": False,
                    "detail": "Equipment type is not configured.",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        equipment_type = equipment.equipment_type.name.lower()

        if not any(kw in equipment_type for kw in self.allowed_type_keywords):

            return Response(
                {
                    "success": False,
                    "detail": self.invalid_type_detail,
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        serializer = EquipmentOnOffSerializer(data=request.data)

        serializer.is_valid(raise_exception=True)

        stage_id = serializer.validated_data.get("stage_id")

        if not stage_id:

            return Response(
                {
                    "success": False,
                    "detail": f"stage_id is required for {self.asset_title} OFF.",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        stage = get_object_or_404(
            TreatmentStage,
            id=stage_id,
        )

        if (stage.controller_id or "").casefold() == "controller009":
            return Response(
                {"detail": "OFF is unavailable for Controller009."}, status=404
            )

        asset_id = str(equipment.code or "").strip()

        controller_id = str(stage.controller_id or "").strip()

        if not asset_id or not controller_id:

            return Response(
                {
                    "success": False,
                    "detail": ("Asset or controller ID is not configured."),
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        controller_code = controller_id.casefold()

        asset_code = asset_id.casefold()

        command_topic = f"aquapod/test/{controller_id}/asset/set"

        config = StageEquipmentConfig.objects.filter(
            equipment=equipment,
            stage=stage,
        ).first()

        if not config:
            return _initialize_manual_configuration(stage, equipment)

        pending_on_key = f"mqtt_pending:" f"{controller_code}:{asset_code}"

        pending_off_key = f"mqtt_pending:" f"{controller_code}:{asset_code}:OFF"

        off_ack_key = f"mqtt_ack:" f"{controller_code}:OFF:{asset_code}"

        request_id = uuid.uuid4().hex

        requested_at = timezone.now()

        open_log = None

        off_sent_at = None

        cache_available = True

        subscriber_count = None

        off_payload = {
            "asset_id": asset_id,
            "command": "OFF",
        }

        try:

            with transaction.atomic():

                config = StageEquipmentConfig.objects.select_for_update().get(
                    id=config.id
                )

                open_log = (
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

                controller_status = self._get_controller_availability(
                    controller_id=controller_id,
                )

                duplicate_response = _check_duplicate_off(
                    config,
                    stage,
                    equipment,
                    controller_id,
                    asset_id,
                    pending_on_key,
                    pending_off_key,
                    open_log,
                    controller_status,
                )
                if duplicate_response is not None:
                    return duplicate_response

                if controller_status == "OFFLINE":
                    logger.warning(
                        "OFF NOT DISPATCHED | Controller offline | Asset: %s",
                        asset_id,
                    )
                    return Response(
                        {
                            "success": False,
                            "detail": (
                                "Equipment is unavailable. Please check the "
                                "power supply and network connection. "
                                "OFF was not sent. Verify the physical state "
                                "and use the local stop if required."
                            ),
                            "data": {
                                "request_id": request_id,
                                "config_id": config.id,
                                "log_id": open_log.id if open_log else None,
                                "equipment_id": equipment.id,
                                "equipment_code": asset_id,
                                "action": "OFF",
                                "controller_status": "OFFLINE",
                                "error_code": "CONTROLLER_UNAVAILABLE",
                                "command_status": "NOT_DISPATCHED",
                                "off_command_sent": False,
                                "pending_command_created": False,
                                "power_loss_confirmed": False,
                                "physical_state_confirmed": False,
                            },
                        },
                        status=status.HTTP_503_SERVICE_UNAVAILABLE,
                    )

                pending_data = {
                    "request_id": request_id,
                    "equipment_id": equipment.id,
                    "stage_id": stage.id,
                    "config_id": config.id,
                    "log_id": (open_log.id if open_log else None),
                    "performed_by_id": request.user.id,
                    "controller_id": controller_id,
                    "asset_id": asset_id,
                    "command": "OFF",
                    "command_status": "PENDING",
                    "phase": "OFF_PENDING",
                    "requested_at": (requested_at.isoformat()),
                    "off_sent_at": None,
                    "ack_received_at": None,
                }

                try:

                    cache.delete(off_ack_key)

                    cache.set(
                        pending_off_key,
                        pending_data,
                        timeout=15,
                    )

                    pending_on = cache.get(pending_on_key)

                    if isinstance(pending_on, dict):

                        pending_on.update(
                            {
                                "superseded_by_off": True,
                                "superseded_by_request_id": (request_id),
                                "superseded_at": (requested_at.isoformat()),
                            }
                        )

                        cache.set(
                            pending_on_key,
                            pending_on,
                            timeout=15,
                        )

                        logger.info(
                            "PENDING ON SUPERSEDED BY OFF | "
                            "Asset: %s | ON Request: %s | "
                            "OFF Request: %s",
                            asset_id,
                            pending_on.get("request_id"),
                            request_id,
                        )

                    off_sent_at = timezone.now()

                    pending_data.update(
                        {
                            "phase": "OFF_SENT",
                            "off_sent_at": (off_sent_at.isoformat()),
                        }
                    )

                    cache.set(
                        pending_off_key,
                        pending_data,
                        timeout=15,
                    )

                except Exception:

                    cache_available = False

                    logger.exception(
                        "Failed to prepare OFF tracking | "
                        "Asset: %s | Request ID: %s",
                        asset_id,
                        request_id,
                    )

                if off_sent_at is None:

                    off_sent_at = timezone.now()

                subscriber_count = publish_mqtt_command(
                    topic=command_topic,
                    payload=json.dumps(off_payload),
                    qos=1,
                )

        except Exception:

            logger.exception(
                "OFF command processing failed | " "Asset: %s | Request ID: %s",
                asset_id,
                request_id,
            )

            return Response(
                {
                    "success": False,
                    "detail": (
                        "OFF command delivery is uncertain. "
                        "Verify the physical equipment state."
                    ),
                    "data": {
                        "request_id": request_id,
                        "config_id": config.id,
                        "command_status": "UNKNOWN",
                        "physical_state_confirmed": False,
                    },
                },
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        if not subscriber_count:

            logger.error(
                "%s OFF FAILED | Asset: %s | MQTT worker unavailable",
                self.asset_upper,
                asset_id,
            )

            self._update_pending_off(
                pending_off_key=pending_off_key,
                request_id=request_id,
                config_id=config.id,
                updates={
                    "command_status": "NOT_DISPATCHED",
                    "phase": "OFF_NOT_DISPATCHED",
                },
            )

            return Response(
                {
                    "success": False,
                    "detail": (
                        "MQTT worker is not available " "to receive OFF command."
                    ),
                    "data": {
                        "request_id": request_id,
                        "config_id": config.id,
                        "command_status": "NOT_DISPATCHED",
                        "physical_state_confirmed": False,
                    },
                },
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        logger.info(
            "%s OFF COMMAND QUEUED | "
            "Equipment: %s | Asset: %s | "
            "Topic: %s | Request ID: %s",
            self.asset_upper,
            equipment.id,
            asset_id,
            command_topic,
            request_id,
        )

        off_ack = None

        if cache_available:

            off_ack = self._wait_for_off_ack(
                cache_key=off_ack_key,
                controller_id=controller_id,
                asset_id=asset_id,
                stage_id=stage.id,
                sent_at=off_sent_at,
                timeout_seconds=5,
            )

        if not off_ack:

            pending_cleared, reconciliation_recorded = self._record_off_timeout(
                pending_off_key=pending_off_key,
                request_id=request_id,
                config_id=config.id,
                pending_data=pending_data,
                off_sent_at=off_sent_at,
                topic=command_topic,
            )

            logger.warning(
                "OFF ACK NOT VERIFIED | "
                "Controller: %s | Asset: %s | "
                "Request ID: %s",
                controller_id,
                asset_id,
                request_id,
            )

            controller_status = self._get_controller_availability(
                controller_id=controller_id,
            )

            if controller_status == "OFFLINE":
                detail = (
                    "Equipment is currently unavailable due to a possible "
                    "power or network interruption."
                )
                error_code = "CONTROLLER_UNAVAILABLE"
                response_status = status.HTTP_503_SERVICE_UNAVAILABLE
            else:
                detail = (
                    "Equipment is not responding. Please check the power "
                    "supply and network connection. OFF delivery is uncertain; "
                    "verify the physical equipment state."
                )
                error_code = "OFF_ACK_TIMEOUT"
                response_status = status.HTTP_504_GATEWAY_TIMEOUT

            return Response(
                {
                    "success": False,
                    "detail": detail,
                    "data": {
                        "request_id": request_id,
                        "config_id": config.id,
                        "log_id": (open_log.id if open_log else None),
                        "equipment_id": equipment.id,
                        "equipment_code": asset_id,
                        "action": "OFF",
                        "controller_status": controller_status,
                        "error_code": error_code,
                        "power_loss_confirmed": False,
                        "command_status": "UNKNOWN",
                        "phase": "OFF_ACK_TIMEOUT",
                        "redis_pending_cleared": pending_cleared,
                        "reconciliation_required": True,
                        "reconciliation_recorded": reconciliation_recorded,
                        "off_command_acknowledged": False,
                        "physical_state_confirmed": False,
                    },
                },
                status=response_status,
            )

        if not off_ack.get("accepted"):
            failure = _archive_failed_asset_command(
                pending_off_key,
                request_id,
                config.id,
                "OFF",
                "OFF_REJECTED",
                command_topic,
                {"command_status": "REJECTED", "ack": off_ack},
            )
            _clear_off_command_cache(
                pending_off_key,
                off_ack_key,
                pending_on_key,
                request_id,
                config.id,
            )

            # Controller003 reports an idempotent OFF rejection. This is
            # diagnostic only: it does not establish physical OFF or release
            # the reconciliation interlock.
            if (
                controller_id.casefold() == "controller003"
                and asset_id.casefold() == "controller003_pump2"
                and off_ack.get("accepted") is False
                and off_ack.get("command") == "OFF"
                and off_ack.get("reason") == "PUMP_ALREADY_OFF"
            ):
                return Response(
                    {
                        "success": False,
                        "detail": "Controller reports pump already OFF. Physical verification is required.",
                        "data": {
                            "request_id": request_id,
                            "config_id": config.id,
                            "equipment_id": equipment.id,
                            "equipment_code": asset_id,
                            "action": "OFF",
                            "command_status": "REPORTED_ALREADY_OFF",
                            "reported_state": "OFF",
                            "state_source": "COMMAND_ACK",
                            "redis_pending_cleared": failure["cleared"],
                            "reconciliation_required": True,
                            "reconciliation_recorded": failure["recorded"],
                            "ack_status": off_ack.get("status"),
                            "reason": off_ack.get("reason"),
                            "off_command_acknowledged": True,
                            "physical_state_confirmed": False,
                            "timestamp_source": "DJANGO_SERVER",
                            "ack_received_at": off_ack.get("received_at"),
                        },
                    },
                    status=status.HTTP_409_CONFLICT,
                )

            logger.warning(
                "%s OFF REJECTED | Controller: %s | Asset: %s | Reason: %s",
                self.asset_upper,
                controller_id,
                asset_id,
                off_ack.get("reason"),
            )

            reported = cache.get(f"mqtt_reported_state:{controller_code}:{asset_code}")
            reported_payload = (
                reported.get("payload")
                if isinstance(reported, dict)
                and isinstance(reported.get("payload"), dict)
                else {}
            )
            reported_pump = (
                str(
                    reported_payload.get(self.telemetry_output_label)
                    or reported_payload.get("pump")
                    or ""
                )
                .strip()
                .upper()
                or None
            )
            reported_contactor = (
                str(reported_payload.get("contactor") or "").strip().upper() or None
            )
            detail = "Controller rejected OFF command."
            if off_ack.get("reason"):
                detail = f"Controller rejected OFF command ({off_ack.get('reason')})."
            if reported_pump == "OFF" and reported_contactor == "OFF":
                detail += (
                    f" Live telemetry reports {self.telemetry_output_label} "
                    "and contactor are already OFF."
                )

            return Response(
                {
                    "success": False,
                    "detail": detail,
                    "data": {
                        "request_id": request_id,
                        "config_id": config.id,
                        "equipment_id": equipment.id,
                        "equipment_code": asset_id,
                        "action": "OFF",
                        "command_status": "REJECTED",
                        "redis_pending_cleared": failure["cleared"],
                        "reconciliation_required": failure["reconciliation_required"],
                        "ack_status": off_ack.get("status"),
                        "reason": off_ack.get("reason"),
                        "reported_pump_state": reported_pump,
                        "reported_contactor_state": reported_contactor,
                        "off_command_acknowledged": True,
                        "physical_state_confirmed": False,
                    },
                },
                status=status.HTTP_409_CONFLICT,
            )

        ack_timing = _record_ack_response_timing(
            config.id,
            controller_id,
            asset_id,
            "OFF",
            off_ack,
            request_id,
            request.user.id,
            off_sent_at,
        )

        tracking_updated = _clear_off_command_cache(
            pending_off_key,
            off_ack_key,
            pending_on_key,
            request_id,
            config.id,
        )

        config, open_log, physical_state_confirmed = self._wait_for_physical_stop(
            config=config,
            open_log=open_log,
            off_sent_at=off_sent_at,
            timeout_seconds=6,
        )

        logger.info(
            "%s OFF ACK ACCEPTED | "
            "Config: %s | Asset: %s | "
            "Status: %s | Request ID: %s",
            self.asset_upper,
            config.id,
            asset_id,
            off_ack.get("status"),
            request_id,
        )

        return Response(
            {
                "success": True,
                "message": (
                    f"{self.asset_title} OFF command acknowledged " "by the controller."
                ),
                "data": {
                    "request_id": request_id,
                    "config_id": config.id,
                    "log_id": ack_timing.get("manual_execution_id")
                    or (open_log.id if open_log else None),
                    "equipment": {
                        "id": equipment.id,
                        "name": equipment.name,
                        "code": equipment.code,
                        "equipment_type": (equipment.equipment_type.name),
                    },
                    "action": "OFF",
                    "command_sent": "OFF",
                    "command_status": "ACKNOWLEDGED",
                    "off_command_acknowledged": True,
                    "physical_state_confirmed": physical_state_confirmed,
                    "tracking_updated": physical_state_confirmed,
                    "ack_tracking_updated": tracking_updated,
                    "off_ack_status": off_ack.get("status"),
                    "ack_reason": off_ack.get("reason"),
                    "controller_timestamp": off_ack.get(
                        "controller_timestamp"
                    ),  # diagnostic only
                    "timestamp_source": "DJANGO_SERVER",
                    "ack_received_at": timezone.localtime(
                        datetime.fromisoformat(off_ack["received_at"])
                    ).isoformat(),
                    "command_sent_at": timezone.localtime(off_sent_at).isoformat(),
                    "current_state": "OFF",
                    "verified_state": config.current_state,
                    "state_source": "COMMAND_ACK",
                    "status": config.status,
                    **ack_timing,
                    "stage": {
                        "id": stage.id,
                        "name": stage.name,
                    },
                    "performed_by": request.user.id,
                },
            },
            status=status.HTTP_202_ACCEPTED,
        )

    def _wait_for_physical_stop(
        self,
        config,
        open_log,
        off_sent_at,
        timeout_seconds=3,
    ):
        import time

        # Only inspect the execution captured before OFF dispatch.
        # Do not close records or modify Redis from this polling method.
        if open_log is None:
            config.refresh_from_db()
            return config, None, False

        deadline = time.monotonic() + timeout_seconds
        log_id = open_log.id
        while True:
            # A short transaction gives a consistent configuration/log snapshot.
            # Release the lock before sleeping so MQTT can update the records.
            with transaction.atomic():
                config = StageEquipmentConfig.objects.select_for_update().get(
                    id=config.id
                )
                open_log = (
                    _physical_manual_executions()
                    .filter(
                        id=log_id,
                        equipment_id=config.equipment_id,
                        stage_id=config.stage_id,
                        action="ON",
                    )
                    .first()
                )
                if open_log is None:
                    return config, None, False
                confirmed = (
                    config.current_state == "OFF"
                    and open_log.ended_at is not None
                    and open_log.ended_at >= off_sent_at
                    and open_log.ended_at >= open_log.started_at
                    and config.updated_at >= off_sent_at
                    and not _physical_manual_executions()
                    .filter(
                        equipment_id=config.equipment_id,
                        stage_id=config.stage_id,
                        action="ON",
                        started_at__gt=open_log.started_at,
                    )
                    .exists()
                )
                if confirmed:
                    return config, open_log, True
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return config, open_log, False
            time.sleep(min(0.05, remaining))

    def _wait_for_off_ack(
        self,
        cache_key,
        controller_id,
        asset_id,
        stage_id,
        sent_at,
        timeout_seconds=5,
    ):

        import time

        from django.core.cache import cache
        from django.utils.dateparse import parse_datetime

        deadline = time.monotonic() + timeout_seconds

        while time.monotonic() < deadline:

            try:

                ack_data = cache.get(cache_key)

            except Exception:

                logger.exception(
                    "OFF ACK cache read failed | " "Controller: %s | Asset: %s",
                    controller_id,
                    asset_id,
                )

                return None

            if isinstance(ack_data, dict):

                ack_controller = (
                    str(ack_data.get("controller_id") or "").strip().casefold()
                )

                ack_asset = str(ack_data.get("asset_id") or "").strip().casefold()

                ack_command = str(ack_data.get("command") or "").strip().upper()

                ack_received_at = None

                try:

                    received_value = ack_data.get("received_at")

                    if received_value:

                        ack_received_at = parse_datetime(received_value)

                except (TypeError, ValueError):

                    ack_received_at = None

                if (
                    ack_data.get("topic") == f"aquapod/test/{controller_id}/ack"
                    and ack_controller == controller_id.casefold()
                    and ack_asset == asset_id.casefold()
                    and ack_command == "OFF"
                    and ack_data.get("stage_id") == stage_id
                    and ack_received_at is not None
                    and timezone.is_aware(ack_received_at)
                    and ack_received_at >= sent_at
                    and ack_received_at <= sent_at + timedelta(seconds=timeout_seconds)
                ):

                    logger.info(
                        "OFF ACK RECEIVED | "
                        "Controller: %s | Asset: %s | "
                        "Status: %s | Received At: %s",
                        controller_id,
                        asset_id,
                        ack_data.get("status"),
                        ack_received_at,
                    )

                    return ack_data

            time.sleep(0.05)

        logger.warning(
            "OFF ACK TIMEOUT | " "Controller: %s | Asset: %s",
            controller_id,
            asset_id,
        )

        return None

    def _record_off_timeout(
        self, pending_off_key, request_id, config_id, pending_data, off_sent_at, topic
    ):
        result = _archive_failed_asset_command(
            pending_off_key,
            request_id,
            config_id,
            "OFF",
            "OFF_ACK_TIMEOUT",
            topic,
            {"command_status": "UNKNOWN", "off_sent_at": off_sent_at.isoformat()},
        )
        return result["cleared"], result["recorded"]

    def _update_pending_off(
        self,
        pending_off_key,
        request_id,
        config_id,
        updates,
    ):

        from django.core.cache import cache

        try:

            with transaction.atomic():

                config = (
                    StageEquipmentConfig.objects.select_for_update()
                    .filter(id=config_id)
                    .first()
                )

                if not config:

                    return False

                pending = cache.get(pending_off_key)

                if (
                    not isinstance(pending, dict)
                    or pending.get("request_id") != request_id
                ):

                    return False

                pending.update(updates)

                cache.set(
                    pending_off_key,
                    pending,
                    timeout=15,
                )

                return True

        except Exception:

            logger.exception(
                "Failed to update pending OFF command | " "Request ID: %s",
                request_id,
            )

        return False

    def _get_controller_availability(self, controller_id):
        return _read_controller_availability(controller_id)


class MotorOffView(_BasePumpStyleOffView):
    """Turn OFF a Motor/Pump via OFF MQTT command and wait for physical confirmation."""


class CompressorOffView(_BasePumpStyleOffView):
    """Turn OFF a Compressor via OFF MQTT command and wait for physical confirmation."""

    allowed_type_keywords = ("compressor",)
    invalid_type_detail = "This equipment is not a Compressor."
    asset_title = "Compressor"
    asset_lower = "compressor"
    asset_upper = "COMPRESSOR"
    telemetry_output_label = "compressor"


class StepperMotorOffView(_BasePumpStyleOffView):
    """Turn OFF a Stepper Motor via OFF MQTT command and wait for physical confirmation."""

    allowed_type_keywords = ("stepper", "motor")
    invalid_type_detail = "This equipment is not a Stepper Motor."
    asset_title = "Stepper Motor"
    asset_lower = "stepper motor"
    asset_upper = "STEPPER_MOTOR"
    telemetry_output_label = "stepper"


# ==========================================================
#                 FLOW SENSOR ON VIEW
# ==========================================================


class FlowSensorOnView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, equipment_id):

        equipment = get_object_or_404(
            Equipment.objects.select_related("equipment_type"),
            id=equipment_id,
        )

        if not equipment.equipment_type:
            return Response(
                {"detail": "Equipment type is not configured."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if "flow sensor" not in equipment.equipment_type.name.lower():
            return Response(
                {"detail": "Selected equipment is not a Flow Sensor."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        serializer = EquipmentOnOffSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        stage_id = serializer.validated_data.get("stage_id")

        if not stage_id:
            return Response(
                {"detail": "stage_id is required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        stage = get_object_or_404(TreatmentStage, id=stage_id)

        with transaction.atomic():

            config, created = StageEquipmentConfig.objects.get_or_create(
                equipment=equipment,
                stage=stage,
                defaults={
                    "current_state": "OFF",
                    "status": "ACTIVE",
                    "is_active": True,
                },
            )

            config = StageEquipmentConfig.objects.select_for_update().get(id=config.id)

            if not config.is_active:
                return Response(
                    {"success": False, "detail": "Flow Sensor is inactive."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            if config.current_state == "ON":
                return Response(
                    {"success": False, "detail": "Flow Sensor is already ON."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            open_log = (
                _physical_manual_executions()
                .filter(
                    equipment=equipment,
                    stage=stage,
                    action="ON",
                    ended_at__isnull=True,
                )
                .first()
            )

            if open_log:
                return Response(
                    {
                        "success": False,
                        "detail": "An unfinished Flow Sensor execution already exists.",
                        "log_id": open_log.id,
                    },
                    status=status.HTTP_409_CONFLICT,
                )

            try:
                subscriber_count = publish_mqtt_command(
                    topic=topics.MQTT_FLOW_SENSOR_SET_TOPIC,
                    payload="ON",
                    qos=1,
                )

                if subscriber_count == 0:
                    return Response(
                        {"success": False, "detail": "MQTT worker is unavailable."},
                        status=status.HTTP_503_SERVICE_UNAVAILABLE,
                    )

            except Exception:
                logger.exception("Flow Sensor ON command failed.")

                return Response(
                    {
                        "success": False,
                        "detail": "Unable to send Flow Sensor ON command.",
                    },
                    status=status.HTTP_503_SERVICE_UNAVAILABLE,
                )

            now = timezone.now()

            log = EquipmentManualExecution.objects.create(
                equipment=equipment,
                stage=stage,
                action="ON",
                started_at=now,
                performed_by=request.user,
            )

            config.current_state = "ON"
            config.save(update_fields=["current_state", "updated_at"])

        return Response(
            {
                "success": True,
                "message": "Flow Sensor ON command sent successfully.",
                "data": {
                    "config_id": config.id,
                    "log_id": log.id,
                    "equipment_id": equipment.id,
                    "equipment_name": equipment.name,
                    "equipment_code": equipment.code,
                    "action": "ON",
                    "current_state": config.current_state,
                    "started_at": log.started_at,
                    "ended_at": log.ended_at,
                    "duration_seconds": log.duration_seconds,
                    "stage": {
                        "id": stage.id,
                        "name": stage.name,
                    },
                    "performed_by": request.user.id,
                },
            },
            status=status.HTTP_201_CREATED,
        )


# ==========================================================
#                 FLOW SENSOR OFF VIEW
# ==========================================================


class FlowSensorOffView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, equipment_id):

        equipment = get_object_or_404(
            Equipment.objects.select_related("equipment_type"),
            id=equipment_id,
        )

        if not equipment.equipment_type:
            return Response(
                {"detail": "Equipment type is not configured."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if "flow sensor" not in equipment.equipment_type.name.lower():
            return Response(
                {"detail": "Selected equipment is not a Flow Sensor."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        stage_id = request.data.get("stage_id")

        if not stage_id:
            return Response(
                {"detail": "stage_id is required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        stage = get_object_or_404(TreatmentStage, id=stage_id)

        with transaction.atomic():

            config = (
                StageEquipmentConfig.objects.select_for_update()
                .filter(
                    equipment=equipment,
                    stage=stage,
                    is_active=True,
                )
                .first()
            )

            if not config:
                return Response(
                    {
                        "success": False,
                        "detail": "Flow Sensor configuration not found.",
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            if config.current_state == "OFF":
                return Response(
                    {"success": False, "detail": "Flow Sensor is already OFF."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            log = (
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

            if not log:
                return Response(
                    {
                        "success": False,
                        "detail": "No active Flow Sensor execution found.",
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            try:
                subscriber_count = publish_mqtt_command(
                    topic=topics.MQTT_FLOW_SENSOR_SET_TOPIC,
                    payload="OFF",
                    qos=1,
                )

                if subscriber_count == 0:
                    return Response(
                        {"success": False, "detail": "MQTT worker is unavailable."},
                        status=status.HTTP_503_SERVICE_UNAVAILABLE,
                    )

            except Exception:
                logger.exception("Flow Sensor OFF command failed.")

                return Response(
                    {
                        "success": False,
                        "detail": "Unable to send Flow Sensor OFF command.",
                    },
                    status=status.HTTP_503_SERVICE_UNAVAILABLE,
                )

            now = timezone.now()

            log.ended_at = now
            log.duration_seconds = max(
                0,
                int((now - log.started_at).total_seconds()),
            )

            log.save(update_fields=["ended_at", "duration_seconds"])

            config.current_state = "OFF"
            config.save(update_fields=["current_state", "updated_at"])

        return Response(
            {
                "success": True,
                "message": "Flow Sensor OFF command sent successfully. Existing execution updated.",
                "data": {
                    "config_id": config.id,
                    "log_id": log.id,
                    "equipment_id": equipment.id,
                    "equipment_name": equipment.name,
                    "equipment_code": equipment.code,
                    "action": "OFF",
                    "current_state": config.current_state,
                    "started_at": log.started_at,
                    "ended_at": log.ended_at,
                    "duration_seconds": log.duration_seconds,
                    "stage": {
                        "id": stage.id,
                        "name": stage.name,
                    },
                    "performed_by": request.user.id,
                },
            },
            status=status.HTTP_200_OK,
        )


# ==========================================================
#                 LEVEL SENSOR ON VIEW
# ==========================================================


class _BaseSingleCommandAckView(APIView):
    """Shared business logic for enabling and disabling stage equipment/sensors over MQTT."""

    permission_classes = [IsAuthenticated]
    command = None  # "ENABLE" or "DISABLE"
    allowed_type_keyword = "level"
    invalid_type_detail = "Selected equipment is not a Level Sensor."
    asset_title = "Level Sensor"
    track_execution_on_enable = True
    ack_processing_grace = 0

    def _validate_stage_interlock(
        self, stage, equipment, config, controller_id, is_enable
    ):
        return None

    def _wait_for_sensor_ack(
        self,
        cache_key,
        controller_id,
        asset_id,
        stage_id,
        command,
        sent_at,
        timeout_seconds=5,
    ):
        import time
        from django.core.cache import cache
        from django.utils.dateparse import parse_datetime

        deadline = time.monotonic() + timeout_seconds + self.ack_processing_grace
        expected_topic = f"aquapod/test/{controller_id}/ack"

        while time.monotonic() < deadline:
            try:
                ack_data = cache.get(cache_key)
            except Exception:
                logger.exception(
                    "Equipment ACK cache read failed | Controller: %s | Asset: %s",
                    controller_id,
                    asset_id,
                )
                return None

            if isinstance(ack_data, dict):
                ack_controller = (
                    str(ack_data.get("controller_id") or "").strip().casefold()
                )
                ack_asset = str(ack_data.get("asset_id") or "").strip().casefold()
                ack_command = str(ack_data.get("command") or "").strip().upper()
                ack_received_at = None
                try:
                    if ack_data.get("received_at"):
                        ack_received_at = parse_datetime(ack_data["received_at"])
                except (TypeError, ValueError):
                    ack_received_at = None

                if (
                    ack_data.get("topic") == expected_topic
                    and ack_controller == controller_id.casefold()
                    and ack_asset == asset_id.casefold()
                    and ack_data.get("stage_id") == stage_id
                    and ack_command == command
                    and ack_received_at is not None
                    and timezone.is_aware(ack_received_at)
                    and sent_at
                    <= ack_received_at
                    <= sent_at + timedelta(seconds=timeout_seconds)
                ):
                    return ack_data

            time.sleep(0.05)

        return None

    def post(self, request, equipment_id, *, assigned_stage_id=None):
        from django.core.cache import cache

        command = str(self.command or "").strip().upper()
        is_enable = command == "ENABLE"

        equipment = get_object_or_404(
            Equipment.objects.select_related("equipment_type"),
            id=equipment_id,
        )

        if not equipment.equipment_type:
            return Response(
                {"success": False, "detail": "Equipment type is not configured."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if self.allowed_type_keyword not in equipment.equipment_type.name.lower():
            return Response(
                {"success": False, "detail": self.invalid_type_detail},
                status=status.HTTP_400_BAD_REQUEST,
            )

        serializer = EquipmentOnOffSerializer(
            data=(
                request.data
                if assigned_stage_id is None
                else {"stage_id": assigned_stage_id}
            )
        )
        serializer.is_valid(raise_exception=True)
        stage_id = serializer.validated_data.get("stage_id")

        if not stage_id:
            return Response(
                {"success": False, "detail": "stage_id is required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        stage = get_object_or_404(TreatmentStage, id=stage_id)
        asset_id = str(equipment.code or "").strip()
        controller_id = str(stage.controller_id or "").strip()

        if not asset_id or not controller_id:
            return Response(
                {
                    "success": False,
                    "detail": "Asset or controller ID is not configured.",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        controller_code = controller_id.casefold()
        asset_code = asset_id.casefold()
        command_topic = f"aquapod/test/{controller_id}/asset/set"
        ack_cache_key = f"mqtt_ack:{controller_code}:{command}:{asset_code}"
        command_payload = {"asset_id": asset_id, "command": command}

        with transaction.atomic():
            config = (
                StageEquipmentConfig.objects.select_for_update()
                .filter(equipment=equipment, stage=stage)
                .first()
            )
            if not config:
                if not _is_registered_stage_equipment(stage, equipment):
                    return Response(
                        {
                            "success": False,
                            "detail": "Equipment is not registered to this stage.",
                            "error_code": "ASSET_MAPPING_REQUIRED",
                            "command_sent": False,
                        },
                        status=status.HTTP_409_CONFLICT,
                    )
                try:
                    heartbeat = _read_controller_heartbeat(controller_id)
                except Exception:
                    logger.exception(
                        "Live heartbeat check failed | Controller: %s", controller_id
                    )
                    heartbeat = None
                initial_status = (
                    "ACTIVE"
                    if str(heartbeat or "").strip().upper() == "ALIVE"
                    else "INACTIVE"
                )
                config, _ = StageEquipmentConfig.objects.get_or_create(
                    stage=stage,
                    equipment=equipment,
                    defaults={
                        "status": initial_status,
                        "is_active": True,
                        "current_state": "OFF",
                        "duration_seconds": None,
                    },
                )
                config = StageEquipmentConfig.objects.select_for_update().get(
                    pk=config.pk
                )
                if initial_status == "ACTIVE" and stage.controller_status != "ONLINE":
                    TreatmentStage.objects.filter(pk=stage.pk).exclude(
                        controller_status="ONLINE"
                    ).update(controller_status="ONLINE")

            if not config.is_active:
                return Response(
                    {
                        "success": False,
                        "detail": f"{self.asset_title} configuration is inactive.",
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            if config.status != "ACTIVE":
                _reactivate_config_if_heartbeat_alive(stage, config, controller_id)

            availability = _read_controller_availability(controller_id)
            if config.status in {"ACTIVE", "INACTIVE"} and availability == "OFFLINE":
                return Response(
                    {
                        "success": False,
                        "detail": f"Controller is offline. {self.asset_title} command was not sent.",
                        "data": {
                            "config_id": config.id,
                            "controller_id": controller_id,
                            "asset_id": asset_id,
                            "command": command,
                            "controller_status": "OFFLINE",
                            "error_code": "CONTROLLER_UNAVAILABLE",
                            "command_sent": False,
                        },
                    },
                    status=status.HTTP_503_SERVICE_UNAVAILABLE,
                )

            if config.status != "ACTIVE":
                return Response(
                    {
                        "success": False,
                        "detail": f"{self.asset_title} is unavailable due to {config.status} status.",
                        "data": {"config_id": config.id, "status": config.status},
                    },
                    status=status.HTTP_409_CONFLICT,
                )

            interlock_error = self._validate_stage_interlock(
                stage, equipment, config, controller_id, is_enable
            )
            if interlock_error is not None:
                return interlock_error

            reported = cache.get(f"mqtt_reported_state:{controller_code}:{asset_code}")
            reported_enabled = (
                reported.get("enabled") if isinstance(reported, dict) else None
            )
            enabled_flag_cached = (
                cache.get(_asset_enabled_cache_key(controller_id, asset_id)) is True
            )
            if self.track_execution_on_enable:
                has_open_log = EquipmentManualExecution.objects.filter(
                    equipment=equipment,
                    stage=stage,
                    action="ON",
                    ended_at__isnull=True,
                ).exists()
                if (
                    is_enable
                    and config.current_state == "ON"
                    and reported_enabled is not False
                ):
                    return Response(
                        {
                            "success": False,
                            "detail": f"{self.asset_title} is already enabled.",
                            "data": {
                                "config_id": config.id,
                                "asset_id": asset_id,
                                "current_state": config.current_state,
                            },
                        },
                        status=status.HTTP_400_BAD_REQUEST,
                    )

                if (
                    not is_enable
                    and config.current_state == "OFF"
                    and not has_open_log
                    and reported_enabled is not True
                ):
                    return Response(
                        {
                            "success": False,
                            "detail": f"{self.asset_title} is already disabled.",
                            "data": {
                                "config_id": config.id,
                                "asset_id": asset_id,
                                "current_state": config.current_state,
                            },
                        },
                        status=status.HTTP_400_BAD_REQUEST,
                    )
            else:
                if is_enable:
                    # Controller009 ON reads this same timestamp-ordered ACK/telemetry
                    # state. The hour-long ENABLE cache can outlive a later disable.
                    if controller_code == "controller009":
                        already_enabled = config.enabled is True
                    else:
                        already_enabled = (
                            enabled_flag_cached or reported_enabled is True
                        ) and reported_enabled is not False
                    if already_enabled:
                        return Response(
                            {
                                "success": False,
                                "detail": f"{self.asset_title} is already enabled.",
                                "data": {
                                    "config_id": config.id,
                                    "asset_id": asset_id,
                                    "current_state": config.current_state,
                                },
                            },
                            status=status.HTTP_400_BAD_REQUEST,
                        )
                else:
                    if not enabled_flag_cached and reported_enabled is False:
                        return Response(
                            {
                                "success": False,
                                "detail": f"{self.asset_title} is already disabled.",
                                "data": {
                                    "config_id": config.id,
                                    "asset_id": asset_id,
                                    "current_state": config.current_state,
                                },
                            },
                            status=status.HTTP_400_BAD_REQUEST,
                        )

            try:
                cache.delete(ack_cache_key)
                sent_at = timezone.now()
                subscriber_count = publish_mqtt_command(
                    topic=command_topic,
                    payload=json.dumps(command_payload),
                    qos=1,
                )
            except Exception:
                logger.exception(
                    "%s %s command publish failed | Asset: %s",
                    self.asset_title,
                    command,
                    asset_id,
                )
                return Response(
                    {
                        "success": False,
                        "detail": f"Unable to send {self.asset_title} {command} command.",
                    },
                    status=status.HTTP_503_SERVICE_UNAVAILABLE,
                )

            if not subscriber_count:
                return Response(
                    {"success": False, "detail": "MQTT worker is unavailable."},
                    status=status.HTTP_503_SERVICE_UNAVAILABLE,
                )

        ack = self._wait_for_sensor_ack(
            cache_key=ack_cache_key,
            controller_id=controller_id,
            asset_id=asset_id,
            stage_id=stage.id,
            command=command,
            sent_at=sent_at,
            timeout_seconds=5,
        )

        if not ack:
            availability = _read_controller_availability(controller_id)
            return Response(
                {
                    "success": False,
                    "detail": (
                        f"{self.asset_title} {command} command was sent, but controller "
                        "acknowledgement was not received."
                    ),
                    "data": {
                        "config_id": config.id,
                        "equipment_id": equipment.id,
                        "asset_id": asset_id,
                        "controller_id": controller_id,
                        "command": command,
                        "controller_status": (
                            "UNRESPONSIVE" if availability == "ONLINE" else availability
                        ),
                        "error_code": f"{command}_ACK_TIMEOUT",
                        "command_acknowledged": False,
                    },
                },
                status=(
                    status.HTTP_503_SERVICE_UNAVAILABLE
                    if availability == "OFFLINE"
                    else status.HTTP_504_GATEWAY_TIMEOUT
                ),
            )

        if not ack.get("accepted"):
            return Response(
                {
                    "success": False,
                    "detail": f"Controller rejected {self.asset_title} {command} command.",
                    "data": {
                        "config_id": config.id,
                        "equipment_id": equipment.id,
                        "asset_id": asset_id,
                        "controller_id": controller_id,
                        "command": command,
                        "command_status": "REJECTED",
                        "error_code": ack.get("reason") or "COMMAND_REJECTED",
                        "ack_status": ack.get("status"),
                        "reason": ack.get("reason"),
                        "command_acknowledged": True,
                    },
                },
                status=status.HTTP_409_CONFLICT,
            )

        ack_time = datetime.fromisoformat(ack["received_at"])
        local_ack_time = timezone.localtime(ack_time)
        enabled_key = _asset_enabled_cache_key(controller_id, asset_id)
        log = None

        with transaction.atomic():
            config = StageEquipmentConfig.objects.select_for_update().get(pk=config.id)
            if config.enabled_at is None or config.enabled_at < ack_time:
                StageEquipmentConfig.record_enabled(
                    stage.pk, equipment.pk, is_enable, ack_time, "ack"
                )
            if not self.track_execution_on_enable:
                if is_enable:
                    cache.set(enabled_key, True, timeout=3600)
                else:
                    cache.delete(enabled_key)
                response_status = status.HTTP_200_OK
            elif is_enable:
                open_logs = list(
                    EquipmentManualExecution.objects.select_for_update().filter(
                        equipment=equipment,
                        stage=stage,
                        action="ON",
                        ended_at__isnull=True,
                    )
                )
                for stale_log in open_logs:
                    stale_log.action = "OFF"
                    stale_log.ended_at = ack_time
                    stale_log.duration_seconds = max(
                        0, int((ack_time - stale_log.started_at).total_seconds())
                    )
                    stale_log.save(
                        update_fields=["action", "ended_at", "duration_seconds"]
                    )

                log = EquipmentManualExecution.objects.create(
                    equipment=equipment,
                    stage=stage,
                    action="ON",
                    started_at=ack_time,
                    performed_by=request.user,
                )
                config.current_state = "ON"
                config.start_time = local_ack_time.time()
                config.end_time = None
                config.save(
                    update_fields=[
                        "current_state",
                        "start_time",
                        "end_time",
                        "updated_at",
                    ]
                )
                cache.set(enabled_key, True, timeout=3600)
                response_status = status.HTTP_201_CREATED
            else:
                open_logs = list(
                    EquipmentManualExecution.objects.select_for_update()
                    .filter(
                        equipment=equipment,
                        stage=stage,
                        action="ON",
                        ended_at__isnull=True,
                    )
                    .order_by("-started_at", "-id")
                )
                log = open_logs[0] if open_logs else None
                for open_log in open_logs:
                    open_log.action = "OFF"
                    open_log.ended_at = ack_time
                    open_log.duration_seconds = max(
                        0, int((ack_time - open_log.started_at).total_seconds())
                    )
                    open_log.save(
                        update_fields=["action", "ended_at", "duration_seconds"]
                    )
                config.current_state = "OFF"
                config.end_time = local_ack_time.time()
                config.save(update_fields=["current_state", "end_time", "updated_at"])
                cache.delete(enabled_key)
                response_status = status.HTTP_200_OK

        return Response(
            {
                "success": True,
                "message": (
                    f"{self.asset_title} enabled successfully."
                    if is_enable
                    else f"{self.asset_title} disabled successfully."
                ),
                "data": {
                    "config_id": config.id,
                    "log_id": log.id if log else None,
                    "equipment_id": equipment.id,
                    "equipment_name": equipment.name,
                    "equipment_code": asset_id,
                    "controller_id": controller_id,
                    "command": command,
                    "action": (
                        command
                        if not self.track_execution_on_enable
                        else ("ON" if is_enable else "OFF")
                    ),
                    "enabled": is_enable,
                    "payload_sent": command_payload,
                    "topic": command_topic,
                    "current_state": config.current_state,
                    "ack_status": ack.get("status"),
                    "ack_reason": ack.get("reason"),
                    "ack_received_at": local_ack_time.isoformat(),
                    "started_at": log.started_at if log else None,
                    "ended_at": log.ended_at if log else None,
                    "duration_seconds": log.duration_seconds if log else None,
                    "stage": {"id": stage.id, "name": stage.name},
                    "performed_by": request.user.id,
                },
            },
            status=response_status,
        )


_BaseLevelSensorCommandView = _BaseSingleCommandAckView


class LevelSensorOnView(_BaseSingleCommandAckView):
    command = "ENABLE"


class LevelSensorOffView(_BaseSingleCommandAckView):
    command = "DISABLE"


LevelSensorEnableView = LevelSensorOnView
LevelSensorDisableView = LevelSensorOffView


class _BaseValveCommandView(_BaseSingleCommandAckView):
    allowed_type_keyword = "valve"
    invalid_type_detail = "Selected equipment is not a Valve."
    asset_title = "Valve"
    track_execution_on_enable = True

    def _validate_stage_interlock(
        self, stage, equipment, config, controller_id, is_enable
    ):
        if is_enable:
            blocking = _find_other_active_valve(stage, equipment, controller_id)
            if blocking:
                other_eq, other_cfg = blocking
                return Response(
                    {
                        "success": False,
                        "detail": (
                            f"Only one valve can run at a time. Disable or turn OFF "
                            f"{other_eq.name} ({other_eq.code}) first."
                        ),
                        "data": {
                            "error_code": "VALVE_MUTUAL_EXCLUSION",
                            "stage_id": stage.id,
                            "blocking_valve": {
                                "id": other_eq.id,
                                "name": other_eq.name,
                                "code": other_eq.code,
                                "current_state": (
                                    other_cfg.current_state if other_cfg else None
                                ),
                            },
                        },
                    },
                    status=status.HTTP_409_CONFLICT,
                )
            return None

        other_active = _find_other_active_valve(stage, equipment, controller_id)
        if not other_active:
            running_comp = _has_running_compressor_on_stage(stage, controller_id)
            if running_comp:
                comp_eq, comp_cfg = running_comp
                return Response(
                    {
                        "success": False,
                        "detail": (
                            f"Cannot disable valve while compressor {comp_eq.name} "
                            f"({comp_eq.code}) is running. Turn OFF the compressor first."
                        ),
                        "data": {
                            "error_code": "COMPRESSOR_ACTIVE",
                            "stage_id": stage.id,
                            "blocking_compressor": {
                                "id": comp_eq.id,
                                "name": comp_eq.name,
                                "code": comp_eq.code,
                                "current_state": (
                                    comp_cfg.current_state if comp_cfg else None
                                ),
                            },
                        },
                    },
                    status=status.HTTP_409_CONFLICT,
                )
        return None


class ValveEnableView(_BaseValveCommandView):
    """Enable a single valve on a stage while enforcing single-valve mutual exclusion."""

    command = "ENABLE"


class ValveDisableView(_BaseValveCommandView):
    """Disable a valve on a stage when no compressor depends on it running."""

    command = "DISABLE"


class _BaseCompressorCommandView(_BaseSingleCommandAckView):
    allowed_type_keyword = "compressor"
    invalid_type_detail = "Selected equipment is not a Compressor."
    asset_title = "Compressor"
    track_execution_on_enable = False

    # Allow time for a timely ACK to commit without accepting a stale ACK.
    ack_processing_grace = 2

    def _validate_stage_interlock(
        self, stage, equipment, config, controller_id, is_enable
    ):
        conflict = _compressor_command_conflict(stage, equipment, config, controller_id)
        if conflict is not None:
            return conflict
        if is_enable:
            return _ensure_compressor_valve_interlock(stage, controller_id)
        return None


class CompressorEnableView(_BaseCompressorCommandView):
    """Arm/enable a compressor over MQTT after verifying stage valve interlock."""

    command = "ENABLE"


class CompressorDisableView(_BaseCompressorCommandView):
    """Disable an idle/stopped compressor over MQTT."""

    command = "DISABLE"


# =========================================================
#                    STAGE SENSORS
# =========================================================
class StageSensorListView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, stage_id):
        stage = get_object_or_404(TreatmentStage, id=stage_id)
        print(stage)

        configs = StageEquipmentConfig.objects.filter(
            stage=stage,
            equipment__equipment_type__name__icontains="sensor",
            is_active=True,
        ).select_related(
            "equipment",
            "equipment__equipment_type",
        )
        print(configs)

        data = []

        for config in configs:
            data.append(
                {
                    "config_id": config.id,
                    "equipment_id": config.equipment.id,
                    "name": config.equipment.name,
                    "code": config.equipment.code,
                    "equipment_type": (
                        config.equipment.equipment_type.name
                        if config.equipment.equipment_type
                        else None
                    ),
                    "current_state": config.current_state,
                    "status": config.status,
                    "is_active": config.is_active,
                }
            )

        return Response(
            {
                "success": True,
                "message": "Stage sensors retrieved successfully.",
                "stage": {
                    "id": stage.id,
                    "name": stage.name,
                },
                "sensor_count": len(data),
                "sensors": data,
            },
            status=status.HTTP_200_OK,
        )


def _verified_dosing_history(equipment, stage_id, executions):
    """Fill gaps from verified manual completions without writing synthetic executions."""
    from treatment_process.models import StageBatchEventLog

    controller = (equipment.code or "").casefold().partition("_")[0]
    if controller not in DOSING_CONTROLLERS:
        return

    events = (
        StageBatchEventLog.objects.filter(
            equipment=equipment,
            stage_batch__isnull=True,
            stage__controller_id__iexact=controller,
            event="PROCESS_COMPLETED",
            reason="EXECUTION_CLOSED_DURATION_VERIFIED",
            parsed_payload__reason="MANUAL_OFF",
        )
        .select_related("stage")
        .order_by("-received_at", "-pk")
    )
    if stage_id:
        events = events.filter(stage_id=stage_id)

    # Both lists are newest first. Skip intervals covered by a physical log
    # or a more recent delivery of the same completion.
    from collections import defaultdict, deque

    recorded = defaultdict(deque)
    for row in executions:
        recorded[row["stage"]["id"] if row["stage"] else None].append(row)
    next_start = {}
    for event in events:
        payload = event.parsed_payload
        seconds = payload.get("total_running_sec")
        if (
            payload.get("timing_valid") is not True
            or type(seconds) is not int
            or not 0 <= seconds <= 2147483647
            or str(payload.get("asset_id")).casefold() != equipment.code.casefold()
            or str(payload.get("controller_id")).casefold() != controller
        ):
            continue
        end = event.received_at
        start = end - timedelta(seconds=seconds)
        key = event.stage_id
        if key in next_start and end >= next_start[key]:
            continue
        rows = recorded[key]
        while rows and rows[0]["started_at"] > end:
            rows.popleft()
        if rows and (rows[0]["ended_at"] is None or rows[0]["ended_at"] >= start):
            continue
        next_start[key] = start
        yield {
            "id": None,
            "completion_event_id": event.pk,
            "timing_source": "VERIFIED_COMPLETION_RECEIPT",
            "equipment": {
                "id": equipment.id,
                "name": equipment.name,
                "code": equipment.code,
                "equipment_type": (
                    equipment.equipment_type.name if equipment.equipment_type else None
                ),
            },
            "stage": {"id": key, "name": event.stage.name},
            "action": "OFF",
            "on_time": start,
            "off_time": end,
            "started_at": start,
            "ended_at": end,
            "duration_seconds": seconds,
            "is_running": False,
            "execution_status": "COMPLETED",
            "performed_by": None,
            "created_at": end,
        }


class EquipmentManualExecutionByEquipmentView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, equipment_id):

        equipment = get_object_or_404(
            Equipment.objects.select_related("equipment_type"),
            id=equipment_id,
        )

        logs = (
            _physical_manual_executions()
            .select_related(
                "equipment",
                "equipment__equipment_type",
                "stage",
                "performed_by",
            )
            .filter(equipment_id=equipment_id)
            .order_by("-started_at", "-id")
        )

        # ---------------------------------
        # FILTER BY ACTION
        # ---------------------------------

        action = request.query_params.get("action")
        stage_id = request.query_params.get("stage_id")

        if action:
            action = action.upper()

            if action not in ["ON", "OFF"]:
                return Response(
                    {
                        "success": False,
                        "message": "Invalid action. Use ON or OFF.",
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            if action == "ON":
                logs = logs.filter(ended_at__isnull=True)
            else:
                logs = logs.filter(ended_at__isnull=False)

        # ---------------------------------
        # FILTER BY STAGE
        # ---------------------------------

        if stage_id:
            logs = logs.filter(stage_id=stage_id)

        # ---------------------------------
        # EXECUTION HISTORY
        # ---------------------------------

        data = []

        for log in logs:

            is_running = log.ended_at is None

            data.append(
                {
                    "id": log.id,
                    "equipment": {
                        "id": log.equipment.id,
                        "name": log.equipment.name,
                        "code": log.equipment.code,
                        "equipment_type": (
                            log.equipment.equipment_type.name
                            if log.equipment.equipment_type
                            else None
                        ),
                    },
                    "stage": (
                        {
                            "id": log.stage.id,
                            "name": log.stage.name,
                        }
                        if log.stage
                        else None
                    ),
                    "action": log.action,
                    "on_time": log.started_at,
                    "off_time": log.ended_at,
                    "started_at": log.started_at,
                    "ended_at": log.ended_at,
                    "duration_seconds": log.duration_seconds,
                    "is_running": is_running,
                    "execution_status": ("RUNNING" if is_running else "COMPLETED"),
                    "performed_by": str(log.performed_by) if log.performed_by else None,
                    "created_at": log.created_at,
                }
            )

        if action != "ON":
            data.extend(_verified_dosing_history(equipment, stage_id, data))
            data.sort(key=lambda row: row["started_at"], reverse=True)

        # ---------------------------------
        # CURRENT EQUIPMENT CONFIGURATION
        # ---------------------------------

        config = (
            StageEquipmentConfig.objects.filter(
                equipment=equipment,
                is_active=True,
            )
            .order_by("-id")
            .first()
        )

        current_state = config.current_state if config else "OFF"

        # ---------------------------------
        # RESPONSE
        # ---------------------------------

        return Response(
            {
                "success": True,
                "message": "Equipment manual execution history retrieved successfully.",
                "equipment": {
                    "id": equipment.id,
                    "name": equipment.name,
                    "code": equipment.code,
                    "equipment_type": (
                        equipment.equipment_type.name
                        if equipment.equipment_type
                        else None
                    ),
                },
                "current_state": current_state,
                "status": config.status if config else "INACTIVE",
                "is_running": current_state == "ON",
                "count": len(data),
                "data": data,
            },
            status=status.HTTP_200_OK,
        )


class MergeManualDurationView(APIView):

    permission_classes = [IsAuthenticated]

    def post(self, request, stage_id):
        stage = get_object_or_404(TreatmentStage, id=stage_id)

        equipments = stage.equipments.all()
        merged_data = []

        for equipment in equipments:
            config = StageEquipmentConfig.objects.filter(
                stage=stage,
                equipment=equipment,
                is_active=True,
            ).first()

            if not config:
                continue

            # Only completed OFF logs that already have a duration
            latest_log = (
                _physical_manual_executions()
                .filter(
                    stage=stage,
                    equipment=equipment,
                    action="OFF",
                    duration_seconds__isnull=False,
                    ended_at__isnull=False,
                )
                .order_by("-id")
                .first()
            )

            if not latest_log:
                continue

            config.duration_seconds = latest_log.duration_seconds
            config.save(update_fields=["duration_seconds", "updated_at"])

            merged_data.append(
                {
                    "config_id": config.id,
                    "equipment_id": equipment.id,
                    "equipment_name": equipment.name,
                    "current_state": config.current_state,
                    "status": config.status,
                    "duration_seconds": config.duration_seconds,
                    "manual_log_id": latest_log.id,
                }
            )

        return Response(
            {
                "success": True,
                "message": "Latest manual duration merged successfully.",
                "stage": {
                    "id": stage.id,
                    "name": stage.name,
                },
                "count": len(merged_data),
                "data": merged_data,
            },
            status=status.HTTP_200_OK,
        )


class StageEquipmentsDurationView(APIView):

    permission_classes = [IsAuthenticated]

    def get(self, request, stage_id):
        stage = get_object_or_404(TreatmentStage, id=stage_id)

        equipments = stage.equipments.select_related("equipment_type").all()

        data = []
        for equipment in equipments:
            config = StageEquipmentConfig.objects.filter(
                equipment=equipment,
                stage=stage,
                is_active=True,
            ).first()

            data.append(
                {
                    "id": equipment.id,
                    "name": equipment.name,
                    "code": equipment.code,
                    "equipment_type": (
                        equipment.equipment_type.name
                        if equipment.equipment_type
                        else None
                    ),
                    "current_state": config.current_state if config else "OFF",
                    "status": config.status if config else "INACTIVE",
                    "is_running": (config.current_state == "ON" if config else False),
                    "duration_seconds": (config.duration_seconds if config else 0),
                }
            )

        return Response(
            {
                "success": True,
                "message": "Equipment durations under stage retrieved successfully.",
                "stage": {
                    "id": stage.id,
                    "name": stage.name,
                },
                "count": len(data),
                "data": data,
            },
            status=status.HTTP_200_OK,
        )


# ==========================================================
#          COAGULANT DOSING - MOTOR ON
# ==========================================================


class CoagulantDosingMotorOnView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, equipment_id):
        equipment = get_object_or_404(
            Equipment.objects.select_related("equipment_type"),
            id=equipment_id,
        )

        if not equipment.equipment_type:
            return Response(
                {"detail": "Equipment type is not configured."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        equipment_type = equipment.equipment_type.name.lower()

        if "motor" not in equipment_type and "pump" not in equipment_type:
            return Response(
                {
                    "detail": (
                        "This equipment is not a Motor/Pump. "
                        f"Current type: {equipment.equipment_type.name}"
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        stage_id = request.data.get("stage_id")

        if not stage_id:
            return Response(
                {"detail": "stage_id is required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        stage = get_object_or_404(TreatmentStage, id=stage_id)

        config, created = StageEquipmentConfig.objects.get_or_create(
            equipment=equipment,
            stage=stage,
        )

        if config.current_state == "ON":
            latest_on_log = (
                _physical_manual_executions()
                .filter(
                    equipment=equipment,
                    stage=stage,
                    action="ON",
                    ended_at__isnull=True,
                )
                .order_by("-started_at", "-id")
                .first()
            )

            return Response(
                {
                    "success": False,
                    "detail": "Motor is already ON.",
                    "data": {
                        "config_id": config.id,
                        "log_id": latest_on_log.id if latest_on_log else None,
                        "equipment_id": equipment.id,
                        "equipment_name": equipment.name,
                        "equipment_code": equipment.code,
                        "action": "ON",
                        "status": config.status,
                        "current_state": config.current_state,
                        "started_at": (
                            latest_on_log.started_at if latest_on_log else None
                        ),
                        "ended_at": None,
                        "duration_seconds": 0,
                        "stage": {
                            "id": stage.id,
                            "name": stage.name,
                        },
                    },
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        now = timezone.now()

        with transaction.atomic():
            log = EquipmentManualExecution.objects.create(
                equipment=equipment,
                stage=stage,
                action="ON",
                started_at=now,
                performed_by=request.user,
            )

            config.current_state = "ON"
            config.save(
                update_fields=[
                    "current_state",
                    "updated_at",
                ]
            )

        return Response(
            {
                "success": True,
                "message": "Motor turned ON successfully.",
                "data": {
                    "config_id": config.id,
                    "log_id": log.id,
                    "equipment": {
                        "id": equipment.id,
                        "name": equipment.name,
                        "code": equipment.code,
                        "equipment_type": equipment.equipment_type.name,
                    },
                    "action": "ON",
                    "status": config.status,
                    "current_state": config.current_state,
                    "started_at": log.started_at,
                    "ended_at": None,
                    "duration_seconds": 0,
                    "stage": {
                        "id": stage.id,
                        "name": stage.name,
                    },
                    "performed_by": request.user.id,
                },
            },
            status=status.HTTP_201_CREATED,
        )


# ==========================================================
#          COAGULANT DOSING - MOTOR OFF
# ==========================================================
class CoagulantDosingMotorOffView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, equipment_id):
        equipment = get_object_or_404(
            Equipment.objects.select_related("equipment_type"),
            id=equipment_id,
        )

        if not equipment.equipment_type:
            return Response(
                {"detail": "Equipment type is not configured."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        equipment_type = equipment.equipment_type.name.lower()

        if "motor" not in equipment_type and "pump" not in equipment_type:
            return Response(
                {
                    "detail": (
                        "This equipment is not a Motor/Pump. "
                        f"Current type: {equipment.equipment_type.name}"
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        stage_id = request.data.get("stage_id")

        if not stage_id:
            return Response(
                {"detail": "stage_id is required."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        stage = get_object_or_404(TreatmentStage, id=stage_id)

        config = StageEquipmentConfig.objects.filter(
            equipment=equipment,
            stage=stage,
        ).first()

        if not config:
            return Response(
                {
                    "success": False,
                    "detail": "StageEquipmentConfig does not exist for this motor and stage.",
                    "equipment_id": equipment.id,
                    "stage_id": stage.id,
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        if config.current_state == "OFF":
            return Response(
                {
                    "success": False,
                    "detail": "Motor is already OFF.",
                    "data": {
                        "config_id": config.id,
                        "equipment_id": equipment.id,
                        "stage_id": stage.id,
                        "status": config.status,
                        "current_state": config.current_state,
                    },
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        open_log = (
            _physical_manual_executions()
            .filter(
                equipment=equipment,
                stage=stage,
                action="ON",
                ended_at__isnull=True,
            )
            .order_by("-started_at", "-id")
            .first()
        )

        if not open_log:
            return Response(
                {
                    "success": False,
                    "detail": "No open ON log found for this motor.",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        now = timezone.now()
        duration = max(
            0,
            int((now - open_log.started_at).total_seconds()),
        )

        with transaction.atomic():
            open_log.ended_at = now
            open_log.duration_seconds = duration
            open_log.save(
                update_fields=[
                    "ended_at",
                    "duration_seconds",
                ]
            )

            off_log = EquipmentManualExecution.objects.create(
                equipment=equipment,
                stage=stage,
                action="OFF",
                started_at=now,
                ended_at=now,
                duration_seconds=duration,
                performed_by=request.user,
            )

            config.current_state = "OFF"
            config.save(
                update_fields=[
                    "current_state",
                    "updated_at",
                ]
            )

        return Response(
            {
                "success": True,
                "message": "Motor turned OFF successfully.",
                "data": {
                    "config_id": config.id,
                    "log_id": off_log.id,
                    "previous_on_log_id": open_log.id,
                    "equipment": {
                        "id": equipment.id,
                        "name": equipment.name,
                        "code": equipment.code,
                        "equipment_type": equipment.equipment_type.name,
                    },
                    "action": "OFF",
                    "status": config.status,
                    "current_state": config.current_state,
                    "started_at": open_log.started_at,
                    "ended_at": now,
                    "duration_seconds": duration,
                    "stage": {
                        "id": stage.id,
                        "name": stage.name,
                    },
                    "performed_by": request.user.id,
                },
            },
            status=status.HTTP_200_OK,
        )


# =======================================================
#         COAGULANT DOSING - MOTOR AUTO ON
# =======================================================


class CoagulantDosingMotorAutoOnView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, stage_id, equipment_id):
        stage = get_object_or_404(TreatmentStage, id=stage_id)
        equipment = get_object_or_404(
            Equipment.objects.select_related("equipment_type"),
            id=equipment_id,
        )

        equipment_type = (
            equipment.equipment_type.name.lower() if equipment.equipment_type else ""
        )

        if "motor" not in equipment_type and "pump" not in equipment_type:
            return Response(
                {
                    "success": False,
                    "message": "Selected equipment is not a motor/pump.",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        if (
            "coagulant" not in equipment.name.lower()
            and "dosing" not in equipment.name.lower()
        ):
            return Response(
                {
                    "success": False,
                    "message": "Selected equipment is not a Coagulant Dosing Motor.",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        config, created = StageEquipmentConfig.objects.get_or_create(
            equipment=equipment,
            stage=stage,
            defaults={
                "is_active": True,
            },
        )

        if config.current_state == "ON":
            open_log = (
                _physical_manual_executions()
                .filter(
                    equipment=equipment,
                    stage=stage,
                    action="ON",
                    ended_at__isnull=True,
                )
                .order_by("-started_at", "-id")
                .first()
            )

            return Response(
                {
                    "success": True,
                    "message": "Coagulant Dosing Motor is already ON.",
                    "data": {
                        "equipment_id": equipment.id,
                        "equipment_name": equipment.name,
                        "stage_id": stage.id,
                        "stage_name": stage.name,
                        "current_state": config.current_state,
                        "status": config.status,
                        "mode": "AUTO",
                        "is_running": True,
                        "started_at": open_log.started_at if open_log else None,
                    },
                },
                status=status.HTTP_200_OK,
            )

        started_at = timezone.now()

        log = EquipmentManualExecution.objects.create(
            equipment=equipment,
            stage=stage,
            action="ON",
            started_at=started_at,
            performed_by=request.user,
        )

        config.current_state = "ON"
        config.save(update_fields=["current_state", "updated_at"])

        return Response(
            {
                "success": True,
                "message": "Coagulant Dosing Motor turned ON in Auto Mode.",
                "data": {
                    "equipment_id": equipment.id,
                    "equipment_name": equipment.name,
                    "equipment_code": equipment.code,
                    "equipment_type": (
                        equipment.equipment_type.name
                        if equipment.equipment_type
                        else None
                    ),
                    "stage_id": stage.id,
                    "stage_name": stage.name,
                    "current_state": config.current_state,
                    "status": config.status,
                    "mode": "AUTO",
                    "is_running": True,
                    "log_id": log.id,
                    "started_at": log.started_at,
                    "ended_at": None,
                    "duration_seconds": 0,
                },
            },
            status=status.HTTP_200_OK,
        )


class AssetCategoryCardsAPIView(APIView):
    """
    Returns category summaries and equipment counts.

    An equipment item may be linked to multiple treatment stages.
    Each equipment record is counted only once.
    """

    permission_classes = [IsAuthenticated]

    def get(self, request, *args, **kwargs):
        categories = {}

        # Initialize categories from the existing database records.
        for equipment_type in EquipmentType.objects.filter(is_active=True).order_by(
            "name"
        ):
            categories[equipment_type.id] = {
                "id": equipment_type.id,
                "name": equipment_type.name,
                "total_assets": 0,
                "running_count": 0,
                "stopped_count": 0,
                "unclassified_count": 0,
                "equipment_groups": {},
            }

        # Fetch each equipment record once and prefetch its stage
        # configurations to avoid a database query per equipment.
        equipment_records = (
            Equipment.objects.filter(
                user=request.user,
                equipment_type__is_active=True,
            )
            .select_related("equipment_type")
            .prefetch_related("stage_configurations")
            .order_by("name", "id")
        )

        for equipment in equipment_records:
            category_id = equipment.equipment_type_id

            # Ignore equipment belonging to an inactive category.
            if category_id not in categories:
                continue

            category = categories[category_id]
            category["total_assets"] += 1

            current_states = list(
                equipment.stage_configurations.values_list("current_state", flat=True)
            )

            states = set(current_states)

            if "ON" in states:
                display_status = "RUNNING"
                category["running_count"] += 1
            elif states and states == {"OFF"}:
                display_status = "STOPPED"
                category["stopped_count"] += 1
            else:
                display_status = "UNCLASSIFIED"
                category["unclassified_count"] += 1

            # Group repeated equipment names within each category,
            # as shown in the supplied dashboard design.
            groups = category["equipment_groups"]
            group = groups.get(equipment.name)

            if group is None:
                group = {
                    "name": equipment.name,
                    "total_count": 0,
                    "running_count": 0,
                    "stopped_count": 0,
                    "unclassified_count": 0,
                    "equipment_ids": [],
                }
                groups[equipment.name] = group

            group["total_count"] += 1
            group["equipment_ids"].append(equipment.id)

            if display_status == "RUNNING":
                group["running_count"] += 1
            elif display_status == "STOPPED":
                group["stopped_count"] += 1
            else:
                group["unclassified_count"] += 1

        # Convert internal dictionaries into JSON-serializable lists.
        result = []

        for category in categories.values():
            category["equipment"] = list(category.pop("equipment_groups").values())
            result.append(category)

        return Response({"categories": result})


# class AssetDetailsListAPIView(APIView):
#     permission_classes = [IsAuthenticated]

#     def get(self, request, *args, **kwargs):
#         queryset = (
#             Equipment.objects.filter(
#                 user=request.user,
#                 equipment_type__is_active=True,
#             )
#             .select_related("equipment_type")
#             .prefetch_related(
#                 "stage_configurations",
#                 "treatment_stages",
#             )
#             .order_by("name", "id")
#         )

#         search = request.query_params.get("search", "").strip()

#         if search:
#             queryset = queryset.filter(
#                 models.Q(name__icontains=search)
#                 | models.Q(code__icontains=search)
#                 | models.Q(equipment_type__name__icontains=search)
#                 | models.Q(treatment_stages__name__icontains=search)
#             ).distinct()

#         category_id = request.query_params.get("category")

#         if category_id:
#             if not category_id.isdigit():
#                 return Response(
#                     {"error": "category must be a valid category ID."},
#                     status=400,
#                 )

#             queryset = queryset.filter(equipment_type_id=int(category_id))

#         requested_status = request.query_params.get("status", "").strip().upper()

#         valid_statuses = {"ONLINE", "OFFLINE"}

#         if requested_status and requested_status not in valid_statuses:
#             return Response(
#                 {"error": "Invalid status. Use ONLINE or OFFLINE."},
#                 status=400,
#             )

#         rows = []

#         for equipment in queryset:
#             configurations = list(equipment.stage_configurations.all())
#             print(configurations)

#             current_states = [config.current_state for config in configurations]

#             display_status = (
#                 "ONLINE"
#                 if any(config.status == "ACTIVE" for config in configurations)
#                 else "OFFLINE"
#             )

#             if requested_status and display_status != requested_status:
#                 continue

#             stages = (
#                 equipment.treatment_stages.filter(is_active=True)
#                 .order_by("sequence")
#                 .values(
#                     "id",
#                     "name",
#                     "stage_type",
#                     "sequence",
#                 )
#             )

#             rows.append(
#                 {
#                     "id": equipment.id,
#                     "name": equipment.name,
#                     "type": equipment.equipment_type.name,
#                     "stages": list(stages),
#                     "current_state": current_states,
#                     "status": display_status,
#                 }
#             )

#         try:
#             page_number = int(request.query_params.get("page", "1"))
#             page_size = int(request.query_params.get("page_size", "10"))

#         except (ValueError, TypeError):
#             return Response(
#                 {"error": "page and page_size must be integers."},
#                 status=400,
#             )

#         if page_number < 1 or page_size < 1 or page_size > 100:
#             return Response(
#                 {"error": "page must be >= 1; page_size must be 1-100."},
#                 status=400,
#             )

#         paginator = Paginator(rows, page_size)

#         try:
#             page_obj = paginator.page(page_number)

#         except EmptyPage:
#             return Response(
#                 {"error": "Requested page does not exist."},
#                 status=404,
#             )

#         results = []

#         start_index = page_obj.start_index()

#         for index, row in enumerate(
#             page_obj.object_list,
#             start=start_index,
#         ):
#             results.append(
#                 {
#                     "s_no": index,
#                     **row,
#                 }
#             )

#         return Response(
#             {
#                 "count": paginator.count,
#                 "page": page_number,
#                 "page_size": page_size,
#                 "total_pages": paginator.num_pages,
#                 "results": results,
#             },
#             status=200,
#         )


from django.db import models
from django.db.models import Exists, OuterRef, Prefetch
from django.core.paginator import Paginator, EmptyPage

from rest_framework.views import APIView
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework import status

from .models import Equipment
from treatment_process.models import TreatmentStage, StageEquipmentConfig


class AssetDetailsListAPIView(APIView):

    permission_classes = [IsAuthenticated]

    def get(self, request, *args, **kwargs):

        # -------------------------------------------------
        # 1. BASE QUERYSET
        # -------------------------------------------------

        active_configuration = StageEquipmentConfig.objects.filter(
            equipment_id=OuterRef("pk"),
            status="ACTIVE",
        )

        queryset = (
            Equipment.objects.filter(
                user=request.user,
                equipment_type__is_active=True,
            )
            .annotate(is_online=Exists(active_configuration))
            .select_related(
                "equipment_type",
            )
            .prefetch_related(
                "stage_configurations",
                Prefetch(
                    "treatment_stages",
                    queryset=TreatmentStage.objects.filter(is_active=True).order_by(
                        "sequence"
                    ),
                ),
            )
            .order_by("name", "id")
        )

        # -------------------------------------------------
        # 2. SEARCH FILTER
        # -------------------------------------------------

        search = request.query_params.get("search", "").strip()

        if search:
            queryset = queryset.filter(
                models.Q(name__icontains=search)
                | models.Q(code__icontains=search)
                | models.Q(equipment_type__name__icontains=search)
                | models.Q(treatment_stages__name__icontains=search)
            ).distinct()

        # -------------------------------------------------
        # 3. CATEGORY FILTER
        # -------------------------------------------------

        category_id = request.query_params.get("category")

        if category_id:

            if not category_id.isdigit():
                return Response(
                    {"error": "category must be a valid category ID."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            queryset = queryset.filter(equipment_type_id=int(category_id))

        # -------------------------------------------------
        # 4. STATUS FILTER
        # -------------------------------------------------

        requested_status = request.query_params.get("status", "").strip().upper()

        valid_statuses = {
            "ONLINE",
            "OFFLINE",
        }

        if requested_status and requested_status not in valid_statuses:
            return Response(
                {"error": "Invalid status. Use ONLINE or OFFLINE."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if requested_status == "ONLINE":

            queryset = queryset.filter(is_online=True)

        elif requested_status == "OFFLINE":

            queryset = queryset.filter(is_online=False)

        # -------------------------------------------------
        # 5. PAGINATION VALIDATION
        # -------------------------------------------------

        try:
            page_number = int(request.query_params.get("page", "1"))

            page_size = int(request.query_params.get("page_size", "10"))

        except (ValueError, TypeError):

            return Response(
                {"error": "page and page_size must be integers."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if page_number < 1 or page_size < 1 or page_size > 100:

            return Response(
                {"error": "page must be >= 1; page_size must be 1-100."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # -------------------------------------------------
        # 6. DATABASE-LEVEL PAGINATION
        # -------------------------------------------------

        paginator = Paginator(
            queryset,
            page_size,
        )

        try:
            page_obj = paginator.page(page_number)

        except EmptyPage:

            return Response(
                {"error": "Requested page does not exist."},
                status=status.HTTP_404_NOT_FOUND,
            )

        # -------------------------------------------------
        # 7. BUILD RESPONSE
        # -------------------------------------------------

        results = []

        for index, equipment in enumerate(
            page_obj.object_list,
            start=page_obj.start_index(),
        ):

            # Get prefetched configurations
            configurations = equipment.stage_configurations.all()

            current_states = [config.current_state for config in configurations]

            # Determine equipment status
            display_status = "ONLINE" if equipment.is_online else "OFFLINE"

            # Get prefetched active treatment stages
            stages = [
                {
                    "id": stage.id,
                    "name": stage.name,
                    "stage_type": stage.stage_type,
                    "sequence": stage.sequence,
                }
                for stage in equipment.treatment_stages.all()
            ]

            results.append(
                {
                    "s_no": index,
                    "id": equipment.id,
                    "name": equipment.name,
                    "type": equipment.equipment_type.name,
                    "stages": stages,
                    "current_state": current_states,
                    "status": display_status,
                }
            )

        # -------------------------------------------------
        # 8. FINAL RESPONSE
        # -------------------------------------------------

        return Response(
            {
                "count": paginator.count,
                "page": page_number,
                "page_size": page_size,
                "total_pages": paginator.num_pages,
                "results": results,
            },
            status=status.HTTP_200_OK,
        )


# =========================================================
#          ASSET DETAILS BY ID
# =========================================================


class AssetDetailsByIdAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, pk, *args, **kwargs):

        equipment = (
            Equipment.objects.filter(
                id=pk,
                user=request.user,
                equipment_type__is_active=True,
            )
            .select_related("equipment_type")
            .prefetch_related(
                "stage_configurations",
                "treatment_stages",
            )
            .first()
        )

        if not equipment:
            return Response(
                {
                    "success": False,
                    "message": "Equipment not found.",
                    "data": None,
                },
                status=404,
            )

        configurations = list(equipment.stage_configurations.all())

        current_states = [config.current_state for config in configurations]

        if "ON" in current_states:
            operating_status = "RUNNING"

        elif current_states and all(state == "OFF" for state in current_states):
            operating_status = "STOPPED"

        else:
            operating_status = "UNCLASSIFIED"

        stages = equipment.treatment_stages.filter(is_active=True).order_by("sequence")

        stage = stages.first()

        # Runtime Calculation
        now = timezone.now()
        today = timezone.localdate()
        current_timezone = timezone.get_current_timezone()

        today_start = timezone.make_aware(
            datetime.combine(today, time.min),
            current_timezone,
        )

        tomorrow_start = today_start + timedelta(days=1)

        active_stage_ids = {
            config.stage_id for config in configurations if config.current_state == "ON"
        }

        manual_logs = (
            _physical_manual_executions()
            .filter(
                equipment=equipment,
                action="ON",
                started_at__isnull=False,
                started_at__lt=now,
            )
            .only(
                "stage_id",
                "started_at",
                "ended_at",
            )
            .order_by("started_at")
        )

        intervals = []

        for log in manual_logs:

            start_time = log.started_at

            if log.ended_at:
                end_time = log.ended_at

            elif log.stage_id in active_stage_ids:
                end_time = now

            else:
                continue

            if end_time <= start_time:
                continue

            intervals.append((start_time, end_time))

        # Merge overlapping intervals
        def merge_intervals(intervals):

            if not intervals:
                return []

            intervals = sorted(
                intervals,
                key=lambda item: item[0],
            )

            merged = [intervals[0]]

            for start, end in intervals[1:]:

                previous_start, previous_end = merged[-1]

                if start <= previous_end:
                    merged[-1] = (
                        previous_start,
                        max(previous_end, end),
                    )

                else:
                    merged.append((start, end))

            return merged

        merged_intervals = merge_intervals(intervals)

        total_seconds = 0
        today_seconds = 0

        for start_time, end_time in merged_intervals:

            # Total Runtime
            total_seconds += (end_time - start_time).total_seconds()

            # Today's Runtime
            overlap_start = max(
                start_time,
                today_start,
            )

            overlap_end = min(
                end_time,
                tomorrow_start,
                now,
            )

            if overlap_end > overlap_start:
                today_seconds += (overlap_end - overlap_start).total_seconds()

        # Runtime Formatter
        def format_runtime(seconds):

            total_minutes = int(seconds // 60)

            hours, minutes = divmod(
                total_minutes,
                60,
            )

            return f"{hours:02d}h {minutes:02d}m"

        runtime_today = format_runtime(today_seconds)
        total_runtime = format_runtime(total_seconds)

        # Asset Image
        asset_image = None

        image_field = getattr(
            equipment,
            "image",
            None,
        )

        if image_field and image_field.name:
            asset_image = request.build_absolute_uri(image_field.url)

        # Last Updated
        last_updated = getattr(
            equipment,
            "updated_at",
            None,
        )

        # Response Data
        data = {
            "id": equipment.id,
            "asset_id": equipment.code,
            "asset_name": equipment.name,
            "asset_image": asset_image,
            "asset_type": equipment.equipment_type.name,
            "category": equipment.equipment_type.name,
            "stage_name": stage.name if stage else None,
            "stage_type": stage.stage_type if stage else None,
            "location": getattr(
                equipment,
                "location",
                None,
            ),
            "installation_date": getattr(
                equipment,
                "installation_date",
                None,
            ),
            "manufacturer": getattr(
                equipment,
                "manufacturer",
                None,
            ),
            "model": getattr(
                equipment,
                "model_number",
                None,
            ),
            "current_state": current_states,
            "status": operating_status,
            "is_active": equipment.is_active,
            "last_updated": last_updated,
            "runtime_today": runtime_today,
            "total_runtime": total_runtime,
        }

        return Response(
            {
                "success": True,
                "message": "Asset details retrieved successfully.",
                "data": data,
            },
            status=200,
        )


class AssetOverviewAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, *args, **kwargs):
        equipment_records = (
            Equipment.objects.filter(
                user=request.user,
                equipment_type__is_active=True,
            )
            .prefetch_related("stage_configurations")
            .order_by("id")
        )

        total_assets = 0
        running_count = 0
        stopped_count = 0
        maintenance_count = 0
        fault_count = 0
        unclassified_count = 0

        for equipment in equipment_records:
            total_assets += 1

            configurations = list(equipment.stage_configurations.all())

            # No stage configuration means status is unknown.
            if not configurations:
                unclassified_count += 1
                continue

            config_statuses = {config.status for config in configurations}
            current_states = {config.current_state for config in configurations}

            # Use a deterministic priority when stage configurations
            # disagree about the equipment's condition.
            if "FAULT" in config_statuses:
                fault_count += 1

            elif "MAINTENANCE" in config_statuses:
                maintenance_count += 1

            elif "ON" in current_states:
                running_count += 1

            elif current_states == {"OFF"}:
                stopped_count += 1

            else:
                unclassified_count += 1

        return Response(
            {
                "total_assets": total_assets,
                "running": running_count,
                "stopped": stopped_count,
                "maintenance": maintenance_count,
                "fault": fault_count,
                "unclassified": unclassified_count,
            }
        )


class MixingMotorOnAPIView(APIView):

    def post(self, request):

        if not request.user.is_authenticated:
            return Response(
                {
                    "success": False,
                    "message": "Authentication required. Please log in.",
                },
                status=status.HTTP_401_UNAUTHORIZED,
            )

        # =========================================
        # 1. VALIDATE REQUEST DATA
        # =========================================

        serializer = MotorOnSerializer(data=request.data)

        if not serializer.is_valid():

            return Response(
                {
                    "success": False,
                    "message": "Invalid request data",
                    "errors": serializer.errors,
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        stage_id = serializer.validated_data["stage_id"]
        equipment_id = serializer.validated_data["equipment_id"]
        voltage = serializer.validated_data["voltage"]
        duration_sec = serializer.validated_data["duration_sec"]

        MIN_MOTOR_VOLTAGE = 1.3  # Example only
        MAX_MOTOR_VOLTAGE = 3.3  # Example only

        if not MIN_MOTOR_VOLTAGE <= voltage <= MAX_MOTOR_VOLTAGE:
            return Response(
                {
                    "success": False,
                    "message": (
                        f"Voltage must be between "
                        f"{MIN_MOTOR_VOLTAGE}V and {MAX_MOTOR_VOLTAGE}V."
                    ),
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        # controller_code = controller_id.casefold()
        # asset_code = asset_id.casefold()

        # =========================================
        # 2. CHECK TREATMENT STAGE
        # =========================================

        stage = TreatmentStage.objects.filter(
            id=stage_id,
            is_active=True,
        ).first()

        if not stage:
            return Response(
                {
                    "success": False,
                    "message": "Treatment stage not found or inactive",
                },
                status=status.HTTP_404_NOT_FOUND,
            )

        controller_id = stage.controller_id
        controller_code = controller_id.casefold()

        # =========================================
        # 3. CHECK CONTROLLER STATUS
        # =========================================

        if stage.controller_status != "ONLINE":

            return Response(
                {
                    "success": False,
                    "message": "Controller is offline",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        # =========================================
        # 4. CHECK MOTOR CONFIGURATION
        # =========================================

        equipment_config = (
            StageEquipmentConfig.objects.select_related(
                "equipment",
                "stage",
            )
            .filter(
                stage=stage,
                equipment_id=equipment_id,
                is_active=True,
                status="ACTIVE",
            )
            .first()
        )

        if not equipment_config:
            return Response(
                {
                    "success": False,
                    "message": "Motor is not configured or inactive for this stage",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        asset_id = equipment_config.equipment.code
        asset_code = asset_id.casefold()

        if not equipment_config:

            return Response(
                {
                    "success": False,
                    "message": "Motor is not configured or inactive for this stage",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        # =========================================
        # 5. ENSURE THIS IS A MOTOR ASSET
        # =========================================

        if not asset_code.endswith("_motor1"):

            return Response(
                {
                    "success": False,
                    "message": "This API is only for the mixing motor",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        # =========================================
        # 6. CHECK TREATMENT BATCH STATUS
        # =========================================

        running_batch = StageBatch.objects.filter(
            stage=stage,
            status="RUNNING",
        ).first()

        if running_batch:

            return Response(
                {
                    "success": False,
                    "message": (
                        "Treatment stage is currently running. "
                        "Stop the treatment process before manual motor operation."
                    ),
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        # =========================================
        # 7. CHECK EXISTING MANUAL REQUEST
        # =========================================

        pending_key = f"manual_motor_pending:" f"{controller_code}:" f"{asset_code}"

        active_key = f"manual_motor_active:" f"{controller_code}:" f"{asset_code}"

        if cache.get(pending_key) or cache.get(active_key):

            return Response(
                {
                    "success": False,
                    "message": "A manual motor operation is already in progress",
                },
                status=status.HTTP_409_CONFLICT,
            )

        # =========================================
        # 8. CREATE MANUAL EXECUTION RECORD
        # =========================================

        manual_execution = None

        try:

            with transaction.atomic():

                equipment_config = StageEquipmentConfig.objects.select_for_update().get(
                    pk=equipment_config.pk
                )

                if equipment_config.current_state != "OFF":
                    return Response(
                        {
                            "success": False,
                            "message": "Motor is already ON.",
                        },
                        status=status.HTTP_409_CONFLICT,
                    )

                if (
                    _physical_manual_executions()
                    .filter(
                        equipment=equipment_config.equipment,
                        stage=stage,
                        action="ON",
                        ended_at__isnull=True,
                    )
                    .exists()
                ):
                    return Response(
                        {
                            "success": False,
                            "message": "An open manual motor execution already exists.",
                        },
                        status=status.HTTP_409_CONFLICT,
                    )

                manual_execution = EquipmentManualExecution.objects.create(
                    equipment=equipment_config.equipment,
                    stage=stage,
                    action="ON",
                    started_at=timezone.now(),
                    performed_by=request.user,
                )

                # =========================================
                # 9. PREPARE PENDING REQUEST DATA
                # =========================================

                pending_data = {
                    "controller_id": stage.controller_id,
                    "asset_id": asset_id,
                    "voltage": voltage,
                    "duration_sec": duration_sec,
                    "manual_execution_id": manual_execution.id,
                    "performed_by_id": request.user.id,
                }

                # =========================================
                # 10. STORE REQUEST IN CACHE
                # =========================================

                cache.set(
                    pending_key,
                    pending_data,
                    timeout=duration_sec + 300,
                )

            # =========================================
            # 11. PUBLISH ENABLE COMMAND AFTER COMMIT
            # =========================================

            enable_payload = {
                "asset_id": asset_id,
                "command": "ENABLE",
            }

            enable_topic = f"aquapod/test/{stage.controller_id}/asset/set"

            publish_result = publish_mqtt_command(
                topic=enable_topic,
                payload=json.dumps(enable_payload),
                qos=1,
            )

            if not publish_result:

                raise RuntimeError("Failed to queue ENABLE command")

        except Exception:

            logger.exception(
                "MANUAL MOTOR REQUEST FAILED | " "Controller: %s | Asset: %s",
                controller_id,
                asset_id,
            )

            cache.delete(pending_key)
            if manual_execution is not None:
                now = timezone.now()
                EquipmentManualExecution.objects.filter(
                    pk=manual_execution.pk, ended_at__isnull=True
                ).update(action="OFF", ended_at=now, duration_seconds=0)

            return Response(
                {
                    "success": False,
                    "message": "Failed to create or publish manual motor request",
                },
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        # =========================================
        # 12. API RESPONSE
        # =========================================

        logger.info(
            "MANUAL MOTOR ENABLE REQUEST CREATED | "
            "Execution ID: %s | Controller: %s | Asset: %s",
            manual_execution.id,
            controller_id,
            asset_id,
        )

        return Response(
            {
                "success": True,
                "message": (
                    "Manual motor request created. "
                    "Waiting for ENABLE acknowledgement."
                ),
                "data": {
                    "execution_id": manual_execution.id,
                    "controller_id": stage.controller_id,
                    "stage_id": stage.id,
                    "stage_name": stage.name,
                    "equipment_id": equipment_config.equipment.id,
                    "asset_id": asset_id,
                    "voltage": voltage,
                    "duration_sec": duration_sec,
                    "status": "ENABLE_PENDING",
                    "motor": "OFF",
                },
            },
            status=status.HTTP_202_ACCEPTED,
        )


class MixingMotorOffAPIView(APIView):

    def post(self, request):

        # =========================================
        # 1. VALIDATE REQUEST DATA
        # =========================================

        stage_id = request.data.get("stage_id")
        equipment_id = request.data.get("equipment_id")

        if not stage_id or not equipment_id:
            return Response(
                {
                    "success": False,
                    "message": "stage_id and equipment_id are required.",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        # =========================================
        # 2. CHECK TREATMENT STAGE
        # =========================================

        stage = TreatmentStage.objects.filter(id=stage_id, is_active=True).first()

        if not stage:
            return Response(
                {"success": False, "message": "Treatment stage not found or inactive."},
                status=status.HTTP_404_NOT_FOUND,
            )

        controller_id = stage.controller_id
        controller_code = controller_id.casefold()

        # =========================================
        # 3. CHECK CONTROLLER STATUS
        # =========================================

        if stage.controller_status != "ONLINE":
            return Response(
                {"success": False, "message": "Controller is offline."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # =========================================
        # 4. CHECK MOTOR CONFIGURATION
        # =========================================

        equipment_config = (
            StageEquipmentConfig.objects.select_related("equipment", "stage")
            .filter(
                stage=stage, equipment_id=equipment_id, is_active=True, status="ACTIVE"
            )
            .first()
        )

        if not equipment_config:
            return Response(
                {"success": False, "message": "Active motor configuration not found."},
                status=status.HTTP_404_NOT_FOUND,
            )

        asset_id = equipment_config.equipment.code
        asset_code = asset_id.casefold()

        # =========================================
        # 5. ENSURE THIS IS A MOTOR ASSET
        # =========================================

        if not asset_code.endswith("_motor1"):
            return Response(
                {"success": False, "message": "This API is only for the mixing motor."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # =========================================
        # 6. CHECK MOTOR STATE
        # =========================================

        if equipment_config.current_state != "ON":
            return Response(
                {"success": False, "message": "Motor is already OFF."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        # =========================================
        # 7. FIND ACTIVE MANUAL EXECUTION
        # =========================================

        manual_execution = (
            EquipmentManualExecution.objects.filter(
                equipment=equipment_config.equipment,
                stage=stage,
                action="ON",
                ended_at__isnull=True,
            )
            .order_by("-created_at")
            .first()
        )

        if not manual_execution:
            active_motor_cache = cache.get(
                f"manual_motor_active:{controller_code}:{asset_code}"
            )
            active_exec_id = (
                active_motor_cache.get("manual_execution_id")
                if isinstance(active_motor_cache, dict)
                else None
            )
            if active_exec_id:
                manual_execution = EquipmentManualExecution.objects.filter(
                    id=active_exec_id,
                    equipment=equipment_config.equipment,
                    stage=stage,
                ).first()
                if manual_execution and (
                    manual_execution.action != "ON"
                    or manual_execution.ended_at is not None
                ):
                    manual_execution.action = "ON"
                    manual_execution.ended_at = None
                    manual_execution.duration_seconds = None
                    manual_execution.save(
                        update_fields=["action", "ended_at", "duration_seconds"]
                    )

        if not manual_execution:
            return Response(
                {
                    "success": False,
                    "message": "No active manual motor execution found.",
                },
                status=status.HTTP_404_NOT_FOUND,
            )

        # =========================================
        # 8. CHECK EXISTING OFF REQUEST
        # =========================================

        pending_key = f"manual_motor_off_pending:" f"{controller_code}:{asset_code}"

        if cache.get(pending_key):
            return Response(
                {"success": False, "message": "Motor OFF command is already pending."},
                status=status.HTTP_409_CONFLICT,
            )

        # =========================================
        # 9. PREPARE OFF COMMAND
        # =========================================

        off_payload = {"asset_id": asset_id, "command": "OFF"}

        off_topic = f"aquapod/test/{controller_id}/asset/set"

        # =========================================
        # 10. STORE PENDING REQUEST
        # =========================================

        pending_data = {
            "manual_execution_id": manual_execution.id,
            "stage_id": stage.id,
            "equipment_id": equipment_config.equipment_id,
            "equipment_config_id": equipment_config.id,
            "controller_id": controller_id,
            "asset_id": asset_id,
            "off_ack_received": False,
        }

        try:

            cache.set(pending_key, pending_data, timeout=300)

            # =========================================
            # 11. PUBLISH OFF COMMAND
            # =========================================

            publish_result = publish_mqtt_command(
                topic=off_topic, payload=json.dumps(off_payload), qos=1
            )

            if publish_result is None:
                raise RuntimeError("Failed to queue OFF command.")

        except Exception:

            cache.delete(pending_key)

            logger.exception(
                "MANUAL MOTOR OFF COMMAND FAILED | " "Controller: %s | Asset: %s",
                controller_id,
                asset_id,
            )

            return Response(
                {"success": False, "message": "Failed to publish motor OFF command."},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR,
            )

        # =========================================
        # 12. API RESPONSE
        # =========================================

        logger.info(
            "MANUAL MOTOR OFF REQUEST CREATED | "
            "Execution ID: %s | Controller: %s | Asset: %s",
            manual_execution.id,
            controller_id,
            asset_id,
        )

        return Response(
            {
                "success": True,
                "message": ("Motor OFF command sent. " "Waiting for acknowledgement."),
                "data": {
                    "execution_id": manual_execution.id,
                    "stage_id": stage.id,
                    "equipment_id": equipment_config.equipment_id,
                    "controller_id": controller_id,
                    "asset_id": asset_id,
                    "command": "OFF",
                    "status": "ACK_PENDING",
                },
            },
            status=status.HTTP_202_ACCEPTED,
        )


class _FlocculationDosingMixin:

    controller_id = "Controller006"
    permission_classes = [IsAuthenticated]

    def post(self, request, equipment_id):
        asset, command = self.asset, self.command
        payload = {
            "asset_id": f"{self.controller_id.casefold()}_{asset}",
            "command": command,
        }
        if asset == "stepper" and command == "ON":
            payload["delay_us"] = 1000
        if not 0 < equipment_id < 2**63:
            return Response({"detail": "Invalid equipment ID."}, status=400)

        serializer = EquipmentStageIdSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        extra_fields = set(request.data) - {"stage_id"}
        if extra_fields and (
            extra_fields != set(payload)
            or any(request.data[key] != value for key, value in payload.items())
        ):
            return Response(
                {"detail": "Send stage_id alone or with the exact command payload."},
                status=400,
            )

        stages = TreatmentStage.objects.filter(
            pk=serializer.validated_data["stage_id"],
            controller_id__iexact=self.controller_id,
            is_active=True,
            equipments__id=equipment_id,
            equipments__code__iexact=payload["asset_id"],
            equipments__is_active=True,
        )
        if not request.user.is_staff:
            stages = stages.filter(user=request.user)
        stage = stages.first()
        if not stage:
            return Response(
                {"detail": "Stage or assigned equipment unavailable."}, status=404
            )
        if (
            stage.controller_status != "ONLINE"
            or _read_controller_availability(self.controller_id) != "ONLINE"
        ):
            return Response({"detail": "Controller is offline."}, status=409)
        if StageBatch.objects.filter(stage=stage, status="RUNNING").exists():
            return Response({"detail": "A treatment batch is running."}, status=409)

        if command != "ENABLE":
            config = StageEquipmentConfig.objects.filter(
                stage=stage, equipment_id=equipment_id
            ).first()
            if not config:
                return Response({"detail": "Enable the equipment first."}, status=409)
            if not config.is_active or config.status != "ACTIVE":
                return Response(
                    {"detail": "Equipment configuration is inactive."}, status=409
                )
            if command == "DISABLE" and config.enabled is False:
                return Response(
                    {"detail": "Equipment is already disabled."}, status=409
                )
            if command == "ON" and config.enabled is False:
                return Response({"detail": "Enable the equipment first."}, status=409)

        if command == "ON" and asset in ("inletpump", "outletpump"):
            report = _get_fresh_reported_state(
                self.controller_id, payload["asset_id"], 15
            )
            if report and _telemetry_reports_active_or_fault(report):
                return Response(
                    {
                        "success": False,
                        "detail": "Pump feedback indicates activity or a fault. ON was not sent.",
                        "data": {
                            "asset_id": payload["asset_id"],
                            "error_code": "PUMP_ACTIVE_OR_FAULT",
                            "reported_state": report.get("reported_state"),
                            "contactor": report.get("contactor"),
                            "on_command_sent": False,
                        },
                    },
                    status=status.HTTP_409_CONFLICT,
                )

        if command == "DISABLE":
            return self._submit_disable(payload)
        return super().post(request, equipment_id)

    def _submit_disable(self, payload):
        return _submit_disable(self.controller_id, payload)


def _submit_disable(controller_id, payload):
    topic = topics.ASSET_CONTROL.format(controller_id)
    try:
        listeners = publish_mqtt_command(
            topic=topic, payload=json.dumps(payload), qos=1
        )
    except RedisError:
        listeners = 0
    if not listeners:
        return Response({"detail": "MQTT worker unavailable."}, status=503)
    return Response(
        {"status": "submitted", "topic": topic, "payload": payload}, status=202
    )


class _FlocculationEnableView(_FlocculationDosingMixin, _BaseSingleCommandAckView):
    command = "ENABLE"
    track_execution_on_enable = False
    invalid_type_detail = "Equipment type does not match this asset."


class _FlocculationOnView(_FlocculationDosingMixin, _BasePumpStyleOnView):
    command = "ON"
    skipped_enable_status = "NOT_REQUESTED"

    def _should_skip_enable(self, controller_id, asset_id):
        return True

    def _build_on_payload(self, asset_id, validated_data):
        payload = super()._build_on_payload(asset_id, validated_data)
        if self.asset == "stepper":
            payload["delay_us"] = 1000
        return payload

    def _extra_on_response_data(self, validated_data):
        return {"delay_us": 1000} if self.asset == "stepper" else {}


class FlocculationDosingInletPumpEnableAPIView(_FlocculationEnableView):
    asset = "inletpump"
    asset_title = "Inlet Pump"
    allowed_type_keyword = "pump"


class FlocculationDosingInletPumpOnAPIView(_FlocculationOnView):
    asset = "inletpump"
    asset_title = "Inlet Pump"
    asset_lower = "inlet pump"
    asset_upper = "INLET_PUMP"
    allowed_type_keywords = ("pump",)
    invalid_type_detail = "Expected Inlet Pump equipment."


class FlocculationDosingInletPumpOffAPIView(_FlocculationDosingMixin, MotorOffView):
    asset = "inletpump"
    command = "OFF"
    asset_title = "Inlet Pump"
    asset_lower = "inlet pump"
    asset_upper = "INLET_PUMP"


class FlocculationDosingInletPumpDisableAPIView(_FlocculationDosingMixin, APIView):
    asset = "inletpump"
    command = "DISABLE"


class FlocculationDosingOutletPumpEnableAPIView(_FlocculationEnableView):
    asset = "outletpump"
    asset_title = "Outlet Pump"
    allowed_type_keyword = "pump"


class FlocculationDosingOutletPumpOnAPIView(_FlocculationOnView):
    asset = "outletpump"
    asset_title = "Outlet Pump"
    asset_lower = "outlet pump"
    asset_upper = "OUTLET_PUMP"
    allowed_type_keywords = ("pump",)
    invalid_type_detail = "Expected Outlet Pump equipment."


class FlocculationDosingOutletPumpOffAPIView(_FlocculationDosingMixin, MotorOffView):
    asset = "outletpump"
    command = "OFF"
    asset_title = "Outlet Pump"
    asset_lower = "outlet pump"
    asset_upper = "OUTLET_PUMP"


class FlocculationDosingOutletPumpDisableAPIView(_FlocculationDosingMixin, APIView):
    asset = "outletpump"
    command = "DISABLE"


class FlocculationDosingCompressorEnableAPIView(
    _FlocculationDosingMixin, CompressorEnableView
):
    asset = "compressor"


class FlocculationDosingCompressorOnAPIView(_FlocculationOnView):
    asset = "compressor"
    asset_title = "Compressor"
    asset_lower = "compressor"
    asset_upper = "COMPRESSOR"
    allowed_type_keywords = ("compressor",)
    invalid_type_detail = "Expected Compressor equipment."

    def _validate_stage_interlocks(self, stage, equipment, controller_id):
        return _ensure_compressor_valve_interlock(stage, controller_id)


class FlocculationDosingCompressorOffAPIView(
    _FlocculationDosingMixin, CompressorOffView
):
    asset = "compressor"
    command = "OFF"


class FlocculationDosingCompressorDisableAPIView(_FlocculationDosingMixin, APIView):
    asset = "compressor"
    command = "DISABLE"


class FlocculationDosingStepperEnableAPIView(_FlocculationEnableView):
    asset = "stepper"
    asset_title = "Stepper Motor"
    allowed_type_keyword = "motor"


class FlocculationDosingStepperOnAPIView(_FlocculationOnView):
    asset = "stepper"
    asset_title = "Stepper Motor"
    asset_lower = "stepper motor"
    asset_upper = "STEPPER_MOTOR"
    allowed_type_keywords = ("motor",)
    invalid_type_detail = "Expected Stepper Motor equipment."


class FlocculationDosingStepperOffAPIView(
    _FlocculationDosingMixin, StepperMotorOffView
):
    asset = "stepper"
    command = "OFF"


class FlocculationDosingStepperDisableAPIView(_FlocculationDosingMixin, APIView):
    asset = "stepper"
    command = "DISABLE"


class EquipmentStatusAPIView(APIView):

    permission_classes = [IsAuthenticated]

    def get(self, request, equipment_id, stage_id=None):
        params = request.query_params
        if stage_id is not None:
            if "stage_id" in params and params["stage_id"] != str(stage_id):
                return Response({"detail": "Conflicting stage IDs."}, status=400)
            params = {"stage_id": stage_id}
        if "stage_id" not in params and 0 < equipment_id < 2**63:
            from rest_framework.exceptions import ValidationError
            from django.http import Http404
            from water_quality.device_api import get_device, sensor_status

            try:
                stage, device = get_device(request.user, equipment_id)
            except Http404:
                raise ValidationError({"stage_id": ["This field is required."]})
            return sensor_status(stage, device)
        serializer = EquipmentStageIdSerializer(data=params)
        serializer.is_valid(raise_exception=True)
        if not 0 < equipment_id < 2**63:
            return Response({"detail": "Invalid equipment ID."}, status=400)
        stages = TreatmentStage.objects.filter(is_active=True)
        if not request.user.is_staff:
            stages = stages.filter(user=request.user)
        stage = get_object_or_404(stages, pk=serializer.validated_data["stage_id"])
        equipment = get_object_or_404(
            Equipment.objects.filter(
                Q(treatment_stages=stage) | Q(stage_configurations__stage=stage)
            ).distinct(),
            pk=equipment_id,
            is_active=True,
        )
        if (
            stage.controller_id == "Controller009"
            and equipment.equipment_type.name.lower()
            in {"sensor", "water quality sensor"}
            and equipment.code.casefold() != "controller009_level_sensor1"
        ):
            from water_quality.device_api import get_device, sensor_status

            stage, device = get_device(request.user, equipment_id, stage.pk)
            return sensor_status(stage, device)
        stored_config = stage.equipment_configurations.filter(
            equipment=equipment
        ).first()
        config = stored_config if stored_config and stored_config.is_active else None
        sensing_state = {}
        if stage.controller_id == "Controller009":
            sensing_state = {
                "configuration_status": stored_config.status if stored_config else None,
                "current_state": stored_config.current_state if stored_config else None,
            }
        try:
            report = (
                _get_fresh_reported_state(stage.controller_id, equipment.code, 15) or {}
            )
        except RedisError:
            report = {}

        received = report.get("received_timestamp")
        if not isinstance(received, (int, float)) or not (
            0 <= timezone.now().timestamp() - received <= 15
        ):
            report = {}
        payload = report.get("payload") or {}
        enabled = config.enabled if config else None
        enabled_at = config.enabled_at if config else None
        source = config.enabled_source if config else None
        valid = report.get("feedback_valid") is not False
        if (
            valid
            and isinstance(report.get("enabled"), bool)
            and (enabled_at is None or received >= enabled_at.timestamp())
        ):
            enabled = report["enabled"]
            enabled_at = datetime.fromtimestamp(
                received, tz=timezone.get_current_timezone()
            )
            source = "telemetry"

        action = None
        if (
            enabled is not None
            and valid
            and stage.controller_status == "ONLINE"
            and payload.get("fault_active") is not True
            and report.get("reported_state") != "FAULT"
        ):
            action = "DISABLE" if enabled else "ENABLE"

        running = (
            valid
            and report.get("reported_output_state") == "ON"
            and payload.get("compressor") == "ON"
            and payload.get("contactor") == "ON"
            and payload.get("fault_active") is False
        )
        if running or (
            config
            and config.current_state == "ON"
            and equipment.code.casefold().endswith("_compressor")
        ):
            action = None

        fault_active = payload.get("fault_active")
        if (
            fault_active is None
            and valid
            and stage.controller_status == "ONLINE"
            and report.get("reported_state") == "IDLE"
            and payload.get("reason") in (None, "", "NO_FAULT")
        ):
            fault_active = False

        unresolved = _unresolved_asset_commands(stage, equipment).exists()
        return Response(
            {
                "success": True,
                "data": {
                    "equipment_id": equipment.id,
                    "stage_id": stage.id,
                    "controller_id": stage.controller_id,
                    "controller_status": stage.controller_status,
                    **sensing_state,
                    "asset_id": equipment.code,
                    "enabled": enabled,
                    "enabled_at": enabled_at.isoformat() if enabled_at else None,
                    "enabled_source": source,
                    "button_action": action,
                    "operation_action": (
                        "OFF"
                        if running and stage.controller_id != "Controller009"
                        else None
                    ),
                    "reconciliation_required": unresolved,
                    "button_source": source if action else None,
                    "state": report.get("reported_state"),
                    "fault_active": fault_active,
                    "reason": payload.get("reason"),
                    "received_at": report.get("received_at"),
                },
            },
            headers={"Cache-Control": "no-store"},
        )


class _SensingOnView(_BasePumpStyleOnView):
    skipped_enable_status = "NOT_REQUESTED"

    def _should_skip_enable(self, controller_id, asset_id):
        return True


def sensing_command_response(request, stage, device, asset, command):
    # Use the same ACK validation, timing and physical feedback as dosing.
    if command == "DISABLE":
        return _submit_disable(
            stage.controller_id, {"asset_id": device.code, "command": command}
        )

    title = asset.replace("-", " ").title()
    keyword = "pump" if asset.endswith("-pump") else "sensor"
    if command == "ENABLE":
        handler = _BaseSingleCommandAckView(
            command=command,
            track_execution_on_enable=False,
            asset_title=title,
            allowed_type_keyword=keyword,
            invalid_type_detail=f"Expected {title} equipment.",
        )
    elif command == "ON":
        handler = _SensingOnView(
            asset_title=title,
            asset_lower=title.lower(),
            asset_upper=asset.upper().replace("-", "_"),
            allowed_type_keywords=(keyword,),
            invalid_type_detail=f"Expected {title} equipment.",
        )
    else:
        return Response({"detail": "Unsupported sensing command."}, status=400)
    return handler.post(request, device.pk, assigned_stage_id=stage.pk)
