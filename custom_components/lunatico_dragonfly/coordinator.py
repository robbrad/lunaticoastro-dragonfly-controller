"""Polls the Dragonfly for every relay and input."""

from __future__ import annotations

import logging
from dataclasses import dataclass

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import DragonflyClient, DragonflyError, DragonflyInfo, DragonflyState
from .const import DOMAIN
from .options import Options

_LOGGER = logging.getLogger(__name__)

type DragonflyConfigEntry = ConfigEntry[DragonflyRuntimeData]


@dataclass(frozen=True, slots=True)
class DragonflyRuntimeData:
    """What the platforms need, kept on the config entry."""

    coordinator: DragonflyCoordinator
    options: Options


class DragonflyCoordinator(DataUpdateCoordinator[DragonflyState]):
    """Reads the Dragonfly's relays and inputs on an interval."""

    config_entry: DragonflyConfigEntry
    # Read once at set-up; reload the integration after relabelling relays in the Dragonfly.
    info: DragonflyInfo

    def __init__(
        self, hass: HomeAssistant, entry: DragonflyConfigEntry, client: DragonflyClient, options: Options
    ) -> None:
        """Poll client every options.scan_interval."""
        super().__init__(hass, _LOGGER, config_entry=entry, name=DOMAIN, update_interval=options.scan_interval)
        self.client = client

    async def _async_setup(self) -> None:
        try:
            self.info = await self.client.get_info()
        except DragonflyError as error:
            raise UpdateFailed(str(error)) from error

    async def _async_update_data(self) -> DragonflyState:
        try:
            return await self.client.get_state()
        except DragonflyError as error:
            raise UpdateFailed(str(error)) from error
