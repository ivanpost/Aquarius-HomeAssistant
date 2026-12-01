import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from tests.bootstrap import load
from tests.ha_stub import FakeHass, install

install()
f = load("config_flow")


class FlowTests(unittest.IsolatedAsyncioTestCase):
    async def test_standard_form_normalizes_number_and_sets_brokers(self):
        flow = f.AquariusConfigFlow()
        flow.hass = FakeHass()
        with patch.object(f, "_check_brokers", AsyncMock(return_value=None)):
            result = await flow.async_step_standard({"controller_id": "21e", "password": "test", "channel_count": 6})
        self.assertEqual(result["type"], "create_entry")
        self.assertEqual(result["data"]["username"], "21E")
        self.assertEqual(result["data"]["topic_prefix"], "21E/")
        self.assertEqual(result["data"]["host"], "mqtt.hi-garden.ru")
        self.assertEqual(result["data"]["reserve_host"], "mqtt.hi-device.ru")
        self.assertEqual(result["data"]["port"], 18883)
        self.assertEqual(result["data"]["pressure_sensor_mode"], "auto")

    async def test_invalid_identity_never_connects(self):
        flow = f.AquariusConfigFlow()
        flow.hass = FakeHass()
        with patch.object(f, "_check_brokers", AsyncMock()) as check:
            result = await flow.async_step_standard({"controller_id": "ZZZ", "password": "test", "channel_count": 10})
        self.assertEqual(result["errors"], {"controller_id": "invalid_controller_id"})
        check.assert_not_called()

    async def test_options_default_preserves_353_absent_and_allows_switching_to_auto(self):
        flow = f.AquariusOptionsFlow()
        flow.config_entry = SimpleNamespace(data={"channel_count":10,"has_pressure_sensor":False}, options={})
        result = await flow.async_step_init()
        defaults = result["data_schema"]({})
        self.assertEqual(defaults["pressure_sensor_mode"], "absent")
        result = await flow.async_step_init({**defaults,"pressure_sensor_mode":"auto"})
        self.assertEqual(result["data"]["pressure_sensor_mode"], "auto")
        self.assertNotIn("has_pressure_sensor", result["data"])

    async def test_custom_connection_supports_nonstandard_prefix_and_tls(self):
        data = f._normalise({"controller_id": "297", "host": "MQTT.EXAMPLE.COM", "port": 8883, "username": "", "password": "", "topic_prefix": "garden/297/", "ssl": True, "reserve_host": "", "channel_count": 30}, False)
        self.assertEqual(data["host"], "mqtt.example.com")
        self.assertEqual(data["topic_prefix"], "garden/297/")
        self.assertEqual(data["username"], "")
        self.assertTrue(data["ssl"])

    async def test_options_validate_pump_assignment(self):
        flow = f.AquariusOptionsFlow()
        flow.config_entry = SimpleNamespace(data={"channel_count": 10}, options={})
        result = await flow.async_step_init({"channel_count": 6, "default_minutes": 5, "pump_channel": 10})
        self.assertEqual(result["errors"], {"base": "invalid_pump"})
        result = await flow.async_step_init({"channel_count": 30, "default_minutes": 5, "pump_channel": 31})
        self.assertEqual(result["type"], "create_entry")

    async def test_reconfigure_only_edits_connection(self):
        schema = f._connection_schema({"host": "localhost", "port": 1883}, include_id=False)
        keys = {key.schema for key in schema.schema}
        self.assertNotIn("controller_id", keys)
        self.assertNotIn("channel_count", keys)
