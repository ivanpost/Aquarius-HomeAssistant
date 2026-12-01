"""UI setup for the standard Aquarius service or a user's own broker."""

from __future__ import annotations

import asyncio
import ssl
import uuid

import aiomqtt
import voluptuous as vol

from homeassistant import config_entries
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_PORT, CONF_SSL, CONF_USERNAME
from homeassistant.core import callback
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.selector import SelectSelector

from .const import (
    CONF_CHANNEL_COUNT, CONF_CONTROLLER_ID, CONF_DEFAULT_MINUTES, CONF_PREFIX, CONF_PRESSURE_SENSOR_MODE,
    CONF_PUMP_CHANNEL, CONF_RESERVE_HOST, DEFAULT_HOST, DEFAULT_MINUTES,
    DEFAULT_PORT, DEFAULT_RESERVE_HOST, DOMAIN, PRESSURE_SENSOR_MODES,
)
from .capabilities import pressure_sensor_mode
from .protocol import controller_id, topic_prefix

PRESSURE_SELECTOR = SelectSelector({"options": list(PRESSURE_SENSOR_MODES), "translation_key": "pressure_sensor_mode", "mode": "dropdown"})


def _host(value: str) -> str:
    value = value.strip().lower()
    if not value or any(character.isspace() or character in "/\\@?#\0" for character in value):
        raise vol.Invalid("invalid MQTT hostname")
    return value


def _connection_schema(defaults: dict, include_id: bool = True) -> vol.Schema:
    fields = {}
    if include_id:
        fields[vol.Required(CONF_CONTROLLER_ID, default=defaults.get(CONF_CONTROLLER_ID, ""))] = cv.string
    fields.update({
        vol.Required(CONF_HOST, default=defaults.get(CONF_HOST, DEFAULT_HOST)): _host,
        vol.Required(CONF_PORT, default=defaults.get(CONF_PORT, DEFAULT_PORT)): vol.All(vol.Coerce(int), vol.Range(min=1, max=65535)),
        vol.Optional(CONF_USERNAME, default=defaults.get(CONF_USERNAME, "")): cv.string,
        vol.Optional(CONF_PASSWORD, default=defaults.get(CONF_PASSWORD, "")): cv.string,
        vol.Optional(CONF_PREFIX, default=defaults.get(CONF_PREFIX, "")): cv.string,
        vol.Optional(CONF_SSL, default=defaults.get(CONF_SSL, False)): bool,
        vol.Optional(CONF_RESERVE_HOST, default=defaults.get(CONF_RESERVE_HOST, "")): cv.string,
        vol.Required(CONF_CHANNEL_COUNT, default=defaults.get(CONF_CHANNEL_COUNT, 10)): vol.In([6, 10, 30]),
        vol.Optional(CONF_PRESSURE_SENSOR_MODE, default=pressure_sensor_mode({}, defaults)): PRESSURE_SELECTOR,
    })
    if not include_id:
        fields = {key: value for key, value in fields.items() if key.schema not in (CONF_CHANNEL_COUNT, CONF_PRESSURE_SENSOR_MODE)}
    return vol.Schema(fields)


def _normalise(data: dict, standard: bool) -> dict:
    result = dict(data)
    identity = controller_id(result[CONF_CONTROLLER_ID])
    result[CONF_CONTROLLER_ID] = identity
    result.setdefault(CONF_PRESSURE_SENSOR_MODE, pressure_sensor_mode({}, result))
    if standard:
        result.update({CONF_HOST: DEFAULT_HOST, CONF_RESERVE_HOST: DEFAULT_RESERVE_HOST, CONF_PORT: DEFAULT_PORT, CONF_USERNAME: identity, CONF_PREFIX: f"{identity}/", CONF_SSL: False})
    else:
        result[CONF_HOST] = _host(result[CONF_HOST])
        result[CONF_PREFIX] = topic_prefix(result.get(CONF_PREFIX) or identity)
        reserve = result.get(CONF_RESERVE_HOST, "").strip()
        result[CONF_RESERVE_HOST] = _host(reserve) if reserve else ""
    return result


async def _check_brokers(hass, data: dict) -> str | None:
    """A controller can be offline; the broker credentials must work.

    Only connect and subscribe here. No hardware commands during setup.
    """
    context = await hass.async_add_executor_job(ssl.create_default_context) if data.get(CONF_SSL) else None

    async def check(host: str) -> str | None:
        try:
            async with asyncio.timeout(12):
                async with aiomqtt.Client(
                    hostname=host, port=data[CONF_PORT],
                    username=data.get(CONF_USERNAME) or None,
                    password=data.get(CONF_PASSWORD) or None,
                    tls_context=context,
                    identifier=f"ha_aquarius_setup_{uuid.uuid4().hex[:12]}",
                    timeout=8,
                ) as client:
                    await client.subscribe(data[CONF_PREFIX] + "tele/Aquarius/LWT", qos=0)
                    await client.subscribe(data[CONF_PREFIX] + "tele/Aquarius/SENSOR", qos=0)
            return None
        except aiomqtt.MqttCodeError as err:
            return "invalid_auth" if getattr(err, "rc", None) in (4, 5, 134, 135) else "cannot_connect"
        except (aiomqtt.MqttError, OSError, TimeoutError):
            return "cannot_connect"

    hosts = list(dict.fromkeys(host for host in (data[CONF_HOST], data.get(CONF_RESERVE_HOST)) if host))
    results = await asyncio.gather(*(check(host) for host in hosts))
    if None in results:
        return None
    return "invalid_auth" if "invalid_auth" in results else "cannot_connect"


class AquariusConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        return AquariusOptionsFlow()

    async def async_step_user(self, user_input=None):
        return self.async_show_menu(step_id="user", menu_options=["standard", "custom"])

    async def async_step_standard(self, user_input=None):
        errors = {}
        if user_input is not None:
            try:
                data = _normalise(user_input, True)
            except ValueError:
                errors[CONF_CONTROLLER_ID] = "invalid_controller_id"
            else:
                await self.async_set_unique_id(data[CONF_CONTROLLER_ID])
                self._abort_if_unique_id_configured()
                if error := await _check_brokers(self.hass, data):
                    errors["base"] = error
                else:
                    return self.async_create_entry(title=f"Aquarius {data[CONF_CONTROLLER_ID]}", data=data)
        schema = vol.Schema({
            vol.Required(CONF_CONTROLLER_ID): cv.string,
            vol.Required(CONF_PASSWORD): vol.All(cv.string, vol.Length(min=1)),
            vol.Required(CONF_CHANNEL_COUNT, default=10): vol.In([6, 10, 30]),
            vol.Optional(CONF_PRESSURE_SENSOR_MODE, default="auto"): PRESSURE_SELECTOR,
        })
        return self.async_show_form(step_id="standard", data_schema=schema, errors=errors)

    async def async_step_custom(self, user_input=None):
        return await self._custom_form(user_input, False)

    async def async_step_reconfigure(self, user_input=None):
        return await self._custom_form(user_input, True)

    async def _custom_form(self, user_input, reconfigure: bool):
        entry = self._get_reconfigure_entry() if reconfigure else None
        defaults = dict(entry.data) if entry else {}
        errors = {}
        if user_input is not None:
            values = {**defaults, **user_input}
            try:
                data = _normalise(values, False)
            except (ValueError, vol.Invalid):
                errors["base"] = "invalid_settings"
            else:
                if not reconfigure:
                    await self.async_set_unique_id(data[CONF_CONTROLLER_ID])
                    self._abort_if_unique_id_configured()
                if error := await _check_brokers(self.hass, data):
                    errors["base"] = error
                elif reconfigure:
                    return self.async_update_reload_and_abort(entry, data_updates=data)
                else:
                    return self.async_create_entry(title=f"Aquarius {data[CONF_CONTROLLER_ID]}", data=data)
            defaults.update(user_input)
        return self.async_show_form(step_id="reconfigure" if reconfigure else "custom", data_schema=_connection_schema(defaults, not reconfigure), errors=errors)


class AquariusOptionsFlow(config_entries.OptionsFlow):
    async def async_step_init(self, user_input=None):
        errors = {}
        if user_input is not None:
            pump = int(user_input[CONF_PUMP_CHANNEL])
            channels = user_input[CONF_CHANNEL_COUNT]
            if pump and (channels, pump) not in ((10, 10), (30, 31)):
                errors["base"] = "invalid_pump"
            else:
                return self.async_create_entry(title="", data=user_input)
        current = self.config_entry.options
        schema = vol.Schema({
            vol.Required(CONF_CHANNEL_COUNT, default=current.get(CONF_CHANNEL_COUNT, self.config_entry.data[CONF_CHANNEL_COUNT])): vol.In([6, 10, 30]),
            vol.Required(CONF_DEFAULT_MINUTES, default=current.get(CONF_DEFAULT_MINUTES, DEFAULT_MINUTES)): vol.All(vol.Coerce(int), vol.Range(min=1, max=999)),
            vol.Required(CONF_PUMP_CHANNEL, default=current.get(CONF_PUMP_CHANNEL, 0)): vol.In({0: "Нет отдельного канала насоса", 10: "Насос на канале 10", 31: "Насос на канале 31"}),
            vol.Required(CONF_PRESSURE_SENSOR_MODE, default=pressure_sensor_mode(current, self.config_entry.data)): PRESSURE_SELECTOR,
        })
        return self.async_show_form(step_id="init", data_schema=schema, errors=errors)
