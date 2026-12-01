"""Common device identity and push updates."""

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN
from .coordinator import AquariusCoordinator


class AquariusEntity(CoordinatorEntity[AquariusCoordinator]):
    _attr_has_entity_name = True

    def __init__(self, coordinator: AquariusCoordinator, key: str) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{coordinator.controller_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, coordinator.controller_id)},
            manufacturer="Hi-Garden",
            model=f"Aquarius {coordinator.channel_count} channels",
            name=f"Aquarius {coordinator.controller_id}",
        )

    @property
    def available(self) -> bool:
        return self.coordinator.online
