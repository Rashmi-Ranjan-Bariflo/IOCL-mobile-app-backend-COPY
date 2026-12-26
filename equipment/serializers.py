
from rest_framework import serializers

from .models import (
    Equipment,
    EquipmentType,
    EquipmentManualExecution,
)

from treatment_process.models import TreatmentStage


# ==========================================================
#                  EQUIPMENT TYPE SERIALIZER
# ==========================================================
class EquipmentTypeSerializer(serializers.ModelSerializer):

    class Meta:
        model = EquipmentType

        fields = [
            "id",
            "name",
            "description",
            "is_active",
        ]

        read_only_fields = [
            "id",
        ]

    def validate_name(self, value):

        value = value.strip()

        if not value:
            raise serializers.ValidationError(
                "Equipment type name is required."
            )

        return value


# ==========================================================
#                     EQUIPMENT SERIALIZER
# ==========================================================
class EquipmentSerializer(serializers.ModelSerializer):

    equipment_type = EquipmentTypeSerializer(
        read_only=True
    )

    equipment_type_id = serializers.PrimaryKeyRelatedField(
        queryset=EquipmentType.objects.all(),
        source="equipment_type",
        write_only=True,
    )

    class Meta:
        model = Equipment

        fields = [
            "id",
            "name",
            "code",
            "equipment_type",
            "equipment_type_id",
            "description",
            "location",
            "manufacturer",
            "model_number",
            "serial_number",
            "start_time",
            "end_time",
            "duration_seconds",
            "is_active",
            "created_at",
            "updated_at",
        ]

        read_only_fields = [
            "id",
            "created_at",
            "updated_at",
            "duration_seconds",
        ]

    # ------------------------------------------------------
    # VALIDATE EQUIPMENT NAME
    # ------------------------------------------------------
    def validate_name(self, value):

        value = value.strip()

        if not value:
            raise serializers.ValidationError(
                "Equipment name is required."
            )

        return value

    # ------------------------------------------------------
    # VALIDATE EQUIPMENT CODE
    # ------------------------------------------------------
    def validate_code(self, value):

        value = value.strip()

        if not value:
            raise serializers.ValidationError(
                "Equipment code is required."
            )

        queryset = Equipment.objects.filter(
            code__iexact=value
        )

        if self.instance:
            queryset = queryset.exclude(
                pk=self.instance.pk
            )

        if queryset.exists():
            raise serializers.ValidationError(
                "Equipment code already exists."
            )

        return value


# ==========================================================
#                EQUIPMENT ON / OFF SERIALIZER
# ==========================================================
class EquipmentOnOffSerializer(serializers.Serializer):

    stage_id = serializers.IntegerField(
        required=False,
        allow_null=True,
        min_value=1,
    )

    process_id = serializers.IntegerField(
        required=False,
        allow_null=True,
        min_value=1,
    )

    confirm_without_valve = serializers.BooleanField(
        required=False,
        default=False,
    )

    # ------------------------------------------------------
    # VALIDATE TREATMENT STAGE
    # ------------------------------------------------------
    def validate_stage_id(self, value):

        if value is None:
            return value

        stage = TreatmentStage.objects.filter(
            id=value
        ).first()

        if stage is None:
            raise serializers.ValidationError(
                "Treatment stage does not exist."
            )

        return value


# ==========================================================
#            EQUIPMENT MANUAL EXECUTION SERIALIZER
# ==========================================================
class EquipmentManualExecutionSerializer(
    serializers.ModelSerializer
):

    equipment_name = serializers.CharField(
        source="equipment.name",
        read_only=True,
    )

    equipment_code = serializers.CharField(
        source="equipment.code",
        read_only=True,
    )

    stage_name = serializers.CharField(
        source="stage.name",
        read_only=True,
        allow_null=True,
    )

    performed_by_name = serializers.SerializerMethodField()

    class Meta:
        model = EquipmentManualExecution

        fields = [
            "id",
            "equipment",
            "equipment_name",
            "equipment_code",
            "stage",
            "stage_name",
            "action",
            "started_at",
            "ended_at",
            "duration_seconds",
            "performed_by",
            "performed_by_name",
            "created_at",
        ]

        read_only_fields = [
            "id",
            "duration_seconds",
            "created_at",
        ]

    # ------------------------------------------------------
    # GET PERFORMED BY NAME
    # ------------------------------------------------------
    def get_performed_by_name(self, obj):

        user = obj.performed_by

        if not user:
            return None

        return (
            getattr(user, "full_name", None)
            or getattr(user, "name", None)
            or getattr(user, "username", None)
            or getattr(user, "email", None)
            or str(user.pk)
        )
# ==========================================================
#                    MOTOR ON SERIALIZER
# ==========================================================

class MotorOnSerializer(serializers.Serializer):
    stage_id = serializers.IntegerField()
    equipment_id = serializers.IntegerField()
    voltage = serializers.FloatField(min_value=0.1)
    duration_sec = serializers.IntegerField(min_value=1)


class StepperMotorOnSerializer(EquipmentOnOffSerializer):
    """Validate stage_id and optional step delay_us (microseconds) for stepper ON."""

    delay_us = serializers.IntegerField(
        required=False,
        default=938,
        min_value=1,
    )

class EquipmentStageIdSerializer(serializers.Serializer):
    stage_id = serializers.IntegerField(min_value=1, max_value=2**63 - 1)
