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

from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from mqtt import topics
from mqtt.redis_bus import publish_mqtt_command

from treatment_process.models import (
    StageEquipmentConfig,
    TreatmentProcess,
    TreatmentStage,
)

from .models import (
    Equipment,
    EquipmentManualExecution,
    EquipmentType,
)

from .serializers import (
    EquipmentOnOffSerializer,
    EquipmentSerializer,
    EquipmentTypeSerializer,
)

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
class ValveOnView(APIView):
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
        if "valve" not in equipment.equipment_type.name.lower():
            return Response(
                {
                    "detail": f"This equipment is not a Valve. Current type: {equipment.equipment_type.name}"
                },
                status=status.HTTP_400_BAD_REQUEST,
            )
        serializer = EquipmentOnOffSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        stage_id = serializer.validated_data.get("stage_id")
        process_id = serializer.validated_data.get("process_id")
        if not stage_id:
            return Response(
                {"detail": "stage_id is required for Valve ON."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        stage = get_object_or_404(TreatmentStage, id=stage_id)
        if process_id:
            get_object_or_404(
                TreatmentProcess,
                id=process_id,
                stage=stage,
            )
        config, created = StageEquipmentConfig.objects.get_or_create(
            equipment=equipment,
            stage=stage,
            defaults={
                "current_state": "OFF",
                "status": "ACTIVE",
                "is_active": True,
            },
        )
        if config.current_state == "ON":
            open_log = (
                EquipmentManualExecution.objects.filter(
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
                    "detail": "Valve is already ON.",
                    "data": {
                        "config_id": config.id,
                        "log_id": open_log.id if open_log else None,
                        "equipment_id": equipment.id,
                        "equipment_name": equipment.name,
                        "equipment_code": equipment.code,
                        "action": "ON",
                        "current_state": config.current_state,
                        "status": config.status,
                        "stage": {
                            "id": stage.id,
                            "name": stage.name,
                        },
                    },
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        # ---------------------------------
        # GENERATE DYNAMIC MQTT TOPIC
        # ---------------------------------

        topic = topics.VALVE_CONTROL.format(equipment.code)

        # ---------------------------------
        # MQTT COMMAND THROUGH REDIS
        # ---------------------------------

        try:

            subscriber_count = publish_mqtt_command(
                topic=topic,
                payload="ON",
                qos=1,
            )

            if subscriber_count == 0:
                return Response(
                    {
                        "success": False,
                        "detail": "MQTT worker is not available to receive commands.",
                    },
                    status=status.HTTP_503_SERVICE_UNAVAILABLE,
                )

        except Exception:
            return Response(
                {
                    "success": False,
                    "detail": "Unable to send Valve ON command through Redis.",
                },
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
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
                "message": "Valve ON command sent successfully.",
                "data": {
                    "config_id": config.id,
                    "equipment": {
                        "id": equipment.id,
                        "name": equipment.name,
                        "code": equipment.code,
                        "equipment_type": equipment.equipment_type.name,
                    },
                    "action": "ON",
                    "current_state": config.current_state,
                    "status": config.status,
                    "stage": {
                        "id": stage.id,
                        "name": stage.name,
                    },
                    "message": ("Waiting for device status confirmation."),
                },
            },
            status=status.HTTP_200_OK,
        )


# =================================================================
#                   VALVE OFF VIEW
# =================================================================


class ValveOffView(APIView):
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

        if "valve" not in equipment.equipment_type.name.lower():
            return Response(
                {
                    "detail": (
                        f"This equipment is not a Valve. "
                        f"Current type: {equipment.equipment_type.name}"
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        stage_id = request.data.get("stage_id")

        if not stage_id:
            return Response(
                {"detail": "stage_id is required for Valve OFF."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        stage = get_object_or_404(
            TreatmentStage,
            id=stage_id,
        )

        config = StageEquipmentConfig.objects.filter(
            equipment=equipment,
            stage=stage,
            is_active=True,
        ).first()

        if not config:
            return Response(
                {
                    "success": False,
                    "detail": (
                        "StageEquipmentConfig does not exist "
                        "for this valve and stage."
                    ),
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        if config.current_state == "OFF":
            return Response(
                {
                    "success": False,
                    "detail": "Valve is already OFF.",
                    "data": {
                        "config_id": config.id,
                        "equipment_id": equipment.id,
                        "stage_id": stage.id,
                        "current_state": config.current_state,
                        "status": config.status,
                    },
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        # ---------------------------------
        # CHECK MOTOR / PUMP STATE
        # ---------------------------------

        active_motor = (
            StageEquipmentConfig.objects.filter(
                stage=stage,
                equipment__equipment_type__name__iregex=r"motor|pump",
                is_active=True,
                current_state="ON",
            )
            .select_related(
                "equipment",
                "equipment__equipment_type",
            )
            .first()
        )

        if active_motor:
            return Response(
                {
                    "success": False,
                    "detail": "Cannot turn Valve OFF. Turn OFF the Motor/Pump first.",
                    "data": {
                        "motor_config_id": active_motor.id,
                        "motor_equipment_id": active_motor.equipment.id,
                        "motor_name": active_motor.equipment.name,
                        "motor_code": active_motor.equipment.code,
                        "motor_current_state": active_motor.current_state,
                        "stage": {
                            "id": stage.id,
                            "name": stage.name,
                        },
                    },
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        # ---------------------------------
        # GET ACTIVE VALVE ON LOG
        # ---------------------------------

        open_log = (
            EquipmentManualExecution.objects.filter(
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
                    "detail": "No active ON log found for this valve.",
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        # ---------------------------------
        # MQTT VALVE OFF COMMAND THROUGH REDIS
        # ---------------------------------

        try:
            subscriber_count = publish_mqtt_command(
                topic=topics.VALVE_CONTROL,
                payload="OFF",
                qos=1,
            )

            if subscriber_count == 0:
                return Response(
                    {
                        "success": False,
                        "detail": (
                            "MQTT worker is not available " "to receive commands."
                        ),
                    },
                    status=status.HTTP_503_SERVICE_UNAVAILABLE,
                )

        except Exception:
            logger.exception("Failed to send Valve OFF command through Redis.")

            return Response(
                {
                    "success": False,
                    "detail": ("Unable to send Valve OFF command through Redis."),
                },
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        # ---------------------------------
        # UPDATE VALVE LOG AND CONFIG
        # ---------------------------------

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
                "message": "Valve OFF command sent successfully.",
                "data": {
                    "config_id": config.id,
                    "log_id": open_log.id,
                    "equipment": {
                        "id": equipment.id,
                        "name": equipment.name,
                        "code": equipment.code,
                        "equipment_type": equipment.equipment_type.name,
                    },
                    "action": "OFF",
                    "current_state": config.current_state,
                    "status": config.status,
                    "started_at": open_log.started_at,
                    "started_at": open_log.started_at,
                    "ended_at": open_log.ended_at,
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
#                   MOTOR ON VIEW
# ==========================================================


class MotorOnView(APIView):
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
                        f"This equipment is not a Motor/Pump. "
                        f"Current type: {equipment.equipment_type.name}"
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        serializer = EquipmentOnOffSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        stage_id = serializer.validated_data.get("stage_id")

        if not stage_id:
            return Response(
                {"detail": "stage_id is required for Motor ON."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        stage = get_object_or_404(
            TreatmentStage,
            id=stage_id,
        )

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
                    {
                        "success": False,
                        "detail": "This equipment configuration is inactive.",
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            if config.current_state == "ON":
                open_log = (
                    EquipmentManualExecution.objects.filter(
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
                            "log_id": open_log.id if open_log else None,
                            "equipment_id": equipment.id,
                            "equipment_name": equipment.name,
                            "equipment_code": equipment.code,
                            "action": "ON",
                            "current_state": config.current_state,
                            "stage": {
                                "id": stage.id,
                                "name": stage.name,
                            },
                        },
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            # ---------------------------------
            # CHECK ACTIVE VALVE
            # ---------------------------------

            active_valve = (
                StageEquipmentConfig.objects.select_for_update()
                .filter(
                    stage=stage,
                    equipment__equipment_type__name__icontains="valve",
                    current_state="ON",
                    is_active=True,
                )
                .select_related(
                    "equipment",
                    "equipment__equipment_type",
                )
                .first()
            )

            if not active_valve:
                return Response(
                    {
                        "success": False,
                        "detail": (
                            "Cannot turn Motor ON. "
                            "No active valve is ON in this stage."
                        ),
                        "stage": {
                            "id": stage.id,
                            "name": stage.name,
                        },
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            # ---------------------------------
            # CHECK EXISTING OPEN EXECUTION
            # ---------------------------------

            existing_log = (
                EquipmentManualExecution.objects.select_for_update()
                .filter(
                    equipment=equipment,
                    stage=stage,
                    action="ON",
                    ended_at__isnull=True,
                )
                .order_by("-started_at", "-id")
                .first()
            )

            if existing_log:
                return Response(
                    {
                        "success": False,
                        "detail": (
                            "An unfinished manual execution record "
                            "already exists for this motor."
                        ),
                        "data": {
                            "log_id": existing_log.id,
                            "started_at": existing_log.started_at,
                        },
                    },
                    status=status.HTTP_409_CONFLICT,
                )

            # ---------------------------------
            # MQTT PUMP ON COMMAND THROUGH REDIS
            # ---------------------------------

            try:
                subscriber_count = publish_mqtt_command(
                    topic=topics.MQTT_PUMP_SET_TOPIC,
                    payload="ON",
                    qos=1,
                )

                if subscriber_count == 0:
                    return Response(
                        {
                            "success": False,
                            "detail": (
                                "MQTT worker is not available " "to receive commands."
                            ),
                        },
                        status=status.HTTP_503_SERVICE_UNAVAILABLE,
                    )

            except Exception:
                logger.exception("Failed to send Pump ON command through Redis.")

                return Response(
                    {
                        "success": False,
                        "detail": (
                            "Unable to send equipment ON command through Redis."
                        ),
                    },
                    status=status.HTTP_503_SERVICE_UNAVAILABLE,
                )

            # ---------------------------------
            # CREATE MANUAL EXECUTION RECORD
            # ---------------------------------

            now = timezone.now()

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
                "message": "Motor ON command sent successfully.",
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
                    "current_state": config.current_state,
                    "status": config.status,
                    "started_at": log.started_at,
                    "ended_at": log.ended_at,
                    "duration_seconds": log.duration_seconds,
                    "stage": {
                        "id": stage.id,
                        "name": stage.name,
                    },
                    "performed_by": request.user.id,
                    "valve": {
                        "config_id": active_valve.id,
                        "equipment_id": active_valve.equipment.id,
                        "name": active_valve.equipment.name,
                        "current_state": active_valve.current_state,
                    },
                },
            },
            status=status.HTTP_201_CREATED,
        )


# ==========================================================
#                   MOTOR OFF VIEW
# ==========================================================


class MotorOffView(APIView):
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
                        f"This equipment is not a Motor/Pump. "
                        f"Current type: {equipment.equipment_type.name}"
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        stage_id = request.data.get("stage_id")

        if not stage_id:
            return Response(
                {"detail": "stage_id is required for Motor OFF."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        stage = get_object_or_404(
            TreatmentStage,
            id=stage_id,
        )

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
                        "detail": (
                            "StageEquipmentConfig does not exist "
                            "for this motor and stage."
                        ),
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
                            "current_state": config.current_state,
                            "status": config.status,
                        },
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            # ---------------------------------
            # GET EXISTING OPEN ON RECORD
            # ---------------------------------

            open_log = (
                EquipmentManualExecution.objects.select_for_update()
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
                        "detail": (
                            "No active ON execution record found " "for this motor."
                        ),
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            # ---------------------------------
            # MQTT PUMP OFF COMMAND THROUGH REDIS
            # ---------------------------------

            try:
                subscriber_count = publish_mqtt_command(
                    topic=topics.MQTT_PUMP_SET_TOPIC,
                    payload="OFF",
                    qos=1,
                )

                if subscriber_count == 0:
                    return Response(
                        {
                            "success": False,
                            "detail": (
                                "MQTT worker is not available " "to receive commands."
                            ),
                        },
                        status=status.HTTP_503_SERVICE_UNAVAILABLE,
                    )

            except Exception:
                logger.exception("Failed to send Pump OFF command through Redis.")

                return Response(
                    {
                        "success": False,
                        "detail": (
                            "Unable to send equipment OFF command through Redis."
                        ),
                    },
                    status=status.HTTP_503_SERVICE_UNAVAILABLE,
                )

            # ---------------------------------
            # UPDATE SAME MANUAL EXECUTION RECORD
            # ---------------------------------

            now = timezone.now()

            duration = max(
                0,
                int((now - open_log.started_at).total_seconds()),
            )

            open_log.ended_at = now
            open_log.duration_seconds = duration

            open_log.save(
                update_fields=[
                    "ended_at",
                    "duration_seconds",
                ]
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
                "message": (
                    "Motor OFF command sent successfully. "
                    "Existing execution record updated."
                ),
                "data": {
                    "config_id": config.id,
                    "log_id": open_log.id,
                    "equipment": {
                        "id": equipment.id,
                        "name": equipment.name,
                        "code": equipment.code,
                        "equipment_type": equipment.equipment_type.name,
                    },
                    "action": "OFF",
                    "current_state": config.current_state,
                    "status": config.status,
                    "started_at": open_log.started_at,
                    "ended_at": open_log.ended_at,
                    "duration_seconds": open_log.duration_seconds,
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

            open_log = EquipmentManualExecution.objects.filter(
                equipment=equipment,
                stage=stage,
                action="ON",
                ended_at__isnull=True,
            ).first()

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
                EquipmentManualExecution.objects.select_for_update()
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


class LevelSensorOnView(APIView):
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

        if "level sensor" not in equipment.equipment_type.name.lower():
            return Response(
                {"detail": "Selected equipment is not a Level Sensor."},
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
                    {"success": False, "detail": "Level Sensor is inactive."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            if config.current_state == "ON":
                return Response(
                    {"success": False, "detail": "Level Sensor is already ON."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            open_log = EquipmentManualExecution.objects.filter(
                equipment=equipment,
                stage=stage,
                action="ON",
                ended_at__isnull=True,
            ).first()

            if open_log:
                return Response(
                    {
                        "success": False,
                        "detail": "An unfinished Level Sensor execution already exists.",
                        "log_id": open_log.id,
                    },
                    status=status.HTTP_409_CONFLICT,
                )

            try:
                subscriber_count = publish_mqtt_command(
                    topic=topics.MQTT_LEVEL_SENSOR_SET_TOPIC,
                    payload="ON",
                    qos=1,
                )

                if subscriber_count == 0:
                    return Response(
                        {"success": False, "detail": "MQTT worker is unavailable."},
                        status=status.HTTP_503_SERVICE_UNAVAILABLE,
                    )

            except Exception:
                logger.exception("Level Sensor ON command failed.")

                return Response(
                    {
                        "success": False,
                        "detail": "Unable to send Level Sensor ON command.",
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
                "message": "Level Sensor ON command sent successfully.",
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
#                 LEVEL SENSOR OFF VIEW
# ==========================================================


class LevelSensorOffView(APIView):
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

        if "level sensor" not in equipment.equipment_type.name.lower():
            return Response(
                {"detail": "Selected equipment is not a Level Sensor."},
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
                        "detail": "Level Sensor configuration not found.",
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            if config.current_state == "OFF":
                return Response(
                    {"success": False, "detail": "Level Sensor is already OFF."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            log = (
                EquipmentManualExecution.objects.select_for_update()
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
                        "detail": "No active Level Sensor execution found.",
                    },
                    status=status.HTTP_400_BAD_REQUEST,
                )

            try:
                subscriber_count = publish_mqtt_command(
                    topic=topics.MQTT_LEVEL_SENSOR_SET_TOPIC,
                    payload="OFF",
                    qos=1,
                )

                if subscriber_count == 0:
                    return Response(
                        {"success": False, "detail": "MQTT worker is unavailable."},
                        status=status.HTTP_503_SERVICE_UNAVAILABLE,
                    )

            except Exception:
                logger.exception("Level Sensor OFF command failed.")

                return Response(
                    {
                        "success": False,
                        "detail": "Unable to send Level Sensor OFF command.",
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
                "message": "Level Sensor OFF command sent successfully. Existing execution updated.",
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


class EquipmentManualExecutionByEquipmentView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request, equipment_id):

        equipment = get_object_or_404(
            Equipment.objects.select_related("equipment_type"),
            id=equipment_id,
        )

        logs = (
            EquipmentManualExecution.objects.select_related(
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
                EquipmentManualExecution.objects.filter(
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
                EquipmentManualExecution.objects.filter(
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
            EquipmentManualExecution.objects.filter(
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
                EquipmentManualExecution.objects.filter(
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
            EquipmentManualExecution.objects.filter(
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
