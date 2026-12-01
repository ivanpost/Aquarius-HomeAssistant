from types import SimpleNamespace
import unittest

from tests.bootstrap import load

capabilities = load("capabilities")
optional_sensor = capabilities.optional_sensor


class CapabilitiesTests(unittest.TestCase):
    def test_new_defaults_to_auto_and_existing_hardware_choices_survive(self):
        mode = capabilities.pressure_sensor_mode
        self.assertEqual(mode({}, {}), "auto")
        self.assertEqual(mode({}, {"has_pressure_sensor":False}), "absent")
        self.assertEqual(mode({"has_pressure_sensor":True}, {"has_pressure_sensor":False}), "present")
        self.assertEqual(mode({"pressure_sensor_mode":"auto"}, {"has_pressure_sensor":False}), "auto")

    def test_auto_manual_and_explicit_controller_absence(self):
        enabled = capabilities.pressure_sensor_enabled
        for reported in (None, False, True):
            self.assertEqual(enabled("auto", reported), reported)
            self.assertFalse(enabled("absent", reported))
        self.assertTrue(enabled("present", None))
        self.assertTrue(enabled("present", True))
        self.assertFalse(enabled("present", False))

    def sync(self, disabled_by, enabled):
        entry = SimpleNamespace(disabled_by=disabled_by)
        registry = SimpleNamespace(async_get_entity_id=lambda *args:"sensor.moisture",
                                   async_get=lambda entity_id:entry,
                                   async_update_entity=lambda entity_id, disabled_by:setattr(entry,"disabled_by",disabled_by))
        default = optional_sensor(registry, "353", "moisture_1", enabled, "integration")
        return entry.disabled_by, default

    def test_ten_channel_migrates_existing_zero_moisture_to_disabled(self):
        self.assertEqual(self.sync(None, False), ("integration", False))

    def test_confirmed_thirty_channel_reenables_integration_disabled_sensor(self):
        self.assertEqual(self.sync("integration", True), (None, True))

    def test_user_disabled_setting_is_preserved(self):
        self.assertEqual(self.sync("user", True), ("user", True))

    def test_unknown_firmware_does_not_churn_existing_enabled_registry(self):
        self.assertEqual(self.sync(None, None), (None, False))
