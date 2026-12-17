"""A roll-off roof driven by Dragonfly relays and two limit switches.

Where it can, the cover acts on what it reads rather than on what it remembers:
on every poll it looks at the button relays and limit switches, so a held
button is still released at its limit after Home Assistant restarts. Only a
pulsed move has to be remembered, because nothing readable shows it is under way.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Coroutine
from dataclasses import dataclass
from datetime import datetime

from homeassistant.components.cover import CoverEntity, CoverEntityFeature
from homeassistant.const import STATE_OFF, STATE_ON, Platform
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import async_call_later
from homeassistant.util import dt as dt_util

from .const import MOVING_POLL_SECONDS
from .coordinator import DragonflyConfigEntry
from .entity import DragonflyEntity, remove_entity
from .options import ButtonMode, RoofConfig

_LOGGER = logging.getLogger(__name__)

ROOF_KEY = "roof"


async def async_setup_entry(
    hass: HomeAssistant, entry: DragonflyConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    """Add the roof, if one is configured in the options."""
    roof = entry.runtime_data.options.roof
    if roof is None:
        remove_entity(hass, entry, Platform.COVER, ROOF_KEY)
        return
    async_add_entities([DragonflyRoofCover(entry, roof)])


@dataclass(frozen=True, slots=True)
class _Travel:
    """One direction of travel: the button that starts it and the limit switches at each end."""

    name: str
    button: int
    other_button: int
    target_sensor: int
    start_sensor: int


class DragonflyRoofCover(DragonflyEntity, CoverEntity):
    """Presses the roof's buttons, and makes sure they are released again."""

    _attr_translation_key = ROOF_KEY

    def __init__(self, entry: DragonflyConfigEntry, roof: RoofConfig) -> None:
        """Create the roof cover."""
        super().__init__(entry, ROOF_KEY)
        self._roof = roof
        self._opening = _Travel("open", roof.open_relay, roof.close_relay, roof.open_sensor, roof.closed_sensor)
        self._closing = _Travel("close", roof.close_relay, roof.open_relay, roof.closed_sensor, roof.open_sensor)
        self._buttons_are_held = roof.button_mode is not ButtonMode.PULSE
        self._attr_supported_features = CoverEntityFeature.OPEN | CoverEntityFeature.CLOSE
        if self._buttons_are_held:
            # Releasing a held button stops the roof. What stops a pulsed roof depends on its controller.
            self._attr_supported_features |= CoverEntityFeature.STOP
        # A move this entity started that has not reached its limit switch yet.
        self._started: _Travel | None = None
        self._pulse_in_progress = False
        # When the current move must have finished by; None while the roof is still.
        self._move_deadline: datetime | None = None
        self._cancel_deadline_timer: CALLBACK_TYPE | None = None
        self._cancel_moving_poll: CALLBACK_TYPE | None = None
        # One open, close or stop at a time, so two requests can't interleave and press both buttons.
        self._command_lock = asyncio.Lock()

    @property
    def is_closed(self) -> bool:
        """Whether the closed limit switch is reached."""
        return self._sensor(self._roof.closed_sensor)

    @property
    def is_opening(self) -> bool:
        """Whether the roof is on its way to the open limit switch."""
        return self._is_travelling(self._opening)

    @property
    def is_closing(self) -> bool:
        """Whether the roof is on its way to the closed limit switch."""
        return self._is_travelling(self._closing)

    async def async_open_cover(self, **kwargs: object) -> None:
        """Open the roof."""
        async with self._command_lock:
            await self._move(self._opening)

    async def async_close_cover(self, **kwargs: object) -> None:
        """Close the roof."""
        async with self._command_lock:
            await self._move(self._closing)

    async def async_stop_cover(self, **kwargs: object) -> None:
        """Release the buttons. Always allowed, whatever the safety entities say."""
        async with self._command_lock:
            await self._release_buttons()

    async def async_added_to_hass(self) -> None:
        """Start supervising straight away, in case the roof is already moving."""
        await super().async_added_to_hass()
        self._supervise()

    async def async_will_remove_from_hass(self) -> None:
        """Stop the timers."""
        self._clear_deadline()
        self._stop_moving_poll()
        await super().async_will_remove_from_hass()

    @callback
    def _handle_coordinator_update(self) -> None:
        self._supervise()
        super()._handle_coordinator_update()

    def _is_travelling(self, travel: _Travel) -> bool:
        if self._sensor(travel.target_sensor):
            return False
        return self._started is travel or (self._buttons_are_held and self._relay(travel.button))

    async def _move(self, travel: _Travel) -> None:
        self._ensure_safe_to_move(travel)
        await self.coordinator.async_refresh()
        if not self.coordinator.last_update_success:
            raise HomeAssistantError("Roof not moved: the Dragonfly could not be read")
        if self._sensor(travel.target_sensor):
            return
        if self._roof.single_button and not self._sensor(travel.start_sensor):
            raise ServiceValidationError(
                f"Roof not moved: it is between its limit switches, and with one button "
                f"there is no telling whether pressing it would {travel.name} the roof"
            )

        self._clear_deadline()
        if not self._roof.single_button:
            await self._set_relay(travel.other_button, energised=False)
        if self._buttons_are_held:
            await self._set_relay(travel.button, energised=True)
        else:
            await self._pulse(travel.button)
        self._started = travel
        await self.coordinator.async_refresh()

    async def _pulse(self, button: int) -> None:
        self._pulse_in_progress = True
        try:
            await self._set_relay(button, energised=True)
            await asyncio.sleep(self._roof.pulse_seconds)
            await self._set_relay(button, energised=False)
        finally:
            # If the release failed, _supervise releases the button on the next poll.
            self._pulse_in_progress = False

    def _ensure_safe_to_move(self, travel: _Travel) -> None:
        for entity_id in self._roof.move_requires_on:
            self._require_state(entity_id, STATE_ON)
        if travel is self._opening:
            for entity_id in self._roof.open_blocked_by:
                self._require_state(entity_id, STATE_OFF)

    def _require_state(self, entity_id: str, required: str) -> None:
        state = self.hass.states.get(entity_id)
        found = state.state if state else "missing"
        if found != required:
            raise ServiceValidationError(f"Roof not moved: {entity_id} is {found}, and must be {required}")

    @callback
    def _supervise(self) -> None:
        """Release buttons that should not be pressed, and time out a move that never finishes."""
        if not self.coordinator.last_update_success:
            return
        if self._started and self._sensor(self._started.target_sensor):
            self._started = None

        finished = {
            travel.button
            for travel in (self._opening, self._closing)
            if self._relay(travel.button) and self._should_release(travel)
        }
        for button in finished:
            self._run(self._release(button))

        if not (self.is_opening or self.is_closing):
            self._clear_deadline()
            self._stop_moving_poll()
            return

        if self._cancel_moving_poll is None:
            self._cancel_moving_poll = async_call_later(self.hass, MOVING_POLL_SECONDS, self._poll_while_moving)
        now = dt_util.utcnow()
        if self._move_deadline is None:
            self._move_deadline = now + self._roof.travel_timeout
            self._cancel_deadline_timer = async_call_later(self.hass, self._roof.travel_timeout, self._deadline_passed)
        elif now >= self._move_deadline:
            # Still moving after an earlier attempt to stop it failed; try again.
            self._run(self._stop_overdue_move())

    def _should_release(self, travel: _Travel) -> bool:
        """Whether a pressed button has done its job."""
        if self._roof.button_mode is ButtonMode.PULSE:
            return not self._pulse_in_progress
        if self._roof.button_mode is ButtonMode.HOLD_UNTIL_LIMIT:
            return self._sensor(travel.target_sensor)
        return False

    @callback
    def _poll_while_moving(self, _now: datetime) -> None:
        """Read the Dragonfly sooner than the normal poll would; _supervise then books the next one."""
        self._cancel_moving_poll = None
        self._run(self.coordinator.async_refresh())

    def _stop_moving_poll(self) -> None:
        if self._cancel_moving_poll:
            self._cancel_moving_poll()
            self._cancel_moving_poll = None

    @callback
    def _deadline_passed(self, _now: datetime) -> None:
        self._cancel_deadline_timer = None
        self._run(self._stop_overdue_move())

    async def _stop_overdue_move(self) -> None:
        _LOGGER.error("Roof did not reach its limit switch within %s; releasing its buttons", self._roof.travel_timeout)
        self._started = None
        await self._release_buttons()

    async def _release(self, button: int) -> None:
        await self._set_relay(button, energised=False)
        await self.coordinator.async_refresh()

    async def _release_buttons(self) -> None:
        self._started = None
        for button in self._roof.relays:
            await self._set_relay(button, energised=False)
        await self.coordinator.async_refresh()

    def _run(self, action: Coroutine[object, object, None]) -> None:
        """Run a relay change in the background; a failure is logged and retried on the next poll."""

        async def logged() -> None:
            try:
                await action
            except HomeAssistantError as error:
                _LOGGER.error("%s", error)

        self.coordinator.config_entry.async_create_background_task(self.hass, logged(), "dragonfly roof supervision")

    def _clear_deadline(self) -> None:
        self._move_deadline = None
        if self._cancel_deadline_timer:
            self._cancel_deadline_timer()
            self._cancel_deadline_timer = None

    def _relay(self, index: int) -> bool:
        return self.coordinator.data.relays[index]

    def _sensor(self, index: int) -> bool:
        return self.coordinator.data.sensors[index]
