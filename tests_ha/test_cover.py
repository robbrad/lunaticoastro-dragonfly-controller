"""The roll-off roof cover, against a fake Dragonfly over real HTTP."""

import asyncio
from collections.abc import Mapping

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.cover import CoverEntityFeature, CoverState
from homeassistant.const import ATTR_SUPPORTED_FEATURES, STATE_OFF, STATE_ON, STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import entity_registry as er

from custom_components.lunatico_dragonfly.const import (
    CONF_BUTTON_MODE,
    CONF_CLOSE_RELAY,
    CONF_CLOSED_SENSOR,
    CONF_MOVE_REQUIRES_ON,
    CONF_OPEN_BLOCKED_BY,
    CONF_OPEN_RELAY,
    CONF_OPEN_SENSOR,
    CONF_PULSE_SECONDS,
    CONF_ROOF,
    CONF_TRAVEL_TIMEOUT,
)
from custom_components.lunatico_dragonfly.options import ButtonMode

from .conftest import LIMIT_NOT_REACHED, LIMIT_REACHED, HttpDragonfly, poll, setup_integration

ROOF = "cover.dragonfly_roof"
OPEN_RELAY = 0
CLOSE_RELAY = 1
SINGLE_BUTTON_RELAY = 6
OPEN_LIMIT_SENSOR = 0
CLOSED_LIMIT_SENSOR = 1
MOUNT_PARKED = "binary_sensor.mount_parked"
RAINING = "binary_sensor.raining"
TRAVEL_TIMEOUT_SECONDS = 30
RELEASED = [0, 0]
PRESS_OPEN = f"relio rlset 2 {OPEN_RELAY} 1"
RELEASE_OPEN = f"relio rlset 2 {OPEN_RELAY} 0"
PRESS_CLOSE = f"relio rlset 2 {CLOSE_RELAY} 1"
RELEASE_CLOSE = f"relio rlset 2 {CLOSE_RELAY} 0"
PRESS_SINGLE = f"relio rlset 2 {SINGLE_BUTTON_RELAY} 1"
RELEASE_SINGLE = f"relio rlset 2 {SINGLE_BUTTON_RELAY} 0"


def roof_options(button_mode: ButtonMode = ButtonMode.HOLD_UNTIL_LIMIT, **overrides: object) -> Mapping[str, object]:
    """A two-button roof on relays 0 and 1, as the fake Dragonfly is labelled."""
    return {
        CONF_ROOF: {
            CONF_OPEN_RELAY: OPEN_RELAY,
            CONF_CLOSE_RELAY: CLOSE_RELAY,
            CONF_OPEN_SENSOR: OPEN_LIMIT_SENSOR,
            CONF_CLOSED_SENSOR: CLOSED_LIMIT_SENSOR,
            CONF_BUTTON_MODE: button_mode,
            CONF_PULSE_SECONDS: 0.1,
            CONF_TRAVEL_TIMEOUT: TRAVEL_TIMEOUT_SECONDS,
            **overrides,
        }
    }


def single_button_roof_options() -> Mapping[str, object]:
    """One relay that starts whichever move is next, as in Lunatico's Home Assistant write-up."""
    return roof_options(
        ButtonMode.PULSE, **{CONF_OPEN_RELAY: SINGLE_BUTTON_RELAY, CONF_CLOSE_RELAY: SINGLE_BUTTON_RELAY}
    )


def buttons(dragonfly: HttpDragonfly) -> list[int]:
    """The [open, close] button relays: 1 is pressed."""
    return [dragonfly.device.relays[OPEN_RELAY], dragonfly.device.relays[CLOSE_RELAY]]


def roof_is(dragonfly: HttpDragonfly, *, open_limit: bool, closed_limit: bool) -> None:
    dragonfly.device.sensors[OPEN_LIMIT_SENSOR] = LIMIT_REACHED if open_limit else LIMIT_NOT_REACHED
    dragonfly.device.sensors[CLOSED_LIMIT_SENSOR] = LIMIT_REACHED if closed_limit else LIMIT_NOT_REACHED


async def call(hass: HomeAssistant, service: str) -> None:
    await hass.services.async_call("cover", service, {"entity_id": ROOF}, blocking=True)
    await hass.async_block_till_done(wait_background_tasks=True)


# --- Set-up ---------------------------------------------------------------------------------


async def test_no_roof_entity_unless_one_is_configured(hass: HomeAssistant, dragonfly: HttpDragonfly) -> None:
    await setup_integration(hass, dragonfly)

    assert hass.states.get(ROOF) is None


async def test_roof_replaces_its_button_switches(hass: HomeAssistant, dragonfly: HttpDragonfly) -> None:
    entry = await setup_integration(hass, dragonfly)
    assert hass.states.get("switch.dragonfly_roof_control_open") is not None

    hass.config_entries.async_update_entry(entry, options=roof_options())
    await hass.async_block_till_done(wait_background_tasks=True)

    registry = er.async_get(hass)
    assert registry.async_get("switch.dragonfly_roof_control_open") is None
    assert registry.async_get("switch.dragonfly_roof_control_close") is None
    assert registry.async_get("switch.dragonfly_obsy_main_light") is not None
    assert hass.states.get(ROOF).state == CoverState.CLOSED


async def test_removing_the_roof_removes_its_entity_and_restores_the_switches(
    hass: HomeAssistant, dragonfly: HttpDragonfly
) -> None:
    entry = await setup_integration(hass, dragonfly, roof_options())

    hass.config_entries.async_update_entry(entry, options={})
    await hass.async_block_till_done(wait_background_tasks=True)

    assert er.async_get(hass).async_get(ROOF) is None
    assert hass.states.get("switch.dragonfly_roof_control_open").state == STATE_OFF


async def test_roof_between_its_limit_switches_reads_open(hass: HomeAssistant, dragonfly: HttpDragonfly) -> None:
    roof_is(dragonfly, open_limit=False, closed_limit=False)

    await setup_integration(hass, dragonfly, roof_options())

    assert hass.states.get(ROOF).state == CoverState.OPEN


# --- Held buttons ---------------------------------------------------------------------------


async def test_open_holds_the_open_button_and_releases_it_at_the_open_limit(
    hass: HomeAssistant, dragonfly: HttpDragonfly
) -> None:
    await setup_integration(hass, dragonfly, roof_options())

    await call(hass, "open_cover")
    roof_is(dragonfly, open_limit=False, closed_limit=False)
    await poll(hass, seconds=1)
    assert buttons(dragonfly) == [1, 0]
    assert hass.states.get(ROOF).state == CoverState.OPENING

    roof_is(dragonfly, open_limit=True, closed_limit=False)
    await poll(hass, seconds=1)

    assert buttons(dragonfly) == RELEASED
    assert hass.states.get(ROOF).state == CoverState.OPEN


async def test_close_holds_the_close_button_and_releases_it_at_the_closed_limit(
    hass: HomeAssistant, dragonfly: HttpDragonfly
) -> None:
    roof_is(dragonfly, open_limit=True, closed_limit=False)
    await setup_integration(hass, dragonfly, roof_options())

    await call(hass, "close_cover")
    assert buttons(dragonfly) == [0, 1]
    assert hass.states.get(ROOF).state == CoverState.CLOSING

    roof_is(dragonfly, open_limit=False, closed_limit=True)
    await poll(hass, seconds=1)

    assert buttons(dragonfly) == RELEASED
    assert hass.states.get(ROOF).state == CoverState.CLOSED


async def test_the_other_button_is_released_before_one_is_pressed(
    hass: HomeAssistant, dragonfly: HttpDragonfly
) -> None:
    roof_is(dragonfly, open_limit=False, closed_limit=False)
    await setup_integration(hass, dragonfly, roof_options())
    await call(hass, "open_cover")
    dragonfly.requests.clear()

    await call(hass, "close_cover")

    assert dragonfly.relay_changes == [RELEASE_OPEN, PRESS_CLOSE]
    assert buttons(dragonfly) == [0, 1]


async def test_open_and_close_requested_together_never_press_both_buttons(
    hass: HomeAssistant, dragonfly: HttpDragonfly
) -> None:
    roof_is(dragonfly, open_limit=False, closed_limit=False)
    await setup_integration(hass, dragonfly, roof_options())

    await asyncio.gather(call(hass, "open_cover"), call(hass, "close_cover"))

    assert dragonfly.relay_changes == [RELEASE_CLOSE, PRESS_OPEN, RELEASE_OPEN, PRESS_CLOSE]


async def test_a_button_is_not_pressed_if_the_other_one_will_not_release(
    hass: HomeAssistant, dragonfly: HttpDragonfly
) -> None:
    roof_is(dragonfly, open_limit=False, closed_limit=False)
    await setup_integration(hass, dragonfly, roof_options())
    await call(hass, "open_cover")
    dragonfly.ignores_relay_changes = True

    with pytest.raises(HomeAssistantError, match="Could not release Dragonfly relay 0"):
        await call(hass, "close_cover")

    assert PRESS_CLOSE not in dragonfly.relay_changes


async def test_hold_mode_leaves_the_button_pressed_after_the_roof_arrives(
    hass: HomeAssistant, dragonfly: HttpDragonfly
) -> None:
    await setup_integration(hass, dragonfly, roof_options(ButtonMode.HOLD))

    await call(hass, "open_cover")
    roof_is(dragonfly, open_limit=True, closed_limit=False)
    await poll(hass, seconds=1)

    assert buttons(dragonfly) == [1, 0]
    assert hass.states.get(ROOF).state == CoverState.OPEN


async def test_closing_a_roof_that_is_already_closed_presses_nothing(
    hass: HomeAssistant, dragonfly: HttpDragonfly
) -> None:
    await setup_integration(hass, dragonfly, roof_options())

    await call(hass, "close_cover")

    assert dragonfly.relay_changes == []


async def test_stop_releases_both_buttons(hass: HomeAssistant, dragonfly: HttpDragonfly) -> None:
    await setup_integration(hass, dragonfly, roof_options())
    await call(hass, "open_cover")
    roof_is(dragonfly, open_limit=False, closed_limit=False)

    await call(hass, "stop_cover")

    assert buttons(dragonfly) == RELEASED
    assert hass.states.get(ROOF).state == CoverState.OPEN


async def test_a_held_move_is_still_supervised_after_a_reload(hass: HomeAssistant, dragonfly: HttpDragonfly) -> None:
    entry = await setup_integration(hass, dragonfly, roof_options())
    await call(hass, "open_cover")
    roof_is(dragonfly, open_limit=False, closed_limit=False)

    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get(ROOF).state == CoverState.OPENING

    roof_is(dragonfly, open_limit=True, closed_limit=False)
    await poll(hass, seconds=1)

    assert buttons(dragonfly) == RELEASED


# --- Travel timeout -------------------------------------------------------------------------


async def test_a_move_that_never_reaches_its_limit_is_stopped_after_the_travel_timeout(
    hass: HomeAssistant, dragonfly: HttpDragonfly, freezer: FrozenDateTimeFactory
) -> None:
    await setup_integration(hass, dragonfly, roof_options())
    await call(hass, "open_cover")
    roof_is(dragonfly, open_limit=False, closed_limit=False)

    freezer.tick(TRAVEL_TIMEOUT_SECONDS - 1)
    await poll(hass, seconds=0)
    assert buttons(dragonfly) == [1, 0]

    freezer.tick(2)
    await poll(hass, seconds=0)

    assert buttons(dragonfly) == RELEASED


async def test_an_overdue_move_is_stopped_on_a_later_poll_if_the_first_attempt_failed(
    hass: HomeAssistant, dragonfly: HttpDragonfly, freezer: FrozenDateTimeFactory
) -> None:
    await setup_integration(hass, dragonfly, roof_options())
    await call(hass, "open_cover")
    roof_is(dragonfly, open_limit=False, closed_limit=False)

    dragonfly.ignores_relay_changes = True
    freezer.tick(TRAVEL_TIMEOUT_SECONDS + 1)
    await poll(hass, seconds=0)
    assert buttons(dragonfly) == [1, 0]

    dragonfly.ignores_relay_changes = False
    freezer.tick(2)
    await poll(hass, seconds=0)

    assert buttons(dragonfly) == RELEASED


# --- Pulsed buttons -------------------------------------------------------------------------


async def test_pulse_mode_presses_and_releases_the_button_then_tracks_the_move(
    hass: HomeAssistant, dragonfly: HttpDragonfly
) -> None:
    await setup_integration(hass, dragonfly, roof_options(ButtonMode.PULSE))

    await call(hass, "open_cover")
    assert dragonfly.relay_changes == [RELEASE_CLOSE, PRESS_OPEN, RELEASE_OPEN]
    roof_is(dragonfly, open_limit=False, closed_limit=False)
    await poll(hass, seconds=1)
    assert hass.states.get(ROOF).state == CoverState.OPENING

    roof_is(dragonfly, open_limit=True, closed_limit=False)
    await poll(hass, seconds=1)

    assert hass.states.get(ROOF).state == CoverState.OPEN
    assert buttons(dragonfly) == RELEASED


async def test_a_pulsed_roof_offers_no_stop(hass: HomeAssistant, dragonfly: HttpDragonfly) -> None:
    await setup_integration(hass, dragonfly, roof_options(ButtonMode.PULSE))

    features = hass.states.get(ROOF).attributes[ATTR_SUPPORTED_FEATURES]

    assert features == CoverEntityFeature.OPEN | CoverEntityFeature.CLOSE


async def test_a_pulsed_button_found_stuck_down_is_released_on_the_next_poll(
    hass: HomeAssistant, dragonfly: HttpDragonfly
) -> None:
    await setup_integration(hass, dragonfly, roof_options(ButtonMode.PULSE))

    dragonfly.device.relays[OPEN_RELAY] = 1
    await poll(hass)

    assert buttons(dragonfly) == RELEASED


async def test_a_pulsed_move_that_times_out_stops_reading_as_opening(
    hass: HomeAssistant, dragonfly: HttpDragonfly
) -> None:
    await setup_integration(hass, dragonfly, roof_options(ButtonMode.PULSE))
    await call(hass, "open_cover")
    roof_is(dragonfly, open_limit=False, closed_limit=False)
    await poll(hass, seconds=1)
    assert hass.states.get(ROOF).state == CoverState.OPENING

    await poll(hass, seconds=TRAVEL_TIMEOUT_SECONDS + 1)

    assert hass.states.get(ROOF).state == CoverState.OPEN


# --- One button for both directions ---------------------------------------------------------


async def test_single_button_roof_pulses_its_one_relay_to_open_and_to_close(
    hass: HomeAssistant, dragonfly: HttpDragonfly
) -> None:
    await setup_integration(hass, dragonfly, single_button_roof_options())

    await call(hass, "open_cover")
    assert dragonfly.relay_changes == [PRESS_SINGLE, RELEASE_SINGLE]
    assert hass.states.get(ROOF).state == CoverState.OPENING

    roof_is(dragonfly, open_limit=True, closed_limit=False)
    await poll(hass, seconds=1)
    dragonfly.requests.clear()
    await call(hass, "close_cover")

    assert dragonfly.relay_changes == [PRESS_SINGLE, RELEASE_SINGLE]
    assert hass.states.get(ROOF).state == CoverState.CLOSING


@pytest.mark.parametrize("service", ["open_cover", "close_cover"])
async def test_single_button_roof_between_its_limits_is_not_moved(
    hass: HomeAssistant, dragonfly: HttpDragonfly, service: str
) -> None:
    roof_is(dragonfly, open_limit=False, closed_limit=False)
    await setup_integration(hass, dragonfly, single_button_roof_options())

    with pytest.raises(ServiceValidationError, match="between its limit switches"):
        await call(hass, service)

    assert dragonfly.relay_changes == []


# --- Safety entities ------------------------------------------------------------------------


@pytest.mark.parametrize("service", ["open_cover", "close_cover"])
@pytest.mark.parametrize("parked", [STATE_OFF, STATE_UNAVAILABLE, None])
async def test_roof_does_not_move_either_way_unless_every_required_entity_is_on(
    hass: HomeAssistant, dragonfly: HttpDragonfly, service: str, parked: str | None
) -> None:
    roof_is(dragonfly, open_limit=False, closed_limit=False)
    if parked is not None:
        hass.states.async_set(MOUNT_PARKED, parked)
    await setup_integration(hass, dragonfly, roof_options(**{CONF_MOVE_REQUIRES_ON: [MOUNT_PARKED]}))

    with pytest.raises(ServiceValidationError, match=r"binary_sensor\.mount_parked is .*, and must be on"):
        await call(hass, service)

    assert dragonfly.relay_changes == []


@pytest.mark.parametrize("raining", [STATE_ON, STATE_UNAVAILABLE])
async def test_roof_does_not_open_unless_every_blocking_entity_is_off(
    hass: HomeAssistant, dragonfly: HttpDragonfly, raining: str
) -> None:
    hass.states.async_set(RAINING, raining)
    await setup_integration(hass, dragonfly, roof_options(**{CONF_OPEN_BLOCKED_BY: [RAINING]}))

    with pytest.raises(ServiceValidationError, match=r"binary_sensor\.raining is .*, and must be off"):
        await call(hass, "open_cover")

    assert dragonfly.relay_changes == []


async def test_roof_still_closes_while_an_open_blocking_entity_is_on(
    hass: HomeAssistant, dragonfly: HttpDragonfly
) -> None:
    roof_is(dragonfly, open_limit=True, closed_limit=False)
    hass.states.async_set(RAINING, STATE_ON)
    await setup_integration(hass, dragonfly, roof_options(**{CONF_OPEN_BLOCKED_BY: [RAINING]}))

    await call(hass, "close_cover")

    assert buttons(dragonfly) == [0, 1]


async def test_roof_moves_when_the_safety_entities_allow_and_stop_ignores_them(
    hass: HomeAssistant, dragonfly: HttpDragonfly
) -> None:
    hass.states.async_set(MOUNT_PARKED, STATE_ON)
    hass.states.async_set(RAINING, STATE_OFF)
    options = roof_options(**{CONF_MOVE_REQUIRES_ON: [MOUNT_PARKED], CONF_OPEN_BLOCKED_BY: [RAINING]})
    await setup_integration(hass, dragonfly, options)

    await call(hass, "open_cover")
    assert buttons(dragonfly) == [1, 0]

    hass.states.async_set(MOUNT_PARKED, STATE_OFF)
    await call(hass, "stop_cover")
    assert buttons(dragonfly) == RELEASED


async def test_roof_does_not_move_when_the_dragonfly_cannot_be_read(
    hass: HomeAssistant, dragonfly: HttpDragonfly
) -> None:
    await setup_integration(hass, dragonfly, roof_options())
    dragonfly.canned_reply = "<html>rebooting</html>"

    with pytest.raises(HomeAssistantError, match="could not be read"):
        await call(hass, "open_cover")

    assert dragonfly.relay_changes == []
