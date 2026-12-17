"""Lunatico Dragonfly relay and sensor controller, reached directly or through the REST bridge."""

from __future__ import annotations

from pathlib import Path

from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.const import CONF_HOST, CONF_PORT, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.typing import ConfigType
from homeassistant.loader import async_get_integration

from .api import Connection, create_client
from .const import CONF_CONNECTION, DOMAIN
from .coordinator import DragonflyConfigEntry, DragonflyCoordinator, DragonflyRuntimeData
from .options import Options

PLATFORMS = [Platform.BINARY_SENSOR, Platform.COVER, Platform.SWITCH]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

CARD_URL = f"/{DOMAIN}/dragonfly-card.js"
CARD_FILE = Path(__file__).parent / "frontend" / "dragonfly-card.js"


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Serve the dashboard card, and load it into every dashboard."""
    await hass.http.async_register_static_paths([StaticPathConfig(CARD_URL, str(CARD_FILE), cache_headers=False)])
    # Without the frontend there are no dashboards to load it into.
    if "frontend" in hass.config.components:
        integration = await async_get_integration(hass, DOMAIN)
        # The version in the address makes browsers fetch the new card after an update.
        add_extra_js_url(hass, f"{CARD_URL}?v={integration.version}")
    return True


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
