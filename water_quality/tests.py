import json
from types import SimpleNamespace

from django.core.cache import cache
from django.test import TestCase, override_settings
from django.utils import timezone

from alerts.models import Alert
from equipment.models import Equipment, EquipmentType
from mqtt.service import MQTTService
from mqtt.subscriber import MQTTSubscriber
from unittest.mock import patch
from rest_framework.test import APIClient
from sensors.models import Sensor
from treatment_process.models import StageBatchEventLog, TreatmentStage
from users.models import User
from .models import WaterQualityReading


@override_settings(
    CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
)
class SensorTests(TestCase):
    def setUp(self):
        cache.clear()
        user = User.objects.create(email="sensor@example.com")
        stage = TreatmentStage.objects.create(
            name="Sensing",
            user=user,
            controller_id="Controller009",
            stage_type="SENSING",
            sequence=9,
        )
        equipment = Equipment.objects.create(
            user=user,
            name="Analyzer",
            code="controller009_sensor1",
            equipment_type=EquipmentType.objects.create(name="Sensor"),
        )
        stage.equipments.add(equipment)
        self.device = equipment
        self.stage = stage
        self.client = APIClient()
        self.client.force_authenticate(user)
        self.service = MQTTService.__new__(MQTTService)
        self.service.subscriber = MQTTSubscriber(None)
        self.now = timezone.now()
        self.data = dict(
            event="WATER_QUALITY_DATA",
            timestamp=15120,
            valid=True,
            temperature=26.5,
            cod=185.4,
            bod=92.7,
            toc=65.2,
            turbidity=120.5,
        )

    def send(self, kind, data, retain=False):
        payload = {"controller_id": "Controller009", **data}
        self.service._dispatch_device_message(
            SimpleNamespace(
                topic=f"aquapod/test/Controller009/{kind}",
                retain=retain,
                received_at=self.now,
                payload=json.dumps(payload).encode(),
            )
        )

    def test_sample_and_error(self):
        self.send("data", self.data)
        rows = WaterQualityReading.objects.filter(
            equipment=self.device, recorded_at=self.now
        )
        self.assertEqual(rows.count(), 5)
        self.assertEqual(str(rows.get(parameter__code="COD").value), "185.4000")
        key = f"water_quality:controller009:{self.device.pk}:latest"
        self.assertEqual(cache.get(key)["temperature"], 26.5)
        self.send(
            "alert",
            dict(
                event="SENSOR_ERROR",
                reason="MODBUS_RESPONSE_TIMEOUT",
                valid=False,
                error_code=4,
            ),
        )
        self.assertFalse(Sensor.objects.exists())
        self.assertEqual(
            Alert.objects.get(equipment=self.device).message, "MODBUS_RESPONSE_TIMEOUT"
        )
        self.assertIsNone(cache.get(key))

    def test_invalid_messages(self):
        for change in (
            {"valid": False},
            {"cod": None},
            {"bod": True},
            {"controller_id": "other"},
        ):
            self.send("data", {**self.data, **change})
        self.send("data", self.data, retain=True)
        self.assertFalse(WaterQualityReading.objects.exists())

    def test_status(self):
        self.send(
            "status",
            dict(
                event="SYSTEM_STATUS",
                controller_state="READY",
                system_ready=True,
                firmware_version="1.0.0",
                timestamp=5000,
            ),
        )
        self.assertTrue(cache.get("water_quality:controller009:status")["system_ready"])

    def test_ack(self):
        for accepted, status in [(True, "ACCEPTED"), (False, "REJECTED")]:
            self.send(
                "ack",
                dict(
                    asset_id=self.device.code,
                    command="ON",
                    accepted=accepted,
                    status=status,
                    timestamp=15000,
                ),
            )
        self.assertEqual(
            StageBatchEventLog.objects.filter(message_type="ACK").count(), 2
        )

    def test_apis(self):
        pk = self.device.pk
        self.send("data", self.data)
        self.assertEqual(
            self.client.get(f"/water-quality/{pk}/live/").data["data"]["cod"], 185.4
        )
        self.assertEqual(
            self.client.get(f"/water-quality/{pk}/history/").data["count"], 5
        )
        self.send(
            "ack",
            dict(
                asset_id=self.device.code,
                command="ON",
                accepted=False,
                status="REJECTED",
            ),
        )
        status = self.client.get(f"/equipment/{pk}/status/").data["data"]
        self.assertEqual(status["last_ack"]["status"], "REJECTED")
        self.send("alert", dict(event="SENSOR_ERROR", reason="TIMEOUT"))
        status = self.client.get(
            f"/equipment/{pk}/status/?stage_id={self.stage.pk}"
        ).data["data"]
        self.assertTrue(status["fault_active"])
        self.client.force_authenticate(User.objects.create(email="other@example.com"))
        self.assertEqual(
            self.client.get(f"/water-quality/{pk}/history/").status_code, 404
        )
        self.assertEqual(self.client.get("/water-quality/readings/").data["count"], 0)
        self.assertEqual(
            self.client.post(f"/equipment/sensor/{pk}/off/").status_code, 404
        )

    def test_ambiguous_sensor(self):
        other = Equipment.objects.create(
            user=self.device.user,
            name="Other",
            code="other",
            equipment_type=self.device.equipment_type,
        )
        self.stage.equipments.add(other)
        self.send("data", self.data)
        self.assertFalse(WaterQualityReading.objects.exists())
        self.send("data", {**self.data, "asset_id": "other"})
        self.assertEqual(other.water_quality_readings.count(), 5)

    @patch("water_quality.device_api.publish_mqtt_command", return_value=1)
    def test_commands(self, publish):
        pk = self.device.pk
        url = f"/equipment/sensor/{pk}/on/"
        response = self.client.post(url)
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.data["code"], "STATUS_UNAVAILABLE")
        self.send("status", dict(event="SYSTEM_STATUS", controller_state="BUSY", system_ready=False))
        response = self.client.post(url)
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.data["code"], "CONTROLLER_NOT_READY")
        self.assertEqual(
            self.client.post(
                f"/equipment/sensor/{pk}/off/", {"equipment_id": pk + 1}
            ).status_code,
            400,
        )
        publish.assert_not_called()
        self.send(
            "status",
            dict(event="SYSTEM_STATUS", controller_state="READY", system_ready=True),
        )
        for command in ["on", "off"]:
            result = self.client.post(
                f"/equipment/sensor/{pk}/{command}/", {"stage_id": self.stage.pk}
            )
            self.assertEqual(result.status_code, 202)
            self.assertEqual(
                publish.call_args.kwargs["topic"],
                "aquapod/test/Controller009/asset/set",
            )
            self.assertEqual(
                json.loads(publish.call_args.kwargs["payload"])["command"],
                command.upper(),
            )

    def test_stage_configuration(self):
        self.stage.equipments.clear()
        config = self.stage.equipment_configurations.create(equipment=self.device)
        self.send("data", self.data)
        self.assertEqual(self.device.water_quality_readings.count(), 5)
        config.is_active = False
        config.save()
        self.stage.equipments.add(self.device)
        self.send("data", self.data)
        self.assertEqual(self.device.water_quality_readings.count(), 5)

    @patch("water_quality.device_api.publish_mqtt_command", return_value=1)
    def test_water_quality_sensor_type(self, publish):
        self.device.equipment_type.name = "Water Quality Sensor"
        self.device.equipment_type.save()
        self.send("status", dict(event="SYSTEM_STATUS", controller_state="READY", system_ready=True))
        response = self.client.post(
            f"/equipment/sensor/{self.device.pk}/on/", {"stage_id": self.stage.pk},
        )
        self.assertEqual(response.status_code, 202)
        publish.assert_called_once()
        self.send("ack", dict(asset_id=self.device.code, command="ON", accepted=True, status="ACCEPTED"))
        self.assertTrue(StageBatchEventLog.objects.filter(equipment=self.device, message_type="ACK").exists())
        self.send("data", self.data)
        self.assertEqual(self.device.water_quality_readings.count(), 5)
