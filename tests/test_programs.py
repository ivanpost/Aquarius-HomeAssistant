import asyncio
import copy
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

from tests.bootstrap import load
from tests.ha_stub import install, module
from tests.test_runtime import make_coordinator
from tests.test_schedule import config

install()
# Only the HA surfaces used by this bridge. Hardware, protocol and coordinator
# guards are real; these doubles do not claim full HA integration coverage.
module("homeassistant.components")
a = module("homeassistant.components.automation")
a.DATA_COMPONENT = "automation"
a.automations_with_blueprint = lambda hass, path: [entity.entity_id for entity in hass.automations.values() if entity.referenced_blueprint == path]
ws = module("homeassistant.components.websocket_api")
ws.websocket_command = lambda schema: lambda function: function
ws.ActiveConnection = object
registry_module = module("homeassistant.helpers.entity_registry")
registry_module.async_get = lambda hass: hass.registry
storage = module("homeassistant.helpers.storage")
storage.Store = lambda *args: SimpleNamespace(async_save=AsyncMock(), async_load=AsyncMock(return_value=None))
import homeassistant.core as core
core.ServiceCall = object
import homeassistant.helpers.config_validation as cv
cv.entity_id = str
p = load("programs")


class ProgramTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.coordinator = make_coordinator()
        self.coordinator.async_start_channel = AsyncMock()
        self.coordinator.state.set_connected("main", True)
        self.coordinator.state.ingest("main", "tele/Aquarius/LWT", "1", True, 0)
        import time
        self.coordinator.state.ingest("main", "tele/Aquarius/SENSOR", '{"Chn":0,"Pau":0,"Alarm":0}', False, time.monotonic())
        self.now = datetime.fromisoformat("2026-12-01T06:00:00.500+04:00").astimezone(timezone.utc)
        self.auto = SimpleNamespace(entity_id="automation.renamed", unique_id="stable_id", name="Утро", referenced_blueprint=p.BLUEPRINT_PATH, raw_config=config(days=["tue"], minutes=17))
        self.states = {"automation.renamed": SimpleNamespace(state="on")}
        self.channel = SimpleNamespace(entity_id="switch.renamed", platform="aquarius", domain="switch", unique_id="297_channel_1", disabled_by=None, hidden_by=None)
        self.entry = SimpleNamespace(data={"controller_id":"297"}, runtime_data=self.coordinator)
        self.hass = SimpleNamespace(
            data={"automation": SimpleNamespace(get_entity=lambda entity: self.auto if entity in self.automations else None)},
            automations={}, config=SimpleNamespace(time_zone="Europe/Samara"),
            registry=SimpleNamespace(async_get=lambda entity: self.channel if entity == self.channel.entity_id else None, entities={self.channel.entity_id:self.channel}),
            states=SimpleNamespace(get=self.states.get), bus=SimpleNamespace(async_fire=lambda *args:None),
            config_entries=SimpleNamespace(async_entries=lambda domain:[self.entry]),
            async_create_task=asyncio.create_task,
        )
        self.automations = self.hass.automations
        self.automations[self.auto.entity_id] = self.auto
        self.manager = p.AquariusPrograms(self.hass)
        self.saved = []
        self.manager.store.async_save = AsyncMock(side_effect=lambda data:self.saved.append(copy.deepcopy(data)))
        self.clock = patch.object(p, "datetime", wraps=datetime)
        self.clock_mock = self.clock.start()
        self.clock_mock.now.return_value = self.now
        self.addCleanup(self.clock.stop)

    async def run_program(self, at=None):
        await self.manager.async_run(self.auto.entity_id, at if at is not None else self.now.isoformat())

    def last(self):
        return self.manager.results["stable_id"]["last_result"]

    def test_list_supplies_the_same_server_clock_used_for_schedule_preview(self):
        result = self.manager.list_programs()
        self.assertEqual(result["server_time"], self.now.isoformat())
        self.assertEqual(result["time_zone"], "Europe/Samara")

    async def test_publish_uses_program_minutes_and_persists_attempt_before_command(self):
        async def send(channel, minutes):
            self.assertEqual(self.saved[-1]["stable_id"]["last_result"]["status"], "attempted")
            self.assertEqual(self.coordinator.durations[1], 5)
        self.coordinator.async_start_channel.side_effect = send
        await self.run_program()
        self.coordinator.async_start_channel.assert_awaited_once_with(1, 17)
        self.assertEqual(self.last()["status"], "published")
        self.assertIn("SENSOR.Chn", self.last()["reason"])

    async def test_duplicate_occurrence_not_sent_again_including_after_restart(self):
        await self.run_program()
        self.manager.results = copy.deepcopy(self.saved[-1])
        await self.run_program()
        self.coordinator.async_start_channel.assert_awaited_once()

    async def test_offline_pause_alarm_or_active_channel_is_skipped(self):
        import time
        for payload in ('{"Chn":0,"Pau":1,"Alarm":0}', '{"Chn":0,"Pau":0,"Alarm":7}', '{"Chn":1,"Pau":0,"Alarm":0}'):
            self.manager.results.clear()
            self.coordinator.state.ingest("main", "tele/Aquarius/SENSOR", payload, False, time.monotonic())
            await self.run_program()
            self.assertEqual(self.last()["status"], "skipped")
        self.manager.results.clear()
        self.coordinator.state.set_connected("main", False)
        await self.run_program()
        self.assertIn("LWT", self.last()["reason"])
        self.coordinator.async_start_channel.assert_not_awaited()

    async def test_skipped_occurrence_is_not_replayed_when_connection_returns(self):
        self.coordinator.state.set_connected("main", False)
        await self.run_program()
        import time
        self.coordinator.state.ingest("main", "tele/Aquarius/SENSOR", '{"Chn":0}', False, time.monotonic())
        await self.run_program()
        self.coordinator.async_start_channel.assert_not_awaited()

    async def test_disabled_manual_or_old_trigger_never_starts(self):
        await self.run_program("")
        self.assertEqual(self.last()["status"], "skipped")
        await self.run_program("2026-11-24T06:00:00+04:00")
        self.states[self.auto.entity_id].state = "off"
        await self.run_program()
        self.assertIn("выключена", self.last()["reason"])
        self.coordinator.async_start_channel.assert_not_awaited()

    async def test_failed_publish_not_retried_and_reason_is_visible(self):
        self.coordinator.async_start_channel.side_effect = p.HomeAssistantError("Связь потеряна")
        await self.run_program()
        await self.run_program()
        self.assertEqual(self.last()["status"], "error")
        self.assertEqual(self.last()["reason"], "Связь потеряна")
        self.coordinator.async_start_channel.assert_awaited_once()

    async def test_simultaneous_programs_do_not_overwrite_same_channel_timer(self):
        await self.run_program()
        self.auto.unique_id = "second_program"
        await self.run_program()
        self.assertEqual(self.manager.results["second_program"]["last_result"]["status"], "skipped")
        self.coordinator.async_start_channel.assert_awaited_once()

    async def test_disabled_program_has_no_next_run_and_survives_entity_rename(self):
        await self.run_program("")
        self.states[self.auto.entity_id].state = "off"
        result = self.manager.list_programs()
        self.assertIsNone(result["programs"][0]["next_run"])
        self.assertEqual(result["programs"][0]["last_result"]["status"], "skipped")
        self.assertEqual(result["channels"][0]["entity_id"], "switch.renamed")

    async def test_registry_removal_or_pump_output_blocks_program(self):
        self.channel.unique_id = "297_channel_10"
        self.coordinator.pump_channel = 10
        await self.run_program()
        self.assertEqual(self.last()["status"], "skipped")
        self.coordinator.async_start_channel.assert_not_awaited()

    async def test_storage_failure_prevents_publish(self):
        self.manager.store.async_save.side_effect = OSError("disk unavailable")
        with self.assertRaises(OSError):
            await self.run_program()
        self.coordinator.async_start_channel.assert_not_awaited()

    async def test_passive_chn_confirmation_updates_persisted_program_result(self):
        receipt = p.ChannelCommandReceipt(1, True, "main", 0, self.now.isoformat(), asyncio.get_running_loop().create_future())
        self.coordinator.async_start_channel.return_value = receipt
        await self.run_program()
        receipt.status, receipt.reason = "confirmed", "SENSOR.Chn подтвердил включение канала 1."
        receipt.future.set_result("confirmed")
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        self.assertEqual(self.last()["status"], "confirmed")
        self.assertEqual(self.saved[-1]["stable_id"]["last_result"]["status"], "confirmed")

    async def test_late_confirmation_does_not_overwrite_newer_program_result(self):
        receipt = p.ChannelCommandReceipt(1, True, "main", 0, self.now.isoformat(), asyncio.get_running_loop().create_future())
        self.coordinator.async_start_channel.return_value = receipt
        await self.run_program()
        await self.manager._record("stable_id", "skipped", "Новый результат", self.now+timedelta(seconds=1))
        receipt.status, receipt.reason = "confirmed", "SENSOR.Chn"
        receipt.future.set_result("confirmed")
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        self.assertEqual(self.last()["reason"], "Новый результат")

    def test_blueprint_install_preserves_user_changes(self):
        with TemporaryDirectory() as directory:
            p.install_blueprint(directory)
            target = Path(directory) / "blueprints/automation" / p.BLUEPRINT_PATH
            self.assertIn("blueprint:", target.read_text(encoding="utf-8"))
            target.write_text("user edits", encoding="utf-8")
            p.install_blueprint(directory)
            self.assertEqual(target.read_text(encoding="utf-8"), "user edits")
