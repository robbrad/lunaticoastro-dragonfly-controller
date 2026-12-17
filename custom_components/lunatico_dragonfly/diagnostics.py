"""Diagnostics download for a Dragonfly."""

from __future__ import annotations

from dataclasses import asdict

from homeassistant.core import HomeAssistant

from .coordinator import DragonflyConfigEntry


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: DragonflyConfigEntry) -> dict[str, object]:
    """Return the entry's settings and the last state read. Nothing here is secret."""
    coordinator = entry.runtime_data.coordinator
    return {
        "data": dict(entry.data),
        "options": dict(entry.options),
        "info": asdict(coordinator.info),
        "last_update_success": coordinator.last_update_success,
        "state": asdict(coordinator.data),
    }
