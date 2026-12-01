"""Sensor values, decoded in protocol.py using the correct transport format."""

from dataclasses import replace

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorEntityDescription, SensorStateClass
from homeassistant.const import EntityCategory, PERCENTAGE, UnitOfElectricCurrent, UnitOfElectricPotential, UnitOfPressure, UnitOfTemperature, UnitOfVolumeFlowRate
from homeassistant.helpers import entity_registry as er

from .capabilities import optional_sensor
from .entity import AquariusEntity

SENSORS = (
    SensorEntityDescription(key="temperature_1", translation_key="temperature_1", device_class=SensorDeviceClass.TEMPERATURE, native_unit_of_measurement=UnitOfTemperature.CELSIUS, state_class=SensorStateClass.MEASUREMENT),
    SensorEntityDescription(key="temperature_2", translation_key="temperature_2", device_class=SensorDeviceClass.TEMPERATURE, native_unit_of_measurement=UnitOfTemperature.CELSIUS, state_class=SensorStateClass.MEASUREMENT),
    SensorEntityDescription(key="pressure", translation_key="pressure", device_class=SensorDeviceClass.PRESSURE, native_unit_of_measurement=UnitOfPressure.BAR, state_class=SensorStateClass.MEASUREMENT),
    SensorEntityDescription(key="flow", translation_key="flow", device_class=SensorDeviceClass.VOLUME_FLOW_RATE, native_unit_of_measurement=UnitOfVolumeFlowRate.LITERS_PER_MINUTE, state_class=SensorStateClass.MEASUREMENT),
    SensorEntityDescription(key="moisture_1", translation_key="moisture_1", device_class=SensorDeviceClass.MOISTURE, native_unit_of_measurement=PERCENTAGE, state_class=SensorStateClass.MEASUREMENT),
    SensorEntityDescription(key="moisture_2", translation_key="moisture_2", device_class=SensorDeviceClass.MOISTURE, native_unit_of_measurement=PERCENTAGE, state_class=SensorStateClass.MEASUREMENT),
    SensorEntityDescription(key="voltage", translation_key="voltage", device_class=SensorDeviceClass.VOLTAGE, native_unit_of_measurement=UnitOfElectricPotential.VOLT, state_class=SensorStateClass.MEASUREMENT, entity_registry_enabled_default=False),
    SensorEntityDescription(key="current", translation_key="current", device_class=SensorDeviceClass.CURRENT, native_unit_of_measurement=UnitOfElectricCurrent.AMPERE, state_class=SensorStateClass.MEASUREMENT, entity_registry_enabled_default=False),
    SensorEntityDescription(key="alarm", translation_key="alarm", icon="mdi:alert-circle-outline"),
    SensorEntityDescription(key="clock", translation_key="clock", icon="mdi:clock-outline"),
    SensorEntityDescription(key="avr_version", translation_key="avr_version", entity_category=EntityCategory.DIAGNOSTIC),
    SensorEntityDescription(key="esp_version", translation_key="esp_version", entity_category=EntityCategory.DIAGNOSTIC),
    SensorEntityDescription(key="rssi", translation_key="rssi", device_class=SensorDeviceClass.SIGNAL_STRENGTH, native_unit_of_measurement="dBm", state_class=SensorStateClass.MEASUREMENT, entity_category=EntityCategory.DIAGNOSTIC),
)


async def async_setup_entry(hass, entry, async_add_entities) -> None:
    coordinator = entry.runtime_data
    registry = er.async_get(hass)
    def reconcile() -> None:
        for key, enabled in (("pressure", coordinator.has_pressure_sensor), ("flow", coordinator.has_water_sensors), ("moisture_1", coordinator.is_30_channel),
                             ("moisture_2", coordinator.is_30_channel), ("rssi", True), ("cycles", False)):
            optional_sensor(registry, coordinator.controller_id, key, enabled, er.RegistryEntryDisabler.INTEGRATION)

    reconcile()
    entry.async_on_unload(coordinator.async_add_listener(reconcile))
    defaults = {"pressure": coordinator.has_pressure_sensor is True, "flow": coordinator.has_water_sensors is True,
                "moisture_1": coordinator.is_30_channel is True, "moisture_2": coordinator.is_30_channel is True}
    descriptions = [replace(description, entity_registry_enabled_default=defaults[description.key]) if description.key in defaults else description for description in SENSORS]
    async_add_entities(AquariusSensor(entry.runtime_data, description) for description in descriptions)


class AquariusSensor(AquariusEntity, SensorEntity):
    def __init__(self, coordinator, description: SensorEntityDescription) -> None:
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def native_value(self):
        return self.coordinator.value(self.entity_description.key)

    @property
    def available(self) -> bool:
        if self.entity_description.key in ("moisture_1", "moisture_2") and self.coordinator.is_30_channel is not True:
            return False
        return super().available and self.native_value is not None
