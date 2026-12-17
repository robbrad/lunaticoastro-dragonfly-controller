"""A switch for each Dragonfly relay."""

from __future__ import annotations

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import DragonflyConfigEntry
from .entity import DragonflyEntity, display_name, remove_entity


async def async_setup_entry(
    hass: HomeAssistant, entry: DragonflyConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    """Add a switch per relay, except the roof's buttons, which only the cover may press."""
    data = entry.runtime_data
    roof_relays = data.options.roof.relays if data.options.roof else ()
    for index in roof_relays:
        remove_entity(hass, entry, Platform.SWITCH, _key(index))
    async_add_entities(
        DragonflyRelaySwitch(entry, index, name)
        for index, name in enumerate(data.coordinator.info.relay_names)
        if index not in roof_relays
    )


def _key(index: int) -> str:
    return f"relay_{index}"


class DragonflyRelaySwitch(DragonflyEntity, SwitchEntity):
    """On while the relay is energised."""

    def __init__(self, entry: DragonflyConfigEntry, index: int, name: str) -> None:
        """Create the switch for relay index, named after its label in the Dragonfly."""
        super().__init__(entry, _key(index))
        self._index = index
        self._attr_name = display_name(name, f"Relay {index + 1}")
        # Unlabelled relays are usually not wired to anything.
        self._attr_entity_registry_enabled_default = bool(name)

    @property
    def is_on(self) -> bool:
        """Whether the relay is energised."""
        return self.coordinator.data.relays[self._index]

    async def async_turn_on(self, **kwargs: object) -> None:
        """Energise the relay."""
        await self._set_relay(self._index, energised=True)
        await self.coordinator.async_refresh()

    async def async_turn_off(self, **kwargs: object) -> None:
        """Release the relay."""
        await self._set_relay(self._index, energised=False)
        await self.coordinator.async_refresh()
