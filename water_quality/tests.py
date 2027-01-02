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

    def heartbeat(self, **fields):
        data = {"Heartbeat": "ALIVE", "system_ready": True, "fault_active": False}
        with patch("mqtt.service.redis_bus.client"):
            self.send("heartbeat", {**data, **fields})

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
        self.assertEqual(response.data["code"], "HEARTBEAT_UNAVAILABLE")
        self.heartbeat(system_ready=False)
        response = self.client.post(url)
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.data["code"], "CONTROLLER_NOT_READY")
        self.assertEqual(
            self.client.post(
                url, {"equipment_id": pk + 1}
            ).status_code,
            400,
        )
        publish.assert_not_called()
        self.stage.equipment_configurations.create(equipment=self.device, enabled=True)
        self.heartbeat()
        self.assertEqual(self.client.post(f"/equipment/sensor/{pk}/off/").status_code, 404)
        publish.assert_not_called()
        result = self.client.post(url, {"stage_id": self.stage.pk})
        self.assertEqual(result.status_code, 202)
        self.assertEqual(publish.call_args.kwargs["topic"], "aquapod/test/Controller009/asset/set")
        self.assertEqual(json.loads(publish.call_args.kwargs["payload"])["command"], "ON")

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
        self.heartbeat()
        self.stage.equipment_configurations.create(equipment=self.device, enabled=True)
        response = self.client.post(
            f"/equipment/sensor/{self.device.pk}/on/", {"stage_id": self.stage.pk},
        )
        self.assertEqual(response.status_code, 202)
        publish.assert_called_once()
        self.send("ack", dict(asset_id=self.device.code, command="ON", accepted=True, status="ACCEPTED"))
        self.assertTrue(StageBatchEventLog.objects.filter(equipment=self.device, message_type="ACK").exists())
        self.send("data", self.data)
        self.assertEqual(self.device.water_quality_readings.count(), 5)

    @patch("equipment.views.publish_mqtt_command", return_value=1)
    @patch("equipment.views._read_controller_heartbeat", return_value="ALIVE")
    @patch("equipment.views._BasePumpStyleOnView._wait_for_physical_start",
           side_effect=lambda **kw: (None, kw["config"]))
    def test_sensing_stage_routes(self, start, heartbeat, publish):
        def acknowledge(topic, payload, qos):
            command = json.loads(payload)
            key = f"mqtt_ack:controller009:{command['command']}:{command['asset_id'].lower()}"
            now = timezone.now()
            cache.set(key, {
                **command, "topic": "aquapod/test/Controller009/ack",
                "stage_id": self.stage.pk, "controller_id": "Controller009",
                "accepted": True, "status": "ACCEPTED",
                "received_at": now.isoformat(), "received_timestamp": now.timestamp(),
            })
            return 1

        publish.side_effect = acknowledge
        from .telemetry import SENSING_ASSETS

        self.heartbeat()
        pump_type = EquipmentType.objects.create(name="Pump")
        for asset, code in SENSING_ASSETS.items():
            device = Equipment.objects.create(
                name=asset, code=code, user=self.stage.user,
                equipment_type=pump_type if asset.endswith("pump") else self.device.equipment_type,
            )
            self.stage.equipments.add(device)
            for action in ("enable", "on", "off", "disable"):
                with self.subTest(asset=asset, action=action):
                    publish.reset_mock()
                    response = self.client.post(
                        f"/equipment/sensing/{asset}/{device.pk}/{action}/",
                        {"stage_id": self.stage.pk},
                    )
                    if action == "off" or (asset == "level-sensor" and action == "on"):
                        self.assertEqual(response.status_code, 404)
                        publish.assert_not_called()
                        continue
                    expected = 200 if action == "enable" else 202
                    self.assertEqual(response.status_code, expected, response.data)
                    if action == "enable":
                        self.assertTrue(response.data["data"]["enabled"])
                        self.assertEqual(response.data["data"]["ack_status"], "ACCEPTED")
                    elif action == "disable":
                        self.assertEqual(response.data["status"], "submitted")
                        self.assertEqual(response.data["payload"]["asset_id"], code)
                    else:
                        data = response.data["data"]
                        self.assertEqual(data["command_status"], "ACKNOWLEDGED")
                        self.assertEqual(data["action"], action.upper())
                        self.assertFalse(data["physical_state_confirmed"])
                    publish.assert_called_once()
                    args = publish.call_args.kwargs
                    self.assertEqual(args["topic"], "aquapod/test/Controller009/asset/set")
                    self.assertEqual(json.loads(args["payload"]), {
                        "asset_id": code, "command": action.upper(),
                    })
            self.send("ack", dict(asset_id=code, command="ENABLE", accepted=True, status="ACCEPTED"))
            self.assertTrue(StageBatchEventLog.objects.filter(equipment=device, message_type="ACK").exists())

    @patch("equipment.views.publish_mqtt_command", return_value=1)
    def test_sensing_stage_guards(self, publish):
        self.device.code = "Controller009_Water_Quality_Check_Sensor1"
        self.device.save()
        url = f"/equipment/sensing/water-quality-sensor/{self.device.pk}/"
        self.assertEqual(self.client.post(url + "on/").status_code, 409)
        self.assertEqual(self.client.post(url + "enable/", {"stage_id": 999}).status_code, 404)
        wrong = url.replace("water-quality-sensor", "outlet-pump")
        self.assertEqual(self.client.post(wrong + "enable/").status_code, 404)
        self.client.force_authenticate(User.objects.create(email="unauthorized@example.com"))
        self.assertEqual(self.client.post(url + "enable/").status_code, 404)
        publish.assert_not_called()

    def test_level_sensor_does_not_receive_quality_data(self):
        level = Equipment.objects.create(
            user=self.stage.user, name="Level", code="Controller009_Level_Sensor1",
            equipment_type=self.device.equipment_type,
        )
        self.stage.equipments.add(level)
        self.send("data", self.data)
        self.assertEqual(self.device.water_quality_readings.count(), 5)
        self.assertFalse(level.water_quality_readings.exists())

    @patch("equipment.views.publish_mqtt_command")
    def test_enable_reports_unresolved_sensor_error(self, publish):
        self.device.code = "Controller009_Water_Quality_Check_Sensor1"
        self.device.save()
        self.send("alert", dict(event="SENSOR_ERROR", reason="MODBUS_RESPONSE_TIMEOUT"))
        response = self.client.post(
            f"/equipment/sensing/water-quality-sensor/{self.device.pk}/enable/",
            {"stage_id": self.stage.pk},
        )
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.data["alert_id"], Alert.objects.get().pk)
        self.assertEqual(response.data["reason"], "MODBUS_RESPONSE_TIMEOUT")
        publish.assert_not_called()

    @patch("equipment.views._read_controller_heartbeat", return_value="ALIVE")
    @patch("equipment.views.publish_mqtt_command", return_value=1)
    @patch("equipment.views._BaseSingleCommandAckView._wait_for_sensor_ack")
    def test_sensing_enable_rejected_or_missing_ack(self, wait, publish, heartbeat):
        self.device.code = "Controller009_Water_Quality_Check_Sensor1"
        self.device.save()
        url = f"/equipment/sensing/water-quality-sensor/{self.device.pk}/enable/"
        wait.return_value = {"accepted": False, "status": "REJECTED", "reason": "INVALID_COMMAND"}
        rejected = self.client.post(url)
        self.assertEqual(rejected.status_code, 409)
        self.assertFalse(rejected.data["success"])
        self.assertEqual(rejected.data["data"]["command_status"], "REJECTED")
        self.assertEqual(rejected.data["data"]["reason"], "INVALID_COMMAND")
        wait.return_value = None
        timeout = self.client.post(url)
        self.assertEqual(timeout.status_code, 504)
        self.assertEqual(timeout.data["data"]["error_code"], "ENABLE_ACK_TIMEOUT")
        self.assertFalse(timeout.data["data"]["command_acknowledged"])

    @patch("equipment.views.publish_mqtt_command")
    def test_sensing_on_requires_fresh_safe_heartbeat_and_enabled_config(self, publish):
        from datetime import timedelta

        self.device.code = "Controller009_Water_Quality_Check_Sensor1"
        self.device.save()
        url = f"/equipment/sensing/water-quality-sensor/{self.device.pk}/on/"
        self.send("status", dict(event="SYSTEM_STATUS", controller_state="READY", system_ready=True))
        self.send("heartbeat", dict(Heartbeat="ALIVE", system_ready=True, fault_active=False), retain=True)
        self.assertEqual(self.client.post(url).data["code"], "HEARTBEAT_UNAVAILABLE")
        self.heartbeat()
        self.assertEqual(self.client.post(url).data["detail"], "Enable the equipment first.")
        config = self.stage.equipment_configurations.create(equipment=self.device, enabled=False)
        self.assertEqual(self.client.post(url).data["detail"], "Enable the equipment first.")
        config.enabled = True
        config.save()
        for flags in [
            {"Heartbeat": "FAULT"}, {"fault_active": True}, {"system_ready": False},
            {"system_ready": None}, {"fault_active": None}, {"fault_active": "false"},
        ]:
            with self.subTest(flags=flags):
                self.heartbeat(**flags)
                result = self.client.post(url)
                self.assertEqual(result.status_code, 409)
                self.assertEqual(result.data["code"], "CONTROLLER_NOT_READY")
        self.now -= timedelta(seconds=16)
        self.heartbeat()
        self.assertEqual(self.client.post(url).data["code"], "HEARTBEAT_UNAVAILABLE")
        publish.assert_not_called()

    @patch("equipment.views._read_controller_heartbeat", return_value="ALIVE")
    @patch("equipment.views.publish_mqtt_command", return_value=1)
    @patch("equipment.views._BaseSingleCommandAckView._wait_for_sensor_ack")
    def test_newer_disabled_telemetry_overrides_cached_enable(self, wait, publish, heartbeat):
        from equipment.views import _asset_enabled_cache_key

        self.device.code = "Controller009_Water_Quality_Check_Sensor1"
        self.device.save()
        config = self.stage.equipment_configurations.create(
            equipment=self.device, enabled=False, enabled_at=self.now, enabled_source="telemetry"
        )
        key = _asset_enabled_cache_key(self.stage.controller_id, self.device.code)
        cache.set(key, True, timeout=3600)
        self.heartbeat()
        url = f"/equipment/sensing/water-quality-sensor/{self.device.pk}/"
        blocked = self.client.post(url + "on/")
        self.assertEqual(blocked.status_code, 409)
        publish.assert_not_called()

        wait.return_value = {
            "accepted": True, "status": "ACCEPTED", "received_at": timezone.now().isoformat()
        }
        enabled = self.client.post(url + "enable/")
        self.assertEqual(enabled.status_code, 200, enabled.data)
        config.refresh_from_db()
        self.assertTrue(config.enabled)
        cache.delete(key)
        duplicate = self.client.post(url + "enable/")
        self.assertEqual(duplicate.status_code, 400)
        publish.assert_called_once()

    @patch("equipment.views.publish_mqtt_command")
    def test_controller009_cannot_use_generic_pump_off(self, publish):
        pump = Equipment.objects.create(
            user=self.stage.user, name="Outlet", code="Controller009_OutLet_Pump1",
            equipment_type=EquipmentType.objects.create(name="Pump"),
        )
        self.stage.equipments.add(pump)
        result = self.client.post(f"/equipment/pump/{pump.pk}/off/", {"stage_id": self.stage.pk})
        self.assertEqual(result.status_code, 404)
        publish.assert_not_called()

    @patch("equipment.views.publish_mqtt_command")
    def test_inactive_inlet_pump_configuration(self, publish):
        pump = Equipment.objects.create(
            user=self.stage.user, name="Inlet", code="Controller009_Waste_Water_InLet_Pump1",
            equipment_type=EquipmentType.objects.create(name="Inlet Pump"),
        )
        self.stage.equipments.add(pump)
        config = self.stage.equipment_configurations.create(
            equipment=pump, is_active=False, status="INACTIVE",
        )
        url = f"/equipment/sensing/waste-water-inlet-pump/{pump.pk}/enable/"
        response = self.client.post(url, {"stage_id": self.stage.pk})
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.data["code"], "INACTIVE_STAGE_EQUIPMENT")
        self.assertEqual(response.data["config_id"], config.pk)
        self.client.force_authenticate(User.objects.create(email="otherpump@example.com"))
        self.assertEqual(self.client.post(url, {"stage_id": self.stage.pk}).status_code, 404)
        publish.assert_not_called()

    @patch("equipment.views._read_controller_heartbeat", return_value="ALIVE")
    @patch("equipment.views.sensing_command_response")
    def test_sensing_reactivates_eligible_config_before_enable_and_on(self, submit, heartbeat):
        from rest_framework.response import Response

        submit.return_value = Response({"success": True})
        self.device.code = "Controller009_Water_Quality_Check_Sensor1"
        self.device.save()
        self.heartbeat()
        config = self.stage.equipment_configurations.create(equipment=self.device, enabled=True)
        for command in ["enable", "on"]:
            config.status = "INACTIVE"
            config.save(update_fields=["status"])
            url = f"/equipment/sensing/water-quality-sensor/{self.device.pk}/{command}/"
            self.assertEqual(self.client.post(url).status_code, 200)
            config.refresh_from_db()
            self.assertEqual(config.status, "ACTIVE")
            self.assertTrue(config.is_active)
        self.assertEqual(submit.call_count, 2)

    @patch("equipment.views._read_controller_heartbeat")
    @patch("equipment.views.sensing_command_response")
    def test_sensing_does_not_override_protected_status(self, submit, heartbeat):
        self.device.code = "Controller009_Water_Quality_Check_Sensor1"
        self.device.save()
        config = self.stage.equipment_configurations.create(equipment=self.device)
        url = f"/equipment/sensing/water-quality-sensor/{self.device.pk}/enable/"
        for state, signal in [
            ("FAULT", "ALIVE"), ("MAINTENANCE", "ALIVE"),
            ("INACTIVE", None), ("INACTIVE", "FAULT"),
        ]:
            heartbeat.return_value = signal
            config.status = state
            config.save(update_fields=["status"])
            self.assertEqual(self.client.post(url).status_code, 409)
            config.refresh_from_db()
            self.assertEqual(config.status, state)
        submit.assert_not_called()

    def test_sensing_status_reports_stored_state_independently_of_heartbeat(self):
        pump = Equipment.objects.create(
            user=self.stage.user, name="Inlet", code="Controller009_Waste_Water_InLet_Pump1",
            equipment_type=EquipmentType.objects.create(name="Inlet Pump"),
        )
        self.stage.equipments.add(pump)
        self.heartbeat()
        for device in (pump, self.device):
            url = f"/equipment/{device.pk}/status/?stage_id={self.stage.pk}"
            self.assertIsNone(self.client.get(url).data["data"]["current_state"])
            config = self.stage.equipment_configurations.create(equipment=device, current_state="ON")
            for state in ("ON", "OFF"):
                config.current_state = state
                config.save(update_fields=["current_state"])
                data = self.client.get(url).data["data"]
                self.assertEqual(data["current_state"], state)
                self.assertEqual(data["configuration_status"], "ACTIVE")

    def test_timed_completion_turns_pump_and_sensor_off(self):
        from datetime import timedelta
        from equipment.models import EquipmentManualExecution

        self.device.code = "Controller009_Water_Quality_Check_Sensor1"
        self.device.save()
        pump = Equipment.objects.create(
            user=self.stage.user, name="Inlet", code="Controller009_Waste_Water_InLet_Pump1",
            equipment_type=EquipmentType.objects.create(name="Inlet Pump"),
        )
        self.stage.equipments.add(pump)
        for device, event in [(pump, "PUMP_COMPLETED"), (self.device, "SENSOR_COMPLETED")]:
            config = self.stage.equipment_configurations.create(
                equipment=device, current_state="ON", enabled=True,
            )
            run = EquipmentManualExecution.objects.create(
                equipment=device, stage=self.stage, action="ON", performed_by=self.stage.user,
                started_at=self.now - timedelta(seconds=30),
            )
            data = dict(asset_id=device.code, timestamp=2398473, event=event,
                        enabled=True, state="IDLE", reason="TIME_COMPLETED",
                        total_running_time_sec=30, total_running_time_ms=30000)
            self.send("completion", dict(data, state="RUNNING"))
            config.refresh_from_db()
            self.assertEqual(config.current_state, "ON")
            self.send("completion", data)
            config.refresh_from_db()
            run.refresh_from_db()
            self.assertEqual(config.current_state, "OFF")
            self.assertTrue(config.enabled)
            self.assertEqual(run.ended_at, self.now)
            self.assertEqual(run.duration_seconds, 30)
            self.assertEqual(run.action, "OFF")
            config.current_state = "ON"
            config.save()
            self.send("completion", data)
            config.refresh_from_db()
            self.assertEqual(config.current_state, "ON")
            self.send("ack", dict(asset_id=device.code, command="ON", accepted=True,
                                  status="ACCEPTED", timestamp=2400000))
            self.send("completion", dict(data, timestamp=2398500))
            config.refresh_from_db()
            self.assertEqual(config.current_state, "ON")

    def test_controller009_ack_to_completion_cycle(self):
        from datetime import timedelta
        from .telemetry import SENSING_ASSETS

        pump_type = EquipmentType.objects.create(name="Pump")
        for asset, code in SENSING_ASSETS.items():
            device = Equipment.objects.create(
                user=self.stage.user, name=asset, code=code,
                equipment_type=pump_type if asset.endswith("pump") else self.device.equipment_type,
            )
            self.stage.equipments.add(device)
            config = self.stage.equipment_configurations.create(equipment=device, enabled=True)
            ack = dict(asset_id=code, command="ON", accepted=True, status="ACCEPTED", timestamp=2368473)
            self.send("ack", dict(ack, accepted=False, status="REJECTED"))
            config.refresh_from_db()
            self.assertEqual(config.current_state, "OFF")
            self.send("ack", ack)
            config.refresh_from_db()
            if asset == "level-sensor":
                self.assertEqual(config.current_state, "OFF")
                continue
            self.assertEqual(config.current_state, "ON")
            self.assertEqual(config.start_time, timezone.localtime(self.now).time())
            self.assertIsNone(config.end_time)
            self.now += timedelta(seconds=1)
            self.send("ack", ack)
            start_time = config.start_time
            config.refresh_from_db()
            self.assertEqual(config.start_time, start_time)
            self.now += timedelta(seconds=29)
            self.send("completion", dict(
                asset_id=code, timestamp=2398473, state="IDLE", enabled=True,
                event="PUMP_COMPLETED" if asset.endswith("pump") else "SENSOR_COMPLETED",
                reason="TIME_COMPLETED", total_running_time_sec=30, total_running_time_ms=30000,
            ))
            config.refresh_from_db()
            self.assertEqual(config.current_state, "OFF")
            self.assertEqual(config.end_time, timezone.localtime(self.now).time())
            self.assertTrue(config.enabled)
            self.now += timedelta(seconds=1)
            self.send("ack", ack)
            config.refresh_from_db()
            self.assertEqual(config.current_state, "OFF")
            self.send("ack", dict(ack, timestamp=2400000))
            config.refresh_from_db()
            self.assertEqual(config.current_state, "ON")
            self.assertIsNone(config.end_time)

    def test_readings_for_one_on_command(self):
        from datetime import timedelta

        url = f"/water-quality/{self.device.pk}/run-readings/"
        self.assertEqual(self.client.get(url).status_code, 404)
        base = self.now - timedelta(minutes=5)

        def event(seconds, kind, name, payload):
            row = StageBatchEventLog.objects.create(
                stage=self.stage, equipment=self.device, controller_id="Controller009",
                message_type=kind, event=name, parsed_payload=payload,
                reason="COMMAND_ACK_TIMING" if kind == "ACK" else "DEVICE_REPORTED_IDLE",
            )
            StageBatchEventLog.objects.filter(pk=row.pk).update(received_at=base + timedelta(seconds=seconds))

        for start in [0, 60, 120]:
            event(start, "ACK", "BACKEND_COMMAND_TIMING_ON", {
                "request_id": str(start),
                "ack_received_at": (base + timedelta(seconds=start)).isoformat(),
            })
        event(30, "COMPLETION", "SENSOR_COMPLETED", {"state": "IDLE", "reason": "TIME_COMPLETED"})
        for second in [-1, 0, 5, 31, 62, 120]:
            self.now = base + timedelta(seconds=second)
            self.send("data", {**self.data, "cod": second})

        first = self.client.get(url, {"request_id": "0"}).data["data"]
        self.assertEqual([sample["cod"] for sample in first["readings"]], [0, 5])
        self.assertEqual(first["count"], 2)
        self.assertEqual(first["total_readings"], 2)
        self.assertEqual(first["status"], "COMPLETED")
        self.assertEqual(first["duration_seconds"], 30)
        self.assertEqual(first["reading_interval_seconds"], 5)
        self.assertEqual(first["average"]["cod"], 2.5)
        self.assertEqual(first["average"]["temperature"], 26.5)
        self.assertEqual(first["readings"][0]["temperature"], 26.5)
        self.assertEqual(first["ended_at"], base + timedelta(seconds=30))
        second = self.client.get(url, {"request_id": "60"}).data["data"]
        self.assertEqual(second["count"], 1)
        self.assertEqual(second["status"], "INCOMPLETE")
        self.assertIsNone(second["duration_seconds"])
        self.assertIsNone(second["reading_interval_seconds"])
        self.stage.equipment_configurations.create(equipment=self.device, current_state="ON")
        latest = self.client.get(url).data["data"]
        self.assertEqual(latest["request_id"], "120")
        self.assertEqual(latest["count"], 1)
        self.assertIsNone(latest["ended_at"])
        self.assertEqual(latest["status"], "RUNNING")
        self.assertEqual(latest["average"]["cod"], 120)
        event(200, "ACK", "BACKEND_COMMAND_TIMING_ON", {
            "request_id": "empty", "ack_received_at": (base + timedelta(seconds=200)).isoformat(),
        })
        empty = self.client.get(url).data["data"]
        self.assertEqual(empty["total_readings"], 0)
        self.assertTrue(all(value is None for value in empty["average"].values()))
        self.assertEqual(self.client.get(url, {"request_id": "missing"}).status_code, 404)
        self.client.force_authenticate(User.objects.create(email="other-run@example.com"))
        self.assertEqual(self.client.get(url).status_code, 404)

    def test_cycle_membership_and_apis(self):
        from datetime import timedelta

        self.device.code = "Controller009_Water_Quality_Check_Sensor1"
        self.device.save()
        self.stage.equipment_configurations.create(equipment=self.device, enabled=True)
        base = f"/water-quality/{self.device.pk}/"
        cycles = self.device.water_quality_cycles
        self.assertEqual(self.client.get(base + "cycles/latest/").status_code, 404)
        ack = dict(asset_id=self.device.code, command="ON", timestamp=1000, status="ACCEPTED",
                   accepted=True, request_id="first")
        self.send("ack", dict(ack, accepted=False, status="REJECTED"))
        self.assertFalse(cycles.exists())
        self.send("ack", ack)
        self.send("ack", ack)
        cycle = cycles.get()
        self.assertEqual(cycle.status, "RUNNING")
        for i in range(12):
            self.now += timedelta(seconds=5)
            packet = dict(self.data, timestamp=6000 + 5000 * i, cod=i)
            self.send("data", packet)
            self.send("data", packet)
        self.assertEqual(cycle.readings.count(), 60)
        self.now += timedelta(milliseconds=100)
        done = dict(asset_id=self.device.code, timestamp=61100, event="SENSOR_COMPLETED",
                    state="IDLE", reason="TIME_COMPLETED", total_running_time_sec=60)
        self.send("completion", done)
        self.send("completion", done)
        self.send("data", dict(self.data, timestamp=62000))
        cycle.refresh_from_db()
        self.assertEqual(cycle.status, "COMPLETED")
        self.assertEqual(cycle.readings.count(), 60)
        for route in ["cycles/latest/", f"cycles/{cycle.pk}/", f"cycles/{cycle.pk}/readings/", "run-readings/"]:
            summary = self.client.get(base + route).data["data"]
            self.assertEqual(summary["cycle_id"], cycle.pk)
            self.assertEqual(summary["total_readings"], 12)
            self.assertEqual(summary["average"]["cod"], 5.5)
        self.now += timedelta(seconds=1)
        self.send("ack", dict(ack, timestamp=63000, request_id=None))
        latest = self.client.get(base + "run-readings/").data["data"]
        self.assertNotEqual(latest["cycle_id"], cycle.pk)
        self.assertEqual(latest["count"], 0)
        self.assertIsNone(latest["request_id"])
        self.assertEqual(self.client.get(base + "run-readings/?request_id=first").data["data"]["count"], 12)
        self.assertEqual(self.client.get(base + "cycles/").data["count"], 2)
        self.client.force_authenticate(User.objects.create(email="outsider@example.com"))
        self.assertEqual(self.client.get(base + f"cycles/{cycle.pk}/").status_code, 404)

    def test_cycle_backfill_without_timing_record(self):
        from datetime import timedelta
        from importlib import import_module
        from django.apps import apps
        from django.db import connection

        self.device.code = "Controller009_Water_Quality_Check_Sensor1"
        self.device.save()
        base = timezone.now() - timedelta(minutes=2)
        for second in [0, 5, 10, 65]:
            self.now = base + timedelta(seconds=second)
            self.send("data", dict(self.data, timestamp=None))
        for t, kind, payload in [
            (1, "ACK", {"command": "ON", "accepted": True, "timestamp": 100}),
            (2, "ACK", {"command": "ON", "accepted": True, "timestamp": 100}),
            (61, "COMPLETION", {"state": "IDLE", "reason": "TIME_COMPLETED", "timestamp": 60100}),
        ]:
            row = StageBatchEventLog.objects.create(
                stage=self.stage, equipment=self.device, controller_id="Controller009",
                device_id=self.device.code, message_type=kind, parsed_payload=payload,
                event="ON" if kind == "ACK" else "SENSOR_COMPLETED",
            )
            StageBatchEventLog.objects.filter(pk=row.pk).update(received_at=base + timedelta(seconds=t))
        migration = import_module("water_quality.migrations.0004_backfill_sensor_cycles")
        migration.backfill(apps, SimpleNamespace(connection=connection))
        cycle = self.device.water_quality_cycles.get()
        self.assertEqual(cycle.readings.count(), 10)
        self.assertEqual(cycle.status, "COMPLETED")
        self.assertEqual(self.device.water_quality_readings.filter(cycle=None).count(), 10)

    def test_cycle_request_id_survives_missing_timing_log(self):
        from datetime import timedelta
        from equipment.views import _record_ack_response_timing

        self.device.code = "Controller009_Water_Quality_Check_Sensor1"
        self.device.save()
        config = self.stage.equipment_configurations.create(equipment=self.device, enabled=True)
        for i in range(2):
            self.now += timedelta(seconds=70)
            ack = dict(asset_id=self.device.code, command="ON", accepted=True,
                       status="ACCEPTED", timestamp=1000 + i * 70000)
            self.send("ack", ack)
            ack.update(stage_id=self.stage.pk, controller_id=self.stage.controller_id,
                       received_at=self.now.isoformat(), event_log_id=i+1,
                       topic="aquapod/test/Controller009/ack")
            result = _record_ack_response_timing(
                config.pk, self.stage.controller_id, self.device.code, "ON",
                ack, str(i), self.stage.user_id, self.now - timedelta(seconds=1),
            )
            cycle = self.device.water_quality_cycles.get(request_id=str(i))
            self.assertEqual(result["cycle_id"], cycle.pk)
        self.assertEqual(self.device.water_quality_cycles.get(request_id="0").status, "INCOMPLETE")

    def test_admin_cycle_links_and_sample_count(self):
        from django.urls import reverse

        user = self.stage.user
        user.is_staff = user.is_superuser = True
        user.save()
        self.client.force_login(user)
        cycle = self.device.water_quality_cycles.create(stage=self.stage, started_at=self.now)
        self.send("data", self.data)
        listing = reverse("admin:water_quality_waterqualitycycle_changelist")
        detail = reverse("admin:water_quality_waterqualitycycle_change", args=[cycle.pk])
        readings = reverse("admin:water_quality_waterqualityreading_changelist")
        filtered = f"{readings}?cycle__id__exact={cycle.pk}"
        response = self.client.get(listing, {"q": self.device.code})
        self.assertContains(response, filtered)
        self.assertEqual(response.context["cl"].result_list[0].sample_count, 1)
        self.assertContains(self.client.get(detail), filtered)
        response = self.client.get(filtered)
        self.assertContains(response, detail)
        self.assertContains(response, "Sensor ID")
        self.assertContains(response, f"{self.device.pk} ({self.device.code})", count=5)
        self.assertEqual(response.context["cl"].result_count, 5)
