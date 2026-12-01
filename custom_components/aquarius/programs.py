"""Bridge standard HA blueprint automations to guarded timed manual starts."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from pathlib import Path
import re
from zoneinfo import ZoneInfo

import voluptuous as vol

from homeassistant.components import automation, websocket_api
from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv, entity_registry as er
from homeassistant.helpers.storage import Store

from .const import CONF_CONTROLLER_ID, DOMAIN
from .schedule import BLUEPRINT_PATH, Program
from .commands import ChannelCommandReceipt

CHANNEL_ID = re.compile(r"^([0-9A-F]{3})_channel_(\d+)$")


def install_blueprint(config_dir: str) -> None:
    """Install the versioned bundled blueprint, without overwriting user edits."""
    destination = Path(config_dir) / "blueprints" / "automation" / BLUEPRINT_PATH
    destination.parent.mkdir(parents=True, exist_ok=True)
    if not destination.exists():
        destination.write_bytes((Path(__file__).parent / "blueprints" / "channel_schedule_v1.yaml").read_bytes())


class AquariusPrograms:
    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self.store = Store(hass, 1, "aquarius.schedule_results")
        self.results: dict[str, dict] = {}
        self._lock = asyncio.Lock()

    def _automation(self, entity_id: str):
        # Same public entity component/raw_config used by HA automation/config.
        component = self.hass.data.get(automation.DATA_COMPONENT)
        entity = component.get_entity(entity_id) if component else None
        if entity is None or entity.referenced_blueprint != BLUEPRINT_PATH:
            raise HomeAssistantError("Программа Aquarius не найдена. Обновите список.")
        return entity

    def _channel(self, entity_id: str):
        entity = er.async_get(self.hass).async_get(entity_id)
        match = CHANNEL_ID.fullmatch(entity.unique_id) if entity and entity.platform == DOMAIN and entity.domain == "switch" else None
        if not match or entity.disabled_by:
            raise HomeAssistantError("Канал Aquarius удалён или отключён в реестре HA.")
        wanted, channel = match[1], int(match[2])
        entry = next((entry for entry in self.hass.config_entries.async_entries(DOMAIN) if entry.data[CONF_CONTROLLER_ID] == wanted), None)
        coordinator = getattr(entry, "runtime_data", None)
        if coordinator is None:
            raise HomeAssistantError("Интеграция контроллера не загружена.")
        coordinator._check_channel(channel)
        return coordinator, channel

    @callback
    def list_programs(self) -> dict:
        now = datetime.now(timezone.utc)
        zone = ZoneInfo(self.hass.config.time_zone)
        programs = []
        for entity_id in automation.automations_with_blueprint(self.hass, BLUEPRINT_PATH):
            entity = self._automation(entity_id)
            state = self.hass.states.get(entity_id)
            key = str(entity.unique_id)
            record = self.results.get(key, {})
            item = {"id": key, "entity_id": entity_id, "name": entity.name,
                    "enabled": state is not None and state.state == "on",
                    "last_result": record.get("last_result"), "next_run": None,
                    "initial_state": (entity.raw_config or {}).get("initial_state")}
            try:
                program = Program.from_config(entity.raw_config)
                item.update(channel_entity=program.channel_entity, weekdays=program.weekdays,
                            start_time=program.start_time.isoformat(), minutes=program.minutes)
                if item["enabled"]:
                    at = program.next_run(now, zone, record.get("last_slot"))
                    item["next_run"] = at.isoformat() if at else None
                try:
                    coordinator, _ = self._channel(program.channel_entity)
                    item["controller_id"] = coordinator.controller_id
                except HomeAssistantError as err:
                    item["warning"] = str(err)
            except (KeyError, TypeError, ValueError):
                item["warning"] = "Некорректные параметры blueprint. Откройте автоматизацию в HA."
            programs.append(item)
        channels = []
        for entity in er.async_get(self.hass).entities.values():
            if entity.platform != DOMAIN or entity.domain != "switch" or entity.disabled_by or entity.hidden_by:
                continue
            try:
                coordinator, channel = self._channel(entity.entity_id)
            except HomeAssistantError:
                continue
            channels.append({"entity_id": entity.entity_id, "controller_id": coordinator.controller_id,
                             "channel": channel, "name": coordinator.channel_name(channel)})
        return {"programs": sorted(programs, key=lambda item: (item["name"] or "", item["id"])),
                "channels": sorted(channels, key=lambda item: (item["controller_id"], item["channel"])),
                "time_zone": self.hass.config.time_zone, "server_time": now.isoformat(),
                "blueprint_path": BLUEPRINT_PATH}

    async def _record(self, key: str, status: str, reason: str, now: datetime, slot: str | None = None) -> None:
        record = self.results.setdefault(key, {})
        if slot is not None:
            record["last_slot"] = slot
        record["last_result"] = {"status": status, "reason": reason, "at": now.isoformat()}
        # Save before publishing. A crash or restart must never replay a start.
        await self.store.async_save(self.results)
        self.hass.bus.async_fire("aquarius_program_result", {"program_id": key})

    async def async_run(self, entity_id: str, scheduled_at: str) -> None:
        async with self._lock:
            entity = self._automation(entity_id)
            key = str(entity.unique_id)
            now = datetime.now(timezone.utc)
            zone = ZoneInfo(self.hass.config.time_zone)
            try:
                program = Program.from_config(entity.raw_config)
            except (KeyError, TypeError, ValueError):
                await self._record(key, "skipped", "Некорректные параметры программы.", now)
                return
            state = self.hass.states.get(entity_id)
            if state is None or state.state != "on":
                await self._record(key, "skipped", "Программа выключена.", now)
                return
            try:
                triggered_at = datetime.fromisoformat(scheduled_at)
            except ValueError:
                triggered_at = None
            if triggered_at is None or not program.due(triggered_at, now, zone):
                await self._record(key, "skipped", "Нет актуального события расписания. Пропущенные и ручные запуски автоматизации не выполняются.", now)
                return
            slot = program.slot(triggered_at.astimezone(zone))
            if self.results.get(key, {}).get("last_slot") == slot:
                return
            try:
                coordinator, channel = self._channel(program.channel_entity)
                if not coordinator.online:
                    reason = "Контроллер не подключён по LWT=1."
                elif coordinator.value("paused") is True:
                    reason = "На контроллере включена пауза."
                elif coordinator.value("alarm") not in (None, 0):
                    reason = "Контроллер сообщает об ошибке."
                elif coordinator.value("channels") is not None and int(coordinator.value("channels")) & (1 << (channel - 1)):
                    reason = "Канал уже включён. Текущий таймер сохранён."
                else:
                    reason = None
            except HomeAssistantError as err:
                reason = str(err)
            if reason:
                await self._record(key, "skipped", reason, now, slot)
                return
            channel_key = f"{coordinator.controller_id}:{channel}"
            # Telemetry is not optimistic: two programs due together can still
            # both see the previous off mask. Suppress that short race as well.
            for record in self.results.values():
                recent = record.get("last_command", {})
                if recent.get("channel") == channel_key:
                    age = (now - datetime.fromisoformat(recent["at"])).total_seconds()
                    if 0 <= age < 15:
                        await self._record(key, "skipped", "Для этого канала только что отправлялась команда другой программы.", now, slot)
                        return
            self.results.setdefault(key, {})["last_command"] = {"channel": channel_key, "at": now.isoformat()}
            await self._record(key, "attempted", "Попытка отправки начата; итог неизвестен. Автоматического повтора не будет.", now, slot)
            try:
                receipt = await coordinator.async_start_channel(channel, program.minutes)
            except HomeAssistantError as err:
                await self._record(key, "error", str(err), now)
                return
            await self._record(key, "published", f"Команда на {program.minutes} мин отправлена. Ожидается подтверждение включения в SENSOR.Chn.", now)
            if isinstance(receipt, ChannelCommandReceipt):
                receipt.future.add_done_callback(lambda future: self.hass.async_create_task(self._record_confirmation(key, slot, now, receipt)))

    async def _record_confirmation(self, key: str, slot: str, at: datetime, receipt: ChannelCommandReceipt) -> None:
        async with self._lock:
            record = self.results.get(key, {})
            # A newer result (or a new schedule occurrence) takes precedence.
            if record.get("last_slot") != slot or record.get("last_result", {}).get("at") != at.isoformat():
                return
            await self._record(key, receipt.status, receipt.reason, at)


async def async_setup_programs(hass: HomeAssistant) -> None:
    await hass.async_add_executor_job(install_blueprint, hass.config.config_dir)
    manager = AquariusPrograms(hass)
    manager.results = await manager.store.async_load() or {}
    hass.data.setdefault(DOMAIN, {})["programs"] = manager

    async def run(call: ServiceCall) -> None:
        await manager.async_run(call.data["program_entity"], call.data["scheduled_at"])

    hass.services.async_register(DOMAIN, "run_program", run, schema=vol.Schema({
        vol.Required("program_entity"): cv.entity_id,
        vol.Required("scheduled_at"): cv.string,
    }))
    websocket_api.async_register_command(hass, websocket_list)


@websocket_api.websocket_command({"type": "aquarius/schedules/list"})
@callback
def websocket_list(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict) -> None:
    connection.send_result(msg["id"], hass.data[DOMAIN]["programs"].list_programs())
