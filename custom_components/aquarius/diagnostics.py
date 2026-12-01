"""Diagnostics without credentials, addresses, payloads, or channel names."""

import time

from .const import VERSION
from .capabilities import pressure_sensor_mode


async def async_get_config_entry_diagnostics(hass, entry) -> dict:
    coordinator = entry.runtime_data
    now = time.monotonic()
    return {
        "version": VERSION,
        "configured_channels": coordinator.channel_count,
        "pump_channel": coordinator.pump_channel,
        "online": coordinator.online,
        "availability_source": "LWT",
        "measurements_source": "SENSOR",
        "is_30_channel": coordinator.is_30_channel,
        "diag_byte": coordinator.value("diag_byte"),
        "has_water_sensors": coordinator.has_water_sensors,
        "pressure_sensor_mode": pressure_sensor_mode(entry.options, entry.data),
        "has_pressure_sensor": coordinator.has_pressure_sensor,
        "pending_channel_confirmations": len(coordinator.commands.pending),
        "brokers": [
            {
                "role": "primary" if index == 0 else "reserve",
                "connected": broker.connected,
                "lwt_online": broker.online,
                "last_live_seconds_ago": None if broker.live_at is None else round(now - broker.live_at, 1),
                "has_channel_state": "channels" in broker.values,
            }
            for index, broker in enumerate(coordinator.state.brokers.values())
        ],
    }
