from types import SimpleNamespace

from django.test import SimpleTestCase

from .reconciliation import enablement_confirmed


class DisabledPumpTests(SimpleTestCase):
    def check_state(self, commands, enabled, reported):
        records = [
            SimpleNamespace(event=f"{command}_REJECTED",
                            parsed_payload={"ack": {"reason": "ASSET_DISABLED"}})
            for command in commands
        ]
        samples = [SimpleNamespace(parsed_payload={"enabled": value}) for value in reported]
        return enablement_confirmed(records, samples, enabled)

    def test_stop_can_reconcile_without_enabling(self):
        for enabled in (False, True):
            self.assertTrue(self.check_state(["OFF"], enabled, [enabled] * 3))

    def test_stop_requires_consistent_enablement(self):
        for reported in ([False, None, False], [True, False, False], [True] * 3):
            self.assertFalse(self.check_state(["OFF"], False, reported))
        self.assertFalse(self.check_state(["OFF"], None, [None] * 3))

    def test_start_still_requires_reenablement(self):
        for commands in (["ON"], ["OFF", "ON"]):
            self.assertFalse(self.check_state(commands, False, [False] * 3))
            self.assertTrue(self.check_state(commands, True, [True] * 3))
