import asyncio
import time
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock

from tests.bootstrap import load
from tests.ha_stub import FakeHass, install

install()
c = load("coordinator")
p = load("protocol")


def make_coordinator(host="main", reserve="reserve", port=1883, count=10, options=None):
    entry = SimpleNamespace(
        data={"controller_id": "297", "channel_count": count, "host": host, "reserve_host": reserve, "port": port, "topic_prefix": "297/", "username": "test", "password": "test", "ssl": False},
        options=options or {},
        async_create_background_task=lambda hass, coro, name: asyncio.create_task(coro, name=name),
    )
    return c.AquariusCoordinator(FakeHass(), entry, None)


class RuntimeTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.coordinator = make_coordinator()
        for host in ("main", "reserve"):
            self.coordinator.state.set_connected(host, True)
            self.coordinator._clients[host] = SimpleNamespace(publish=AsyncMock())
        self.feed("main")

    async def asyncTearDown(self):
        await self.coordinator.async_stop()

    def feed(self, host, payload='{"Chn":0,"Pau":0,"Alarm":0}'):
        self.coordinator.state.ingest(host, "tele/Aquarius/LWT", "1", True, time.monotonic())
        self.coordinator._receive(host, "tele/Aquarius/SENSOR", payload.encode(), False)

    async def test_one_manual_packet_on_active_broker_without_retain(self):
        await self.coordinator.async_start_channel(1, 10)
        self.coordinator._clients["main"].publish.assert_awaited_once_with("297/aqua_smart", p.manual_command(1, 10), qos=0, retain=False)
        self.coordinator._clients["reserve"].publish.assert_not_called()
        self.assertFalse(self.coordinator.state.channel_on(1))

    async def test_pressure_auto_detection_and_legacy_absent_override_never_publish(self):
        self.feed("main", '{"DiagByte":13,"Chn":0,"Sens":{"Press":35,"WSpd":0}}')
        self.assertTrue(self.coordinator.has_pressure_sensor)
        self.assertEqual(self.coordinator.value("pressure"), 3.5)
        self.coordinator.entry.data["has_pressure_sensor"] = False
        self.assertFalse(self.coordinator.has_pressure_sensor)
        self.assertIsNone(self.coordinator.value("pressure"))
        self.coordinator.entry.options["pressure_sensor_mode"] = "auto"
        self.assertEqual(self.coordinator.value("pressure"), 3.5)
        self.coordinator.entry.options["pressure_sensor_mode"] = "present"
        self.feed("main", '{"DiagByte":77,"Chn":0,"Sens":{"Press":35,"WSpd":10}}')
        self.assertFalse(self.coordinator.has_pressure_sensor)
        self.assertIsNone(self.coordinator.value("pressure"))
        self.assertIsNone(self.coordinator.value("flow"))
        for client in self.coordinator._clients.values():
            client.publish.assert_not_called()

    async def test_stop_one_uses_zero_minutes(self):
        await self.coordinator.async_stop_channel(2)
        self.coordinator._clients["main"].publish.assert_awaited_once_with("297/aqua_smart", p.manual_command(2, 0), qos=0, retain=False)

    async def test_offline_start_is_not_queued(self):
        self.coordinator.state.set_connected("main", False)
        with self.assertRaises(c.HomeAssistantError):
            await self.coordinator.async_start_channel(1, 5)
        self.coordinator._clients["main"].publish.assert_not_called()
        self.feed("reserve")
        self.coordinator._clients["reserve"].publish.assert_not_called()

    async def test_reserve_receives_command_only_when_confirmed(self):
        self.coordinator.state.set_connected("main", False)
        self.feed("reserve")
        await self.coordinator.async_start_channel(1, 5)
        self.coordinator._clients["reserve"].publish.assert_awaited_once()
        self.coordinator._clients["main"].publish.assert_not_called()

    async def test_pause_and_alarm_block_start_but_allow_stop(self):
        for payload in ('{"Chn":0,"Pau":1,"Alarm":0}', '{"Chn":0,"Pau":0,"Alarm":7}'):
            self.feed("main", payload)
            with self.assertRaises(c.HomeAssistantError):
                await self.coordinator.async_start_channel(1, 5)
        await self.coordinator.async_stop_channel(1)
        self.coordinator._clients["main"].publish.assert_awaited_once()

    async def test_stop_all_and_resume_use_app_pause_commands(self):
        await self.coordinator.async_pause(1)
        await self.coordinator.async_pause(0)
        calls = self.coordinator._clients["main"].publish.await_args_list
        self.assertEqual([call.args[1] for call in calls], [p.pause_command(1), p.pause_command(0)])

    async def test_pump_and_nonexistent_channels_cannot_be_started(self):
        coordinator = make_coordinator(options={"pump_channel": 10})
        self.assertNotIn(10, coordinator.channels)
        with self.assertRaises(c.HomeAssistantError):
            await coordinator.async_start_channel(10, 5)
        self.feed("main", '{"Chn":0}')
        self.coordinator.state.firmware["avr_version"] = "182"
        other = make_coordinator(count=30)
        other.state.firmware["avr_version"] = "200"
        with self.assertRaises(c.HomeAssistantError):
            await other.async_start_channel(11, 5)

    async def test_failed_publish_is_not_retried_on_other_broker(self):
        self.coordinator._clients["main"].publish.side_effect = c.aiomqtt.MqttError("test")
        with self.assertRaises(c.HomeAssistantError):
            await self.coordinator.async_start_channel(1, 5)
        self.coordinator._clients["main"].publish.assert_awaited_once()
        self.coordinator._clients["reserve"].publish.assert_not_called()

    async def test_lwt_one_allows_direct_start_without_continuous_sensor_traffic(self):
        self.coordinator.state.set_connected("main", True)
        self.coordinator.state.ingest("main", "tele/Aquarius/LWT", "1", True, 0)
        self.assertIsNone(self.coordinator.value("channels"))
        receipt = await self.coordinator.async_start_channel(1, 5)
        self.assertEqual(receipt.status, "pending")
        self.coordinator._clients["main"].publish.assert_awaited_once()

    async def test_old_channel_mask_and_retained_sensor_cannot_ack_new_command(self):
        receipt = await self.coordinator.async_start_channel(1, 5)
        self.coordinator._receive("main", "tele/Aquarius/SENSOR", b'{"Chn":1}', True)
        self.assertFalse(receipt.future.done())
        self.coordinator._receive("main", "tele/Aquarius/PARAM", b'{"Chn":1,"AvrVer":182}', False)
        self.assertFalse(receipt.future.done())
        self.coordinator._receive("main", "tele/Aquarius/SENSOR", b'{"Sens":{"Temp1":20}}', False)
        self.assertFalse(receipt.future.done())
        self.coordinator._receive("main", "tele/Aquarius/SENSOR", b'{"Chn":1}', False)
        self.assertEqual(await receipt.future, "confirmed")

    async def test_offline_lwt_finishes_pending_ack_and_sensor_does_not_restore_online(self):
        receipt = await self.coordinator.async_start_channel(1, 5)
        self.coordinator._receive("main", "tele/Aquarius/LWT", b'0', False)
        self.assertEqual(await receipt.future, "unconfirmed")
        self.coordinator._receive("main", "tele/Aquarius/SENSOR", b'{"Chn":1}', False)
        self.assertFalse(self.coordinator.online)
