"""Aquarius manual irrigation and telemetry integration."""

from __future__ import annotations

import ssl
from pathlib import Path

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry
from homeassistant.components import frontend
from homeassistant.components.http import StaticPathConfig
from homeassistant.const import CONF_SSL, Platform
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv

from .const import CONF_CONTROLLER_ID, DOMAIN, VERSION
from .coordinator import AquariusCoordinator
from .protocol import controller_id
from .programs import async_setup_programs

PLATFORMS = [Platform.SENSOR, Platform.BINARY_SENSOR, Platform.SWITCH, Platform.NUMBER, Platform.BUTTON]
type AquariusConfigEntry = ConfigEntry[AquariusCoordinator]


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    await hass.http.async_register_static_paths([
        StaticPathConfig("/aquarius/aquarius-strategy.js", str(Path(__file__).parent / "frontend" / "aquarius-strategy.js"), True),
    ])
    frontend.add_extra_js_url(hass, f"/aquarius/aquarius-strategy.js?v={VERSION}")
    await async_setup_programs(hass)

    async def start_channel(call: ServiceCall) -> None:
        wanted = controller_id(call.data[CONF_CONTROLLER_ID])
        entry = next((entry for entry in hass.config_entries.async_entries(DOMAIN) if entry.data[CONF_CONTROLLER_ID] == wanted), None)
        if entry is None or not getattr(entry, "runtime_data", None):
            raise HomeAssistantError("Контроллер Aquarius не добавлен или интеграция не загружена.")
        await entry.runtime_data.async_start_channel(call.data["channel"], call.data["minutes"])

    hass.services.async_register(
        DOMAIN,
        "start_channel",
        start_channel,
        schema=vol.Schema({
            vol.Required(CONF_CONTROLLER_ID): vol.All(cv.string, controller_id),
            vol.Required("channel"): vol.All(cv.positive_int, vol.Range(min=1, max=30)),
            vol.Required("minutes"): vol.All(cv.positive_int, vol.Range(min=1, max=999)),
        }),
    )
    return True


async def async_setup_entry(hass: HomeAssistant, entry: AquariusConfigEntry) -> bool:
    context = await hass.async_add_executor_job(ssl.create_default_context) if entry.data.get(CONF_SSL) else None
    coordinator = AquariusCoordinator(hass, entry, context)
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    coordinator.start()
    return True


async def _async_reload(hass: HomeAssistant, entry: AquariusConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: AquariusConfigEntry) -> bool:
    if await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        await entry.runtime_data.async_stop()
        return True
    return False
