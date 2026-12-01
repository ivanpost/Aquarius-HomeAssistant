"""Availability, rain, pause, alarm, and optional pump indication."""

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity, BinarySensorEntityDescription
from homeassistant.const import EntityCategory

from .entity import AquariusEntity

SENSORS = (
    BinarySensorEntityDescription(key="online", translation_key="online", device_class=BinarySensorDeviceClass.CONNECTIVITY, entity_category=EntityCategory.DIAGNOSTIC),
    BinarySensorEntityDescription(key="rain", translation_key="rain", device_class=BinarySensorDeviceClass.MOISTURE),
    BinarySensorEntityDescription(key="paused", translation_key="paused", icon="mdi:pause-circle-outline"),
    BinarySensorEntityDescription(key="problem", translation_key="problem", device_class=BinarySensorDeviceClass.PROBLEM),
)


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    coordinator = entry.runtime_data
    descriptions = list(SENSORS)
    if coordinator.pump_channel:
        descriptions.append(BinarySensorEntityDescription(key="pump", translation_key="pump", icon="mdi:pump"))
    async_add_entities(AquariusBinarySensor(coordinator, description) for description in descriptions)


class AquariusBinarySensor(AquariusEntity, BinarySensorEntity):
    def __init__(self, coordinator, description: BinarySensorEntityDescription) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def is_on(self) -> bool | None:
        key = self.entity_description.key
        if key == "online":
            return self.coordinator.online
        if key == "problem":
            alarm = self.coordinator.value("alarm")
            return None if alarm is None else alarm != 0
        if key == "pump":
            return self.coordinator.state.channel_on(self.coordinator.pump_channel)
        return self.coordinator.value(key)

    @property
    def available(self) -> bool:
        if self.entity_description.key == "online":
            return True
        return super().available and self.is_on is not None
