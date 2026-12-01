"""Optional entity migration without overwriting an owner's disabled setting."""

from .const import CONF_HAS_PRESSURE_SENSOR, CONF_PRESSURE_SENSOR_MODE, PRESSURE_SENSOR_MODES


def pressure_sensor_mode(options: dict, data: dict) -> str:
    """Keep existing explicit hardware settings; new controllers default to auto."""
    for settings in (options, data):
        if settings.get(CONF_PRESSURE_SENSOR_MODE) in PRESSURE_SENSOR_MODES:
            return settings[CONF_PRESSURE_SENSOR_MODE]
        if isinstance(settings.get(CONF_HAS_PRESSURE_SENSOR), bool):
            return "present" if settings[CONF_HAS_PRESSURE_SENSOR] else "absent"
    return "auto"


def pressure_sensor_enabled(mode: str, reported: bool | None) -> bool | None:
    """DiagByte's explicit absence wins; an owner's absent setting stays absent."""
    if reported is False or mode == "absent":
        return False
    return True if mode == "present" else reported


def optional_sensor(registry, controller_id: str, key: str, enabled: bool | None, integration_disabler) -> bool:
    """Unknown firmware hides new entities but does not churn existing entries."""
    if entity_id := registry.async_get_entity_id("sensor", "aquarius", f"{controller_id}_{key}"):
        existing = registry.async_get(entity_id)
        if enabled is False and existing.disabled_by is None:
            registry.async_update_entity(entity_id, disabled_by=integration_disabler)
        elif enabled is True and existing.disabled_by == integration_disabler:
            registry.async_update_entity(entity_id, disabled_by=None)
    return enabled is True
