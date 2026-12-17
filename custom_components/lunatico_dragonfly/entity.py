"""Shared base for the Dragonfly's entities."""

from __future__ import annotations

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import DragonflyError
from .const import DOMAIN, MANUFACTURER, MODEL
from .coordinator import DragonflyConfigEntry, DragonflyCoordinator


class DragonflyEntity(CoordinatorEntity[DragonflyCoordinator]):
    """An entity on the Dragonfly device."""

    _attr_has_entity_name = True

    def __init__(self, entry: DragonflyConfigEntry, key: str) -> None:
        """Create an entity whose unique id is the entry's id plus key."""
        coordinator = entry.runtime_data.coordinator
        super().__init__(coordinator)
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            manufacturer=MANUFACTURER,
            model=MODEL,
            sw_version=coordinator.info.firmware,
            configuration_url=coordinator.client.configuration_url,
        )

    async def _set_relay(self, index: int, *, energised: bool) -> None:
        """Change a relay, turning a failure into an error the user sees."""
        try:
            await self.coordinator.client.set_relay(index, energised=energised)
        except DragonflyError as error:
            action = "energise" if energised else "release"
            raise HomeAssistantError(f"Could not {action} Dragonfly relay {index}: {error}") from error


def display_name(name: str, fallback: str) -> str:
    """Turn a Dragonfly label such as 'roof_control_open' into 'Roof control open'."""
    words = name.replace("_", " ").strip()
    return words[:1].upper() + words[1:] if words else fallback


def remove_entity(hass: HomeAssistant, entry: DragonflyConfigEntry, platform: str, key: str) -> None:
    """Remove an entity that the current options no longer create."""
    registry = er.async_get(hass)
    if entity_id := registry.async_get_entity_id(platform, DOMAIN, f"{entry.entry_id}_{key}"):
        registry.async_remove(entity_id)
