from datetime import timedelta
from types import SimpleNamespace
from unittest.mock import Mock, patch

from django.test import SimpleTestCase
from django.utils import timezone

from mqtt.service import MQTTService
from mqtt.topics import MQTT_SUBSCRIPTION_TOPICS, WAST_WATER_ACK

from .views import CompressorDisableView, CompressorEnableView


class CompressorInterlockTests(SimpleTestCase):
    def setUp(self):
        self.stage = SimpleNamespace(controller_id="Controller008")
        self.equipment = SimpleNamespace(id=111, code="controller008_compressor")
        self.config = SimpleNamespace(id=248, current_state="OFF")

    @patch("equipment.views._get_fresh_reported_state")
    def test_running_feedback_overrides_off_database_state(self, report):
        for view in (CompressorEnableView(), CompressorDisableView()):
            for feedback in (
                {"reported_state": "RUNNING"},
                {"payload": {"compressor": "ON"}},
                {"contactor": "ON"},
            ):
                with self.subTest(command=view.command, feedback=feedback):
                    report.return_value = feedback
                    response = view._validate_stage_interlock(
                        self.stage, self.equipment, self.config,
                        self.stage.controller_id, view.command == "ENABLE",
                    )
                    self.assertEqual(response.status_code, 409)
                    self.assertEqual(response.data["data"]["error_code"], "COMPRESSOR_BUSY")
                    self.assertFalse(response.data["data"]["command_sent"])

    @patch("django.core.cache.cache.get")
    def test_processing_grace_does_not_extend_ack_receipt_window(self, get):
        sent = timezone.now()
        for delay in (4, 6):
            with self.subTest(delay=delay):
                get.return_value = {
                    "topic": "aquapod/test/Controller008/ack",
                    "controller_id": self.stage.controller_id,
                    "asset_id": self.equipment.code,
                    "stage_id": 10,
                    "command": "DISABLE",
                    "received_at": (sent + timedelta(seconds=delay)).isoformat(),
                }
                with patch("time.monotonic", side_effect=[0, 6, 8]), patch("time.sleep"):
                    result = CompressorDisableView()._wait_for_sensor_ack(
                        "test", self.stage.controller_id, self.equipment.code,
                        10, "DISABLE", sent,
                    )
                self.assertEqual(result, get.return_value if delay == 4 else None)


class MQTTSubscriptionTests(SimpleTestCase):
    @patch("mqtt.service.MQTTClient")
    def test_only_command_client_subscribes_to_acks(self, factory):
        telemetry, commands = Mock(), Mock()
        factory.side_effect = [telemetry, commands]
        service = MQTTService()
        commands.subscribe.assert_called_once_with(topic=WAST_WATER_ACK, qos=1)
        topics = {call.kwargs["topic"] for call in telemetry.subscribe.call_args_list}
        self.assertEqual(topics, set(MQTT_SUBSCRIPTION_TOPICS) - {WAST_WATER_ACK})
        self.assertIs(service.publisher.client, commands)


class Controller006HeartbeatTests(SimpleTestCase):
    @patch("mqtt.service.StageEquipmentConfig.objects")
    @patch("mqtt.service.TreatmentStage.objects")
    @patch("mqtt.service.redis_bus.client")
    def test_fault_and_recovery(self, redis, stages, configs):
        stage = SimpleNamespace(pk=6, controller_status="ONLINE", name="Flocculation")
        stages.filter.return_value.first.return_value = stage
        update = stages.filter.return_value.exclude.return_value.update
        update.return_value = 1
        configs.filter.return_value.update.return_value = 0
        for heartbeat, expected in (("FAULT", "OFFLINE"), ("ALIVE", "ONLINE")):
            MQTTService.handle_heartbeat_message(
                Mock(), {"controller_id": "controller006", "heartbeat": heartbeat},
                "Controller006",
            )
            update.assert_called_with(controller_status=expected)
            stage.controller_status = expected

    @patch("equipment.views._read_controller_heartbeat")
    @patch("equipment.views.TreatmentStage.objects")
    def test_all_manual_routes_require_live_heartbeat(self, stages, heartbeat):
        from django.urls import resolve
        from .views import _read_controller_availability

        stages.filter.return_value.first.return_value = SimpleNamespace(controller_status="ONLINE")
        request = SimpleNamespace(data={"stage_id": 6}, user=SimpleNamespace(is_staff=True))
        for value in ("FAULT", None, "UNKNOWN"):
            heartbeat.return_value = value
            for asset in ("inletpump", "outletpump", "compressor", "stepper"):
                for action in ("enable", "on", "off", "disable"):
                    path = f"/equipment/flocculation-dosing/{asset}/112/{action}/"
                    with self.subTest(path=path, heartbeat=value):
                        view = resolve(path).func.view_class()
                        self.assertEqual(view.post(request, 112).status_code, 409)
        heartbeat.return_value = "FAULT"
        self.assertEqual(_read_controller_availability("Controller008"), "ONLINE")
        heartbeat.return_value = "ALIVE"
        self.assertEqual(_read_controller_availability("Controller006"), "ONLINE")

    @patch("mqtt.publisher.redis_bus.client")
    def test_queued_command_rechecks_heartbeat(self, redis):
        from mqtt.publisher import MQTTPublisher

        client = Mock()
        publisher = MQTTPublisher(client)
        topic = "aquapod/test/Controller006/asset/set"
        with self.assertLogs("mqtt.publisher", level="ERROR"):
            for value in ("FAULT", None):
                redis.get.return_value = value
                with self.assertRaises(ConnectionError):
                    publisher.publish(topic, "{}")
        client.publish.assert_not_called()
        redis.get.return_value = "ALIVE"
        publisher.publish(topic, "{}")
        client.publish.assert_called_once()


class CoagulationDosingTests(SimpleTestCase):
    @patch("equipment.views._read_controller_heartbeat", return_value="FAULT")
    @patch("equipment.views.TreatmentStage.objects")
    def test_controller007_routes_and_payloads(self, stages, heartbeat):
        from django.urls import resolve

        stages.filter.return_value.first.return_value = SimpleNamespace(controller_status="ONLINE")
        for asset in ("inletpump", "outletpump", "compressor", "stepper"):
            for action in ("enable", "on", "off", "disable"):
                path = f"/equipment/coagulation-dosing/{asset}/123/{action}/"
                with self.subTest(path=path):
                    endpoint = resolve(path).func
                    view = endpoint.view_class(**endpoint.view_initkwargs)
                    payload = {"asset_id": f"controller007_{asset}", "command": action.upper()}
                    if asset == "stepper" and action == "on":
                        payload["delay_us"] = 1000
                    if action == "on":
                        self.assertEqual(view._build_on_payload(payload["asset_id"], {}), payload)
                    request = SimpleNamespace(data={"stage_id": 3, **payload},
                                              user=SimpleNamespace(is_staff=True))
                    self.assertEqual(view.post(request, 123).status_code, 409)
                    heartbeat.assert_called_with("Controller007")
                    request.data["asset_id"] = f"controller006_{asset}"
                    self.assertEqual(view.post(request, 123).status_code, 400)

    @patch("equipment.views.publish_mqtt_command", return_value=1)
    def test_disable_topic(self, publish):
        import json
        from django.urls import resolve

        endpoint = resolve("/equipment/coagulation-dosing/stepper/119/disable/").func
        view = endpoint.view_class(**endpoint.view_initkwargs)
        payload = {"asset_id": "controller007_stepper", "command": "DISABLE"}
        self.assertEqual(view._submit_disable(payload).status_code, 202)
        publish.assert_called_once_with(topic="aquapod/test/Controller007/asset/set",
                                        payload=json.dumps(payload), qos=1)

    @patch("equipment.views.publish_mqtt_command", return_value=1)
    @patch("equipment.views._read_controller_availability", return_value="ONLINE")
    @patch("equipment.views.StageEquipmentConfig.objects")
    @patch("equipment.views.StageBatch.objects")
    @patch("equipment.views.TreatmentStage.objects")
    def test_disable_only_publishes_until_confirmed_disabled(
        self, stages, batches, configs, availability, publish
    ):
        from django.urls import resolve

        stages.filter.return_value.first.return_value.controller_status = "ONLINE"
        batches.filter.return_value.exists.return_value = False
        config = configs.filter.return_value.first.return_value
        config.is_active = True
        config.status = "ACTIVE"
        request = SimpleNamespace(data={"stage_id": 3}, user=SimpleNamespace(is_staff=True))
        for process in ("flocculation", "coagulation"):
            with self.subTest(process=process):
                endpoint = resolve(f"/equipment/{process}-dosing/stepper/119/disable/").func
                view = endpoint.view_class(**endpoint.view_initkwargs)
                config.enabled = True
                self.assertEqual(view.post(request, 119).status_code, 202)
                publish.reset_mock()
                config.enabled = False
                response = view.post(request, 119)
                self.assertEqual(response.status_code, 409)
                self.assertEqual(response.data["detail"], "Equipment is already disabled.")
                publish.assert_not_called()


class PumpReconciliationResponseTests(SimpleTestCase):
    def test_contactor_fault_keeps_on_blocked(self):
        from .views import _pump_reconciliation_error

        unresolved = Mock()
        unresolved.filter.return_value.order_by.return_value.first.return_value = (
            SimpleNamespace(pk=123, received_at=timezone.now())
        )
        response = _pump_reconciliation_error(
            unresolved, "Controller007", "controller007_inletpump", 254, None
        )
        self.assertEqual(response.status_code, 409)
        data = response.data["data"]
        self.assertEqual(data["fault_event_id"], 123)
        self.assertEqual(data["rejection_reason"], "CONTACTOR_FAULT")
        self.assertFalse(data["on_command_sent"])
        self.assertTrue(data["reconciliation_required"])

    @patch("equipment.views.publish_mqtt_command")
    @patch("equipment.views._get_fresh_reported_state")
    @patch("equipment.views._read_controller_availability", return_value="ONLINE")
    @patch("equipment.views.StageEquipmentConfig.objects")
    @patch("equipment.views.StageBatch.objects")
    @patch("equipment.views.TreatmentStage.objects")
    def test_running_feedback_blocks_duplicate_on(self, stages, batches, configs,
                                                  availability, report, publish):
        from django.urls import resolve

        stages.filter.return_value.first.return_value.controller_status = "ONLINE"
        batches.filter.return_value.exists.return_value = False
        configs.filter.return_value.first.return_value = SimpleNamespace(
            is_active=True, status="ACTIVE", enabled=True, current_state="OFF"
        )
        report.return_value = {"reported_state": "RUNNING", "contactor": "ON"}
        request = SimpleNamespace(data={"stage_id": 3}, user=SimpleNamespace(is_staff=True))
        endpoint = resolve("/equipment/coagulation-dosing/inletpump/116/on/").func
        response = endpoint.view_class(**endpoint.view_initkwargs).post(request, 116)
        self.assertEqual(response.status_code, 409)
        self.assertFalse(response.data["data"]["on_command_sent"])
        publish.assert_not_called()
