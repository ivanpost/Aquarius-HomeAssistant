"""The app's stop-all and resume operations."""

from homeassistant.components.button import ButtonEntity

from .entity import AquariusEntity


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    async_add_entities([
        AquariusButton(entry.runtime_data, "stop_all", 1),
        AquariusButton(entry.runtime_data, "resume", 0),
    ])


class AquariusButton(AquariusEntity, ButtonEntity):
    def __init__(self, coordinator, key: str, minutes: int) -> None:
        super().__init__(coordinator, key)
        self._attr_translation_key = key
        self._attr_icon = "mdi:stop-circle-outline" if minutes else "mdi:play-circle-outline"
        self.minutes = minutes

    async def async_press(self) -> None:
        await self.coordinator.async_pause(self.minutes)
