from datetime import timedelta
from unittest.mock import patch

from django.core.cache import cache
from django.test import TestCase, override_settings
from django.utils import timezone

from mqtt.reconciliation import OUTPUTS, confirmed_off, reconcile_dosing
from mqtt.service import auto_remove_unresolved_records, MQTTService
from treatment_process.models import (
    StageBatchEventLog,
    StageEquipmentConfig,
    TreatmentStage,
)
from users.models import User
from .models import Equipment, EquipmentType
from .views import _reconcile_from_fresh_off_telemetry


@override_settings(
    CACHES={"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}
)
class ReconciliationTests(TestCase):
    def setUp(self):
        cache.clear()
        user = User.objects.create(email="test@example.org")
        self.asset = "controller006_inletpump"
        self.stage = TreatmentStage.objects.create(
            name="Flocculation",
            user=user,
            sequence=1,
            stage_type="FLOCCULATION",
            controller_id="Controller006",
            controller_status="ONLINE",
        )
        self.pump = Equipment.objects.create(
            code=self.asset,
            user=user,
            equipment_type=EquipmentType.objects.create(name="pump"),
        )
        self.config = StageEquipmentConfig.objects.create(
            stage=self.stage, equipment=self.pump
        )
        self.data = dict(
            controller_id="controller006",
            asset_id=self.asset,
            event="ASSET_STATUS",
            state="IDLE",
            Inlet_Pump="OFF",
            contactor="OFF",
            enabled=True,
            fault_active=False,
            completion_pending=False,
            reason="NONE",
        )
        self.base = dict(
            stage=self.stage,
            equipment=self.pump,
            controller_id="Controller006",
            device_id=self.asset,
            topic="aquapod/test/Controller006/status",
        )
        self.timeout = self.log(
            30,
            message_type="ACK",
            event="ON_ACK_TIMEOUT",
            reason="RECONCILIATION_REQUIRED",
            parsed_payload={"config_id": self.config.pk, "command_status": "UNKNOWN"},
        )
        self.rows = [self.status(age) for age in (12, 6, 1)]
        cache.set(
            "mqtt_reported_state:controller006:" + self.asset,
            {
                "config_id": self.config.pk,
                "payload": self.data,
                "received_timestamp": timezone.now().timestamp(),
            },
        )
        heartbeat = patch(
            "mqtt.reconciliation.redis_bus.client.get", return_value="ALIVE"
        )
        self.heartbeat = heartbeat.start()
        self.addCleanup(heartbeat.stop)

    def log(self, age, **kwargs):
        row = StageBatchEventLog.objects.create(**self.base, **kwargs)
        StageBatchEventLog.objects.filter(pk=row.pk).update(
            received_at=timezone.now() - timedelta(seconds=age)
        )
        return row

    def status(self, age, **changes):
        return self.log(
            age,
            message_type="STATUS",
            event="ASSET_STATUS",
            parsed_payload={**self.data, **changes},
        )

    def test_api_preserves_audit_trail(self):
        self.assertEqual(auto_remove_unresolved_records(self.stage, self.pump), 0)
        self.assertTrue(
            _reconcile_from_fresh_off_telemetry(
                self.stage,
                self.pump,
                self.config,
                "Controller006",
                self.asset,
                "on",
                "off",
            )
        )
        self.timeout.refresh_from_db()
        self.assertEqual(self.timeout.reason, "RECONCILED_OFF")
        self.assertEqual(self.timeout.parsed_payload["command_status"], "UNKNOWN")
        self.assertEqual(
            self.timeout.parsed_payload["reconciliation"]["status_event_id"],
            self.rows[-1].pk,
        )
        self.assertFalse(reconcile_dosing(self.config.pk))

    def test_status_handler_reconciles_after_commit(self):
        import json

        with self.captureOnCommitCallbacks(execute=True):
            MQTTService.handle_status_message(
                MQTTService.__new__(MQTTService),
                self.base["topic"],
                json.dumps(self.data),
                "Controller006",
            )
        self.timeout.refresh_from_db()
        self.assertEqual(self.timeout.reason, "RECONCILED_OFF")

    def test_fault_or_pending_command_blocks(self):
        for value in ("FAULT", None):
            self.heartbeat.return_value = value
            self.assertFalse(reconcile_dosing(self.config.pk))
        self.heartbeat.return_value = "ALIVE"
        for suffix in ("", ":OFF"):
            key = "mqtt_pending:controller006:" + self.asset + suffix
            cache.set(key, {"command": "pending"})
            self.assertFalse(reconcile_dosing(self.config.pk))
            cache.delete(key)
        self.status(4, fault_active=True)
        self.assertFalse(reconcile_dosing(self.config.pk))

    def test_duplicate_or_pre_timeout_readings_do_not_count(self):
        StageBatchEventLog.objects.filter(pk=self.timeout.pk).update(
            received_at=timezone.now() - timedelta(seconds=3)
        )
        self.status(1)
        self.status(1)
        self.assertFalse(reconcile_dosing(self.config.pk))

    def test_stale_cache_and_missing_feedback_block(self):
        key = "mqtt_reported_state:controller006:" + self.asset
        report = cache.get(key)
        report["received_timestamp"] -= 10
        cache.set(key, report)
        self.assertFalse(reconcile_dosing(self.config.pk))
        cache.delete(key)
        self.assertFalse(reconcile_dosing(self.config.pk))

    def test_open_execution_blocks(self):
        from .models import EquipmentManualExecution

        EquipmentManualExecution.objects.create(
            equipment=self.pump,
            stage=self.stage,
            action="ON",
            started_at=timezone.now(),
            performed_by=self.pump.user,
        )
        self.assertFalse(reconcile_dosing(self.config.pk))

    def test_output_fields_and_conflicts(self):
        for asset, field in OUTPUTS.items():
            data = {
                **self.data,
                "controller_id": asset.partition("_")[0],
                "asset_id": asset,
                field: "OFF",
            }
            self.assertTrue(confirmed_off(data, asset))
            for changes in (
                {field: "ON"},
                {"contactor": "ON"},
                {"fault_active": None},
                {"completion_pending": True},
                {"state": "RUNNING"},
            ):
                self.assertFalse(confirmed_off({**data, **changes}, asset))

    def test_verified_manual_history_fills_only_missing_runs(self):
        from types import SimpleNamespace
        from .models import EquipmentManualExecution
        from .views import EquipmentManualExecutionByEquipmentView

        payload = dict(
            asset_id=self.asset,
            controller_id="controller006",
            timing_valid=True,
            total_running_sec=26,
            reason="MANUAL_OFF",
        )
        for age in (20, 21):
            self.log(
                age,
                message_type="COMPLETION",
                event="PROCESS_COMPLETED",
                reason="EXECUTION_CLOSED_DURATION_VERIFIED",
                parsed_payload=payload,
            )

        def history(**filters):
            return (
                EquipmentManualExecutionByEquipmentView()
                .get(SimpleNamespace(query_params=filters), self.pump.pk)
                .data["data"]
            )

        self.assertEqual(len(history()), 1)
        self.assertEqual(history(action="OFF")[0]["duration_seconds"], 26)
        self.assertFalse(history(action="ON"))
        self.assertFalse(history(stage_id=self.stage.pk + 1))
        run = EquipmentManualExecution.objects.create(
            equipment=self.pump,
            stage=self.stage,
            action="OFF",
            started_at=timezone.now() - timedelta(seconds=47),
            ended_at=timezone.now() - timedelta(seconds=21),
            performed_by=self.pump.user,
        )
        self.assertEqual([row["id"] for row in history()], [run.pk])

    def test_pump_busy_requires_verified_off_and_preserves_rejection(self):
        ack = {"accepted": False, "command": "ON", "reason": "PUMP_BUSY"}
        self.timeout.event = "ON_REJECTED"
        self.timeout.parsed_payload["ack"] = ack
        self.timeout.save(update_fields=["event", "parsed_payload"])
        self.assertEqual(auto_remove_unresolved_records(self.stage, self.pump), 0)
        running = self.status(3, state="RUNNING", Inlet_Pump="ON", contactor="ON")
        self.assertFalse(reconcile_dosing(self.config.pk))
        running.delete()
        self.assertTrue(reconcile_dosing(self.config.pk))
        self.timeout.refresh_from_db()
        self.assertEqual(self.timeout.reason, "RECONCILED_OFF")
        self.assertEqual(self.timeout.parsed_payload["ack"], ack)

    def test_inlet_pump_rejections_require_stable_off(self):
        for command, reason in (("ON", "PUMP002_BUSY"), ("OFF", "PUMP_ALREADY_OFF")):
            with self.subTest(reason=reason):
                ack = {"accepted": False, "command": command, "reason": reason}
                self.timeout.event = f"{command}_REJECTED"
                self.timeout.reason = "RECONCILIATION_REQUIRED"
                self.timeout.parsed_payload["ack"] = ack
                self.timeout.save(update_fields=["event", "reason", "parsed_payload"])
                fault = self.status(3, fault_active=True)
                self.assertFalse(reconcile_dosing(self.config.pk))
                fault.delete()
                self.assertTrue(reconcile_dosing(self.config.pk))
                self.timeout.refresh_from_db()
                self.assertEqual(self.timeout.reason, "RECONCILED_OFF")
                self.assertEqual(self.timeout.parsed_payload["ack"], ack)

    def test_other_rejections_stay_blocked(self):
        self.timeout.event = "ON_REJECTED"
        self.timeout.parsed_payload["ack"] = {
            "accepted": False,
            "command": "ON",
            "reason": "FAULT",
        }
        self.timeout.save(update_fields=["event", "parsed_payload"])
        self.assertFalse(reconcile_dosing(self.config.pk))

    def test_contactor_fault_requires_staff_confirmation_and_safe_feedback(self):
        from rest_framework.test import APIClient
        from django.urls import reverse

        ack = {"accepted": False, "command": "OFF", "reason": "CONTACTOR_FAULT"}
        self.timeout.event = "OFF_REJECTED"
        self.timeout.parsed_payload["ack"] = ack
        self.timeout.save(update_fields=["event", "parsed_payload"])
        self.assertFalse(reconcile_dosing(self.config.pk))
        self.assertEqual(auto_remove_unresolved_records(self.stage, self.pump), 0)
        url = reverse("verify-pump-fault", args=[self.config.pk, self.timeout.pk])
        client = APIClient()
        user = self.stage.user
        client.force_authenticate(user)

        def verify(value=True):
            return client.post(
                url, {"maintenance_verified": value}, format="json"
            ).status_code

        self.assertEqual(verify(), 403)
        user.is_staff = True
        self.assertEqual(verify("true"), 400)
        wrong = reverse("verify-pump-fault", args=[self.config.pk + 1, self.timeout.pk])
        response = client.post(wrong, {"maintenance_verified": True}, format="json")
        self.assertEqual(response.status_code, 409)
        latest = StageBatchEventLog.objects.filter(pk=self.rows[-1].pk)
        latest.update(parsed_payload={**self.data, "contactor": "ON"})
        self.assertEqual(verify(), 409)
        latest.update(parsed_payload=self.data)
        self.heartbeat.return_value = "FAULT"
        self.assertEqual(verify(), 409)
        self.heartbeat.return_value = "ALIVE"
        pending = "mqtt_pending:controller006:" + self.asset + ":OFF"
        cache.set(pending, True)
        self.assertEqual(verify(), 409)
        cache.delete(pending)
        self.assertEqual(verify(), 200)
        self.assertEqual(verify(), 409)
        self.timeout.refresh_from_db()
        self.assertEqual(self.timeout.reason, "RECONCILED_OFF")
        self.assertEqual(self.timeout.parsed_payload["ack"], ack)
        audit = self.timeout.parsed_payload["reconciliation"]
        self.assertEqual(audit["verified_by_id"], user.pk)
        self.assertEqual(audit["source"], "MAINTENANCE_VERIFIED")
