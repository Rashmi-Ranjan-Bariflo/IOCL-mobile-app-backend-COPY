from rest_framework import serializers

from .models import (
    WaterQualityParameter,
    WaterQualityReading,
)

# ==========================================================
#              WATER QUALITY PARAMETER
# ==========================================================


class WaterQualityParameterSerializer(serializers.ModelSerializer):

    class Meta:
        model = WaterQualityParameter

        fields = [
            "id",
            "name",
            "code",
            "unit",
            "description",
            "min_value",
            "max_value",
            "is_active",
            "created_at",
            "updated_at",
        ]

        read_only_fields = [
            "id",
            "created_at",
            "updated_at",
        ]

    def validate_name(self, value):

        value = value.strip()

        if not value:
            raise serializers.ValidationError("Parameter name is required.")

        return value

    def validate_code(self, value):

        value = value.strip().upper()

        if not value:
            raise serializers.ValidationError("Parameter code is required.")

        return value

    def validate(self, data):

        min_value = data.get("min_value")
        max_value = data.get("max_value")

        if min_value is not None and max_value is not None and min_value >= max_value:
            raise serializers.ValidationError(
                "Minimum value must be less than maximum value."
            )

        return data


# ==========================================================
#              WATER QUALITY READING
# ==========================================================


class WaterQualityReadingSerializer(serializers.ModelSerializer):

    parameter_name = serializers.CharField(
        source="parameter.name",
        read_only=True,
    )

    parameter_code = serializers.CharField(
        source="parameter.code",
        read_only=True,
    )

    sensor_name = serializers.CharField(
        source="sensor.name",
        read_only=True,
    )

    class Meta:
        model = WaterQualityReading

        fields = [
            "id",
            "parameter",
            "sensor",
            "equipment",
            "cycle_id",
            "parameter_name",
            "parameter_code",
            "sensor_name",
            "value",
            "unit",
            "source",
            "status",
            "recorded_at",
            "remarks",
            "created_at",
            "updated_at",
        ]

        read_only_fields = [
            "id",
            "parameter_name",
            "parameter_code",
            "sensor_name",
            "created_at",
            "updated_at",
        ]

    def validate_value(self, value):

        if value is None:
            raise serializers.ValidationError("Reading value is required.")

        return value

    def validate_unit(self, value):

        value = value.strip()

        if not value:
            raise serializers.ValidationError("Unit is required.")

        return value

    def validate(self, data):

        source = data.get("source", getattr(self.instance, "source", "SENSOR"))

        sensor = data.get("sensor", getattr(self.instance, "sensor", None))

        equipment = data.get("equipment", getattr(self.instance, "equipment", None))
        if equipment:
            request = self.context.get("request")
            if not request or not request.user.is_authenticated:
                raise serializers.ValidationError("Authentication required.")
            if not request.user.is_staff and equipment.user_id != request.user.pk:
                raise serializers.ValidationError("Invalid equipment.")
        if source == "SENSOR":
            if (sensor is None) == (equipment is None):
                raise serializers.ValidationError("Provide either sensor or equipment.")
        elif sensor or equipment:
            raise serializers.ValidationError("Lab and manual readings cannot have a device.")
        return data
