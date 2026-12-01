"""Passive MQTT state: LWT availability, SENSOR readings, firmware metadata."""

from __future__ import annotations

from dataclasses import dataclass, field

from .protocol import parse_names, parse_firmware, parse_sensor


@dataclass
class BrokerState:
    connected: bool = False
    online: bool | None = None
    lwt_at: float | None = None
    live_at: float | None = None
    channel_revision: int = 0
    values: dict[str, object] = field(default_factory=dict)
    updated: dict[str, float] = field(default_factory=dict)

    @property
    def ready(self) -> bool:
        return self.connected and self.online is True


class ControllerState:
    def __init__(self, hosts: list[str]) -> None:
        self.brokers = {host: BrokerState() for host in hosts}
        self.names: dict[int, str] = {}
        self.name_timestamps: dict[int, int] = {}
        self.firmware: dict[str, object] = {}

    def set_connected(self, host: str, connected: bool) -> None:
        broker = self.brokers[host]
        broker.connected = connected
        broker.online = None
        broker.lwt_at = None
        broker.live_at = None
        if connected:
            broker.values.clear()
            broker.updated.clear()

    def active_host(self) -> str | None:
        ready = [host for host, broker in self.brokers.items() if broker.ready]
        # Live SENSOR traffic resolves two LWT=1 routes. Otherwise keep primary
        # preference instead of picking whichever retained message arrived last.
        return max(ready, key=lambda host: self.brokers[host].live_at if self.brokers[host].live_at is not None else float("-inf")) if ready else None

    def ingest(self, host: str, suffix: str, payload: str, retained: bool, now: float) -> dict | None:
        broker = self.brokers[host]
        if suffix == "tele/Aquarius/LWT":
            if payload.strip() in ("0", "1"):
                broker.online = payload.strip() == "1"
                broker.lwt_at = now
                if not broker.online:
                    broker.live_at = None
            return
        if suffix in ("names10", "names30"):
            first = 1 if suffix == "names10" else 11
            timestamp, names = parse_names(payload, first)
            if timestamp >= self.name_timestamps.get(first, -1):
                self.names.update(names)
                self.name_timestamps[first] = timestamp
            return
        if suffix == "tele/Aquarius/SENSOR":
            update = parse_sensor(payload)
            if "channels" in update and not retained:
                broker.live_at = now
                broker.channel_revision += 1
        elif suffix == "tele/Aquarius/PARAM":
            # PARAM supplies firmware and ESP Wi-Fi diagnostics only.
            update = parse_firmware(payload)
            self.firmware.update({key: value for key, value in update.items() if key in ("avr_version", "esp_version")})
        else:
            return
        for key, value in update.items():
            if not retained or key not in broker.values:
                broker.values[key] = value
                broker.updated[key] = now
        return update

    def value(self, key: str) -> object | None:
        host = self.active_host()
        if host is None:
            return None
        broker = self.brokers[host]
        if key in ("avr_version", "esp_version"):
            return self.firmware.get(key)
        if key in ("pressure", "flow") and self.has_water_sensors is False:
            return None
        # SENSOR is published on change. Silence is not a disconnect and does
        # not invalidate its last reported values while LWT remains 1.
        if key in ("moisture_1", "moisture_2"):
            if self.is_30_channel is not True:
                return None
        return broker.values.get(key)

    @property
    def has_water_sensors(self) -> bool | None:
        host = self.active_host()
        diag = self.brokers[host].values.get("diag_byte") if host is not None else None
        return None if diag is None else not bool(int(diag) & 64)

    @property
    def is_30_channel(self) -> bool | None:
        version = self.firmware.get("avr_version")
        return None if version is None else int(version) > 200

    def channel_on(self, channel: int) -> bool | None:
        mask = self.value("channels")
        return None if mask is None else bool(int(mask) & (1 << (channel - 1)))
