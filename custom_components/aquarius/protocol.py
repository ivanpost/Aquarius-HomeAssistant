"""Aquarius protocol, independent of Home Assistant and the network.

Commands: Aquarius Ai Protocol.bas. AVR readings: SENSOR JSON only.
ESP firmware and Wi-Fi diagnostics: PARAM JSON.
Only manual operation (002) and pause (007) are published. No read requests.
"""

from __future__ import annotations

import json
import math
import re

HEAD = "1.2.3.4.3.2.1"
TAIL = "9.8.7.6.7.8.9"


def controller_id(value: str) -> str:
    """Normalize the three hexadecimal digits used by Aquarius Ai."""
    result = value.strip().upper()
    if not re.fullmatch(r"[0-9A-F]{3}", result):
        raise ValueError("controller_id must contain three hexadecimal digits")
    return result


def topic_prefix(value: str) -> str:
    """Accept a concrete topic prefix, never a subscription wildcard."""
    result = value.strip().strip("/")
    if not result or any(c in result for c in ("+", "#", "\0")):
        raise ValueError("invalid MQTT topic prefix")
    return result + "/"


def _integer(value: object, minimum: int, maximum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError("an integer is required")
    if not minimum <= value <= maximum:
        raise ValueError(f"value must be between {minimum} and {maximum}")
    return value


def _command(data: list[int]) -> str:
    checksum = sum(data)
    fields = [*data, checksum // 256, checksum % 256]
    return f".{HEAD}." + ".".join(map(str, fields)) + f".{TAIL}.9."


def manual_command(channel: int, minutes: int) -> str:
    """002: minutes are timed by the controller; zero stops one channel."""
    _integer(channel, 1, 30)
    _integer(minutes, 0, 999)
    return _command([0, 0, 2, channel, minutes // 256, minutes % 256])


def pause_command(minutes: int) -> str:
    """007: one minute is the app's stop-all action; zero resumes."""
    _integer(minutes, 0, 65535)
    return _command([0, 0, 7, minutes // 256, minutes % 256])


def _number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        return None
    try:
        result = float(value)
    except (ValueError, OverflowError):
        return None
    return result if math.isfinite(result) else None


def _bounded_int(value: object, lo: int, hi: int) -> int | None:
    number = _number(value)
    if number is None or not number.is_integer() or not lo <= number <= hi:
        return None
    return int(number)


def _temperature(value: object) -> int | None:
    result = _bounded_int(value, -128, 255)
    # ESP JSON can already contain the signed form of the missing-sensor byte.
    if result is None or result in (156, -100):
        return None
    return result - 256 if result >= 128 else result


def _object(payload: str) -> dict:
    if len(payload) > 16384:
        raise ValueError("JSON payload too large")
    try:
        result = json.loads(payload)
    except (ValueError, RecursionError) as err:
        raise ValueError("invalid JSON") from err
    if not isinstance(result, dict):
        raise ValueError("expected a JSON object")
    return result


def parse_sensor(payload: str) -> dict[str, object]:
    """Decode the JSON topic already used by the existing HA YAML files."""
    message = _object(payload)
    result: dict[str, object] = {}
    for source, target, maximum in (
        ("Chn", "channels", 2**32 - 1),
        ("Pau", "paused", 1),
        ("Alarm", "alarm", 255),
        ("DiagByte", "diag_byte", 255),
    ):
        if source in message:
            value = _bounded_int(message[source], 0, maximum)
            if value is not None:
                result[target] = bool(value) if target == "paused" else value
    if isinstance(message.get("AvrTime"), str):
        result["clock"] = message["AvrTime"][:100]
    sensors = message.get("Sens", {})
    if not isinstance(sensors, dict):
        return result
    for source, target in (("Temp1", "temperature_1"), ("Temp2", "temperature_2")):
        if source in sensors:
            result[target] = _temperature(sensors[source])
    if "Rain" in sensors:
        rain = _bounded_int(sensors["Rain"], 0, 1)
        result["rain"] = None if rain is None else bool(rain)
    for source, target, divisor, maximum in (
        ("Press", "pressure", 10, float("inf")),
        ("WSpd", "flow", 1, float("inf")),
        ("Ms1", "moisture_1", 1, 100),
        ("Ms2", "moisture_2", 1, 100),
    ):
        if source in sensors:
            value = _number(sensors[source])
            result[target] = value / divisor if value is not None and 0 <= value <= maximum else None
    # ESP publishes Current in mA and Voltage in tenths of a volt (already
    # decoded from the AVR bytes). 100 is the no-power-sensor sentinel.
    if "Voltage" in message or "Current" in message:
        voltage = _number(message.get("Voltage"))
        current = _number(message.get("Current"))
        installed = voltage is not None and voltage > 100
        result["voltage"] = voltage / 10 if installed else None
        result["current"] = current / 1000 if installed and current is not None and current >= 0 else None
    return result


def parse_firmware(payload: str) -> dict[str, object]:
    """PARAM supplies firmware and ESP Wi-Fi diagnostics, never AVR readings."""
    message = _object(payload)
    result: dict[str, object] = {}
    for source, target in (("AvrVer", "avr_version"), ("EspVer", "esp_version")):
        if source in message:
            version = _bounded_int(message[source], 1, 254)
            if version is not None:
                result[target] = str(version)
    if "RSSI" in message:
        result["rssi"] = _bounded_int(message["RSSI"], -127, 0)
    return result


def parse_names(payload: str, first_channel: int) -> tuple[int, dict[int, str]]:
    """Read app names; never write names back to the controller or broker."""
    parts = payload.split("|")
    limit = 10 if first_channel == 1 else 20
    if len(payload) > 8192 or not 2 <= len(parts) <= limit + 1:
        raise ValueError("invalid channel names")
    timestamp = _bounded_int(parts[0], 0, 2**63 - 1)
    if timestamp is None:
        raise ValueError("invalid names timestamp")
    return timestamp, {first_channel + i: name.strip()[:100] for i, name in enumerate(parts[1:]) if name.strip()}
