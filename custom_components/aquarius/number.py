"""Per-channel manual duration, stored in HA and sent only on start."""

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.const import UnitOfTime
from homeassistant.helpers.restore_state import RestoreEntity

from .entity import AquariusEntity


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    async_add_entities(AquariusDuration(entry.runtime_data, channel) for channel in entry.runtime_data.channels)


class AquariusDuration(AquariusEntity, RestoreEntity, NumberEntity):
    _attr_native_min_value = 1
    _attr_native_max_value = 999
    _attr_native_step = 1
    _attr_native_unit_of_measurement = UnitOfTime.MINUTES
    _attr_mode = NumberMode.BOX
    _attr_icon = "mdi:timer-outline"

    def __init__(self, coordinator, channel: int) -> None:
        super().__init__(coordinator, f"channel_{channel}_duration")
        self.channel = channel

    @property
    def name(self) -> str:
        return f"{self.coordinator.channel_name(self.channel)}: время запуска"

    @property
    def available(self) -> bool:
        return True  # Editing this value is a local HA setting.

    @property
    def native_value(self) -> float:
        return self.coordinator.durations[self.channel]

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        if (previous := await self.async_get_last_state()) is not None:
            try:
                value = float(previous.state)
                if value.is_integer() and 1 <= value <= 999:
                    self.coordinator.durations[self.channel] = int(value)
            except (ValueError, OverflowError):
                pass

    async def async_set_native_value(self, value: float) -> None:
        if not float(value).is_integer() or not 1 <= value <= 999:
            raise ValueError("Manual duration must be an integer from 1 to 999")
        self.coordinator.durations[self.channel] = int(value)
        self.coordinator.async_set_updated_data(self.coordinator.state)
