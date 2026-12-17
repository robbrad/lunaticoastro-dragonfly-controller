"""Lunatico Dragonfly relay and sensor controller, reached directly or through the REST bridge."""

from __future__ import annotations

from homeassistant.const import CONF_HOST, CONF_PORT, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import Connection, create_client
from .const import CONF_CONNECTION
from .coordinator import DragonflyConfigEntry, DragonflyCoordinator, DragonflyRuntimeData
from .options import Options

PLATFORMS = [Platform.BINARY_SENSOR, Platform.COVER, Platform.SWITCH]


async def async_setup_entry(hass: HomeAssistant, entry: DragonflyConfigEntry) -> bool:
    """Set up one Dragonfly."""
    options = Options.from_mapping(entry.options)
    connection = Connection(entry.data.get(CONF_CONNECTION, Connection.DIRECT))
    client = create_client(async_get_clientsession(hass), connection, entry.data[CONF_HOST], entry.data[CONF_PORT])
    coordinator = DragonflyCoordinator(hass, entry, client, options)
    await coordinator.async_config_entry_first_refresh()

    entry.runtime_data = DragonflyRuntimeData(coordinator, options)
    entry.async_on_unload(entry.add_update_listener(_reload_on_change))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: DragonflyConfigEntry) -> bool:
    """Unload a Dragonfly."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def _reload_on_change(hass: HomeAssistant, entry: DragonflyConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)
