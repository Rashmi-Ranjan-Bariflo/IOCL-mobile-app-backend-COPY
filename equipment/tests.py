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
