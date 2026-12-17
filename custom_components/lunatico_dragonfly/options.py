"""The integration's options, parsed once from the config entry."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import timedelta
from enum import StrEnum

from .const import (
    CONF_BUTTON_MODE,
    CONF_CLOSE_RELAY,
    CONF_CLOSED_SENSOR,
    CONF_MOVE_REQUIRES_ON,
    CONF_OPEN_BLOCKED_BY,
    CONF_OPEN_RELAY,
    CONF_OPEN_SENSOR,
    CONF_PULSE_SECONDS,
    CONF_ROOF,
    CONF_SCAN_INTERVAL,
    CONF_TRAVEL_TIMEOUT,
    DEFAULT_PULSE_SECONDS,
    DEFAULT_SCAN_INTERVAL_SECONDS,
    DEFAULT_TRAVEL_TIMEOUT_SECONDS,
)


class ButtonMode(StrEnum):
    """How the roof controller's buttons want to be pressed."""

    # A short press starts the move, like a garage door opener.
    PULSE = "pulse"
    # Pressed for the whole move, and released when the limit switch is reached.
    HOLD_UNTIL_LIMIT = "hold_until_limit"
    # Pressed and left pressed, until the roof is sent the other way or stopped.
    HOLD = "hold"


@dataclass(frozen=True, slots=True)
class RoofConfig:
    """Which relays and limit switches make up the roll-off roof, and when it may move."""

    # The same relay for both means one button that starts whichever move is next.
    open_relay: int
    close_relay: int
    open_sensor: int
    closed_sensor: int
    button_mode: ButtonMode
    pulse_seconds: float
    travel_timeout: timedelta
    # Entities that must all be on before the roof moves either way, e.g. "mount parked".
    move_requires_on: tuple[str, ...]
    # Entities that stop the roof opening (but never closing) while on, e.g. "raining".
    open_blocked_by: tuple[str, ...]

    @property
    def relays(self) -> tuple[int, ...]:
        """The roof's button relays: one for a single-button roof, else open then close."""
        return tuple(dict.fromkeys((self.open_relay, self.close_relay)))

    @property
    def single_button(self) -> bool:
        """Whether one relay both opens and closes."""
        return self.open_relay == self.close_relay


@dataclass(frozen=True, slots=True)
class Options:
    """Everything the options flow stores."""

    scan_interval: timedelta
    roof: RoofConfig | None

    @classmethod
    def from_mapping(cls, options: Mapping[str, object]) -> Options:
        """Parse a config entry's options, filling in defaults."""
        roof = options.get(CONF_ROOF)
        return cls(
            scan_interval=timedelta(seconds=_number(options, CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL_SECONDS)),
            roof=_roof(roof) if isinstance(roof, Mapping) else None,
        )


def _roof(roof: Mapping[str, object]) -> RoofConfig:
    return RoofConfig(
        open_relay=int(_number(roof, CONF_OPEN_RELAY)),
        close_relay=int(_number(roof, CONF_CLOSE_RELAY)),
        open_sensor=int(_number(roof, CONF_OPEN_SENSOR)),
        closed_sensor=int(_number(roof, CONF_CLOSED_SENSOR)),
        button_mode=ButtonMode(roof.get(CONF_BUTTON_MODE, ButtonMode.HOLD_UNTIL_LIMIT)),
        pulse_seconds=_number(roof, CONF_PULSE_SECONDS, DEFAULT_PULSE_SECONDS),
        travel_timeout=timedelta(seconds=_number(roof, CONF_TRAVEL_TIMEOUT, DEFAULT_TRAVEL_TIMEOUT_SECONDS)),
        move_requires_on=_entity_ids(roof.get(CONF_MOVE_REQUIRES_ON)),
        open_blocked_by=_entity_ids(roof.get(CONF_OPEN_BLOCKED_BY)),
    )


def _number(options: Mapping[str, object], key: str, default: float | None = None) -> float:
    value = options.get(key, default)
    if not isinstance(value, (int, float, str)):
        raise ValueError(f"Option {key!r} is missing or not a number: {value!r}")
    return float(value)


def _entity_ids(value: object) -> tuple[str, ...]:
    return tuple(str(entity_id) for entity_id in value) if isinstance(value, (list, tuple)) else ()
