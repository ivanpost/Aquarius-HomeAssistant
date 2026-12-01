"""One controller, with independent connections to its MQTT brokers."""

from __future__ import annotations

import asyncio
import logging
import ssl
import time
import uuid

import aiomqtt

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_PASSWORD, CONF_PORT, CONF_SSL, CONF_USERNAME
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator

from .const import (
    CONF_CHANNEL_COUNT, CONF_CONTROLLER_ID, CONF_DEFAULT_MINUTES, CONF_PREFIX,
    CONF_PUMP_CHANNEL, CONF_RESERVE_HOST, DEFAULT_MINUTES, DOMAIN,
    COMMAND_CONFIRM_TIMEOUT, TOPICS,
)
from .commands import ChannelCommandReceipt, CommandTracker
from .capabilities import pressure_sensor_enabled, pressure_sensor_mode
from .protocol import manual_command, pause_command
from .state import ControllerState

_LOGGER = logging.getLogger(__name__)


class AquariusCoordinator(DataUpdateCoordinator[ControllerState]):
    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, tls_context: ssl.SSLContext | None) -> None:
        super().__init__(hass, _LOGGER, name=f"Aquarius {entry.data[CONF_CONTROLLER_ID]}")
        self.entry = entry
        self.controller_id = entry.data[CONF_CONTROLLER_ID]
        self.channel_count = entry.options.get(CONF_CHANNEL_COUNT, entry.data[CONF_CHANNEL_COUNT])
        self.pump_channel = int(entry.options.get(CONF_PUMP_CHANNEL, 0))
        self.prefix = entry.data[CONF_PREFIX]
        self.hosts = list(dict.fromkeys(host for host in (entry.data[CONF_HOST], entry.data.get(CONF_RESERVE_HOST)) if host))
        self.state = ControllerState(self.hosts)
        self.durations = {channel: entry.options.get(CONF_DEFAULT_MINUTES, DEFAULT_MINUTES) for channel in self.channels}
        self._tls_context = tls_context
        self._clients: dict[str, aiomqtt.Client] = {}
        self._tasks: list[asyncio.Task] = []
        self._command_lock = asyncio.Lock()
        self.commands = CommandTracker(lambda: self.async_set_updated_data(self.state))
        self.async_set_updated_data(self.state)

    @property
    def channels(self) -> list[int]:
        return [channel for channel in range(1, self.channel_count + 1) if channel != self.pump_channel]

    @property
    def online(self) -> bool:
        return self.state.active_host() is not None

    def value(self, key: str) -> object | None:
        if key == "pressure" and self.has_pressure_sensor is not True:
            return None
        return self.state.value(key)

    @property
    def has_water_sensors(self) -> bool | None:
        return self.state.has_water_sensors

    @property
    def has_pressure_sensor(self) -> bool | None:
        return pressure_sensor_enabled(pressure_sensor_mode(self.entry.options, self.entry.data), self.has_water_sensors)

    @property
    def is_30_channel(self) -> bool | None:
        return self.state.is_30_channel

    def channel_name(self, channel: int) -> str:
        return self.state.names.get(channel, f"Канал {channel}")

    def start(self) -> None:
        for host in self.hosts:
            self._tasks.append(self.entry.async_create_background_task(self.hass, self._broker_loop(host), f"Aquarius {self.controller_id}: MQTT {host}"))

    async def async_stop(self) -> None:
        self.commands.close()
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks.clear()

    async def _broker_loop(self, host: str) -> None:
        delay = 5
        while True:
            try:
                async with aiomqtt.Client(
                    hostname=host,
                    port=self.entry.data[CONF_PORT],
                    username=self.entry.data.get(CONF_USERNAME) or None,
                    password=self.entry.data.get(CONF_PASSWORD) or None,
                    identifier=f"ha_aquarius_{self.controller_id}_{uuid.uuid4().hex[:12]}",
                    tls_context=self._tls_context,
                    keepalive=60,
                    timeout=10,
                ) as client:
                    for suffix in TOPICS:
                        await client.subscribe(self.prefix + suffix, qos=0)
                    self._clients[host] = client
                    self.state.set_connected(host, True)
                    self.async_set_updated_data(self.state)
                    delay = 5
                    async for message in client.messages:
                        topic = str(message.topic)
                        if not topic.startswith(self.prefix) or len(message.payload) > 16384:
                            continue
                        self._receive(host, topic[len(self.prefix):], bytes(message.payload), message.retain)
            except (aiomqtt.MqttError, OSError, TimeoutError):
                # Do not log exception text: broker errors may include user data.
                _LOGGER.debug("Aquarius %s: MQTT connection interrupted", self.controller_id)
            finally:
                self._clients.pop(host, None)
                self.commands.disconnect(host)
                self.state.set_connected(host, False)
                self.async_set_updated_data(self.state)
            await asyncio.sleep(delay)
            delay = min(delay * 2, 60)

    def _receive(self, host: str, suffix: str, payload: bytes, retained: bool) -> None:
        if suffix not in TOPICS:
            return
        try:
            update = self.state.ingest(host, suffix, payload.decode("utf-8"), retained, time.monotonic())
        except (ValueError, UnicodeError):
            _LOGGER.debug("Ignoring invalid Aquarius telemetry")
            return
        broker = self.state.brokers[host]
        if suffix == "tele/Aquarius/SENSOR" and not retained:
            # Only a valid Chn in this very packet can acknowledge a command.
            if "channels" in update:
                self.commands.observe(host, broker.channel_revision, int(update["channels"]), retained)
        elif suffix == "tele/Aquarius/LWT" and broker.online is False:
            self.commands.disconnect(host)
        self.async_set_updated_data(self.state)

    def _check_channel(self, channel: int) -> None:
        if channel not in self.channels or (self.is_30_channel is False and channel > 10):
            raise HomeAssistantError("Канал отсутствует или назначен насосом. Проверьте параметры интеграции.")

    async def _publish_command(self, command: str, channel: int | None = None, on: bool = False) -> ChannelCommandReceipt | None:
        host = self.state.active_host()
        if host is None or host not in self._clients:
            raise HomeAssistantError("Нет подключения Aquarius по LWT=1. Команда не отправлена.")
        receipt = self.commands.begin(host, channel, on, self.state.brokers[host].channel_revision, COMMAND_CONFIRM_TIMEOUT) if channel is not None else None
        try:
            await self._clients[host].publish(self.prefix + "aqua_smart", command, qos=0, retain=False)
        except asyncio.CancelledError:
            if receipt:
                self.commands.finish(receipt, "unconfirmed", "Ожидание публикации прервано. Итог команды неизвестен; повтора не будет.")
            raise
        except (aiomqtt.MqttError, OSError, TimeoutError) as err:
            if receipt:
                self.commands.finish(receipt, "error", "Ошибка публикации MQTT. Команда не повторяется.")
            raise HomeAssistantError("Не удалось отправить команду Aquarius. Проверьте состояние контроллера.") from err
        self.async_set_updated_data(self.state)
        return receipt

    async def async_start_channel(self, channel: int, minutes: int) -> ChannelCommandReceipt:
        async with self._command_lock:
            self._check_channel(channel)
            command = manual_command(channel, minutes)
            if minutes == 0:
                raise HomeAssistantError("Для запуска укажите от 1 до 999 минут.")
            if self.value("paused") is True:
                raise HomeAssistantError("Полив приостановлен. Сначала снимите паузу на контроллере.")
            alarm = self.value("alarm")
            if alarm is not None and alarm != 0:
                raise HomeAssistantError("Контроллер сообщает об ошибке. Устраните её перед запуском.")
            return await self._publish_command(command, channel, True)

    async def async_stop_channel(self, channel: int) -> ChannelCommandReceipt:
        async with self._command_lock:
            self._check_channel(channel)
            return await self._publish_command(manual_command(channel, 0), channel, False)

    async def async_pause(self, minutes: int) -> None:
        async with self._command_lock:
            await self._publish_command(pause_command(minutes))
