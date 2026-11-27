from rest_framework import serializers

from .models import (
    SensorType,
    Sensor,
    SensorReading,
)


# ==========================================================
#                    SENSOR TYPE SERIALIZER
# ==========================================================
class SensorTypeSerializer(serializers.ModelSerializer):

    class Meta:
        model = SensorType

        fields = [
            "id",
            "name",
            "code",
            "description",
            "default_unit",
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
            raise serializers.ValidationError("Sensor type name is required.")

        return value

    def validate_code(self, value):
        value = value.strip().upper()

        if not value:
            raise serializers.ValidationError("Sensor type code is required.")

        return value

    def validate_default_unit(self, value):
        return value.strip() if value else value


# ==========================================================
#                       SENSOR SERIALIZER
# ==========================================================
class SensorSerializer(serializers.ModelSerializer):

    sensor_type_name = serializers.CharField(
        source="sensor_type.name",
        read_only=True,
    )

    equipment_name = serializers.CharField(
        source="equipment.name",
        read_only=True,
    )

    equipment_code = serializers.CharField(
        source="equipment.code",
        read_only=True,
    )

    controller_name = serializers.CharField(
        source="controller.name",
        read_only=True,
    )

    controller_code = serializers.CharField(
        source="controller.code",
        read_only=True,
    )

    class Meta:
        model = Sensor

        fields = [
            "id",
            "name",
            "code",
            "sensor_type",
            "sensor_type_name",
            "equipment",
            "equipment_name",
            "equipment_code",
            "controller",
            "controller_name",
            "controller_code",
            "unit",
            "min_value",
            "max_value",
            "mqtt_topic",
            "status",
            "is_active",
            "last_reading_at",
            "last_calibrated_at",
            "next_calibration_at",
            "created_at",
            "updated_at",
        ]

        read_only_fields = [
            "id",
            "sensor_type_name",
            "equipment_name",
            "equipment_code",
            "controller_name",
            "controller_code",
            "last_reading_at",
            "created_at",
            "updated_at",
        ]

    def validate_name(self, value):
        value = value.strip()

        if not value:
            raise serializers.ValidationError("Sensor name is required.")

        return value

    def validate_code(self, value):
        value = value.strip().upper()

        if not value:
            raise serializers.ValidationError("Sensor code is required.")

        return value

    def validate_mqtt_topic(self, value):
        return value.strip() if value else value

    def validate(self, attrs):

        min_value = attrs.get(
            "min_value",
            getattr(self.instance, "min_value", None) if self.instance else None,
        )

        max_value = attrs.get(
            "max_value",
            getattr(self.instance, "max_value", None) if self.instance else None,
        )

        if min_value is not None and max_value is not None and min_value >= max_value:
            raise serializers.ValidationError(
                {"max_value": ("Maximum value must be greater than minimum value.")}
            )

        return attrs


# ==========================================================
#                  SENSOR READING SERIALIZER
# ==========================================================
class SensorReadingSerializer(serializers.ModelSerializer):

    sensor_name = serializers.CharField(
        source="sensor.name",
        read_only=True,
    )

    sensor_code = serializers.CharField(
        source="sensor.code",
        read_only=True,
    )

    equipment_name = serializers.CharField(
        source="sensor.equipment.name",
        read_only=True,
    )

    class Meta:
        model = SensorReading

        fields = [
            "id",
            "sensor",
            "sensor_name",
            "sensor_code",
            "equipment_name",
            "value",
            "unit",
            "status",
            "recorded_at",
            "source",
            "raw_value",
            "created_at",
        ]

        read_only_fields = [
            "id",
            "sensor_name",
            "sensor_code",
            "equipment_name",
            "status",
            "created_at",
        ]

    def validate_source(self, value):

        value = value.strip().upper()

        allowed_sources = [
            "MANUAL",
            "MQTT",
            "API",
        ]

        if value not in allowed_sources:
            raise serializers.ValidationError("Source must be MANUAL, MQTT or API.")

        return value

    def validate(self, attrs):

        sensor = attrs.get(
            "sensor",
            self.instance.sensor if self.instance else None,
        )

        value = attrs.get(
            "value",
            self.instance.value if self.instance else None,
        )

        if sensor and value is not None:

            if sensor.min_value is not None and value < sensor.min_value:
                attrs["status"] = "LOW"

            elif sensor.max_value is not None and value > sensor.max_value:
                attrs["status"] = "HIGH"

            else:
                attrs["status"] = "NORMAL"

        if sensor and not attrs.get("unit"):
            attrs["unit"] = sensor.unit

        return attrs
