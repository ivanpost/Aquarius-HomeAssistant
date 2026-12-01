"""Manual channel switches. State always comes from the controller."""

from homeassistant.components.switch import SwitchEntity

from .entity import AquariusEntity


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    async_add_entities(AquariusChannel(entry.runtime_data, channel) for channel in entry.runtime_data.channels)


class AquariusChannel(AquariusEntity, SwitchEntity):
    _attr_icon = "mdi:water"

    def __init__(self, coordinator, channel: int) -> None:
        super().__init__(coordinator, f"channel_{channel}")
        self.channel = channel

    @property
    def name(self) -> str:
        return self.coordinator.channel_name(self.channel)

    @property
    def is_on(self) -> bool | None:
        return self.coordinator.state.channel_on(self.channel)

    @property
    def extra_state_attributes(self) -> dict:
        attributes = {"controller_id": self.coordinator.controller_id, "channel": self.channel, "manual_minutes": self.coordinator.durations[self.channel]}
        if receipt := self.coordinator.commands.last.get(self.channel):
            attributes.update(last_command_at=receipt.at, last_command_target="on" if receipt.on else "off",
                              last_command_status=receipt.status, last_command_reason=receipt.reason)
        return attributes

    @property
    def available(self) -> bool:
        return super().available and self.is_on is not None

    async def async_turn_on(self, **kwargs) -> None:
        await self.coordinator.async_start_channel(self.channel, self.coordinator.durations[self.channel])

    async def async_turn_off(self, **kwargs) -> None:
        await self.coordinator.async_stop_channel(self.channel)
