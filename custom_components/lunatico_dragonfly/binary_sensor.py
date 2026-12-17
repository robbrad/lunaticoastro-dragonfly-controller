"""A binary sensor for each Dragonfly input."""

from __future__ import annotations

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import DragonflyConfigEntry
from .entity import DragonflyEntity, display_name


async def async_setup_entry(
    hass: HomeAssistant, entry: DragonflyConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    """Add a binary sensor per input."""
    async_add_entities(
        DragonflyInputSensor(entry, index, name)
        for index, name in enumerate(entry.runtime_data.coordinator.info.sensor_names)
    )


class DragonflyInputSensor(DragonflyEntity, BinarySensorEntity):
    """On while the Dragonfly reads the input as active, using the threshold set in the Dragonfly."""

    def __init__(self, entry: DragonflyConfigEntry, index: int, name: str) -> None:
        """Create the binary sensor for input index, named after its label in the Dragonfly."""
        super().__init__(entry, f"sensor_{index}")
        self._index = index
        self._attr_name = display_name(name, f"Sensor {index + 1}")
        # Unlabelled inputs are usually not wired to anything.
        self._attr_entity_registry_enabled_default = bool(name)

    @property
    def is_on(self) -> bool:
        """Whether the input is active."""
        return self.coordinator.data.sensors[self._index]
