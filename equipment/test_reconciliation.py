from datetime import timedelta
from unittest.mock import patch

from django.core.cache import cache
from django.test import TestCase, override_settings
from django.utils import timezone

from mqtt.reconciliation import OUTPUTS, confirmed_off, reconcile_controller006
from mqtt.service import auto_remove_unresolved_records, MQTTService
from treatment_process.models import StageBatchEventLog, StageEquipmentConfig, TreatmentStage
from users.models import User
from .models import Equipment, EquipmentType
from .views import _reconcile_from_fresh_off_telemetry


@override_settings(CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}})
class ReconciliationTests(TestCase):
    def setUp(self):
        cache.clear()
        user = User.objects.create(email="test@example.org")
        self.asset = "controller006_inletpump"
        self.stage = TreatmentStage.objects.create(
            name="Flocculation", user=user, sequence=1, stage_type="FLOCCULATION",
            controller_id="Controller006", controller_status="ONLINE",
        )
        self.pump = Equipment.objects.create(
            code=self.asset, user=user, equipment_type=EquipmentType.objects.create(name="pump")
        )
        self.config = StageEquipmentConfig.objects.create(stage=self.stage, equipment=self.pump)
        self.data = dict(
            controller_id="controller006", asset_id=self.asset, event="ASSET_STATUS",
            state="IDLE", Inlet_Pump="OFF", contactor="OFF", enabled=True,
            fault_active=False, completion_pending=False, reason="NONE",
        )
        self.base = dict(stage=self.stage, equipment=self.pump, controller_id="Controller006",
                         device_id=self.asset, topic="aquapod/test/Controller006/status")
        self.timeout = self.log(30, message_type="ACK", event="ON_ACK_TIMEOUT",
                                reason="RECONCILIATION_REQUIRED",
                                parsed_payload={"config_id": self.config.pk, "command_status": "UNKNOWN"})
        self.rows = [self.status(age) for age in (12, 6, 1)]
        cache.set("mqtt_reported_state:controller006:" + self.asset, {
            "config_id": self.config.pk, "payload": self.data,
            "received_timestamp": timezone.now().timestamp(),
        })
        heartbeat = patch("mqtt.reconciliation.redis_bus.client.get", return_value="ALIVE")
        self.heartbeat = heartbeat.start()
        self.addCleanup(heartbeat.stop)

    def log(self, age, **kwargs):
        row = StageBatchEventLog.objects.create(**self.base, **kwargs)
        StageBatchEventLog.objects.filter(pk=row.pk).update(
            received_at=timezone.now() - timedelta(seconds=age)
        )
        return row

    def status(self, age, **changes):
        return self.log(age, message_type="STATUS", event="ASSET_STATUS",
                        parsed_payload={**self.data, **changes})

    def test_api_preserves_audit_trail(self):
        self.assertEqual(auto_remove_unresolved_records(self.stage, self.pump), 0)
        self.assertTrue(_reconcile_from_fresh_off_telemetry(
            self.stage, self.pump, self.config, "Controller006", self.asset, "on", "off"
        ))
        self.timeout.refresh_from_db()
        self.assertEqual(self.timeout.reason, "RECONCILED_OFF")
        self.assertEqual(self.timeout.parsed_payload["command_status"], "UNKNOWN")
        self.assertEqual(self.timeout.parsed_payload["reconciliation"]["status_event_id"], self.rows[-1].pk)
        self.assertFalse(reconcile_controller006(self.config.pk))

    def test_status_handler_reconciles_after_commit(self):
        import json
        with self.captureOnCommitCallbacks(execute=True):
            MQTTService.handle_status_message(
                MQTTService.__new__(MQTTService), self.base["topic"], json.dumps(self.data),
                "Controller006",
            )
        self.timeout.refresh_from_db()
        self.assertEqual(self.timeout.reason, "RECONCILED_OFF")

    def test_fault_or_pending_command_blocks(self):
        for value in ("FAULT", None):
            self.heartbeat.return_value = value
            self.assertFalse(reconcile_controller006(self.config.pk))
        self.heartbeat.return_value = "ALIVE"
        for suffix in ("", ":OFF"):
            key = "mqtt_pending:controller006:" + self.asset + suffix
            cache.set(key, {"command": "pending"})
            self.assertFalse(reconcile_controller006(self.config.pk))
            cache.delete(key)
        self.status(4, fault_active=True)
        self.assertFalse(reconcile_controller006(self.config.pk))

    def test_duplicate_or_pre_timeout_readings_do_not_count(self):
        StageBatchEventLog.objects.filter(pk=self.timeout.pk).update(
            received_at=timezone.now() - timedelta(seconds=3)
        )
        self.status(1)
        self.status(1)
        self.assertFalse(reconcile_controller006(self.config.pk))

    def test_stale_cache_and_missing_feedback_block(self):
        key = "mqtt_reported_state:controller006:" + self.asset
        report = cache.get(key)
        report["received_timestamp"] -= 10
        cache.set(key, report)
        self.assertFalse(reconcile_controller006(self.config.pk))
        cache.delete(key)
        self.assertFalse(reconcile_controller006(self.config.pk))

    def test_open_execution_blocks(self):
        from .models import EquipmentManualExecution

        EquipmentManualExecution.objects.create(
            equipment=self.pump, stage=self.stage, action="ON",
            started_at=timezone.now(), performed_by=self.pump.user,
        )
        self.assertFalse(reconcile_controller006(self.config.pk))

    def test_output_fields_and_conflicts(self):
        for asset, field in OUTPUTS.items():
            data = {**self.data, "asset_id": asset, field: "OFF"}
            self.assertTrue(confirmed_off(data, asset))
            for changes in ({field: "ON"}, {"contactor": "ON"}, {"fault_active": None},
                            {"completion_pending": True}, {"state": "RUNNING"}):
                self.assertFalse(confirmed_off({**data, **changes}, asset))
