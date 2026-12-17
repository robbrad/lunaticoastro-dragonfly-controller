"""Switches, binary sensors and set-up, against a fake Dragonfly over real HTTP."""

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import STATE_OFF, STATE_ON, STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from custom_components.lunatico_dragonfly.diagnostics import async_get_config_entry_diagnostics

from .conftest import BRIDGE_INTERLOCKED_RELAYS, LIMIT_NOT_REACHED, Dragonfly, poll, setup_integration

LIGHT_RELAY = 3
LIGHT = "switch.dragonfly_obsy_main_light"
CLOSED_LIMITER = "binary_sensor.dragonfly_closed_limiter"
CLOSED_LIMITER_SENSOR = 1


async def test_labelled_relays_and_inputs_become_entities_named_after_their_labels(
    hass: HomeAssistant, dragonfly: Dragonfly
) -> None:
    await setup_integration(hass, dragonfly)

    assert hass.states.get(LIGHT).state == STATE_OFF
    assert hass.states.get(LIGHT).name == "Dragonfly Obsy main light"
    assert hass.states.get("switch.dragonfly_roof_control_open").state == STATE_OFF
    assert hass.states.get(CLOSED_LIMITER).state == STATE_ON
    assert hass.states.get("binary_sensor.dragonfly_open_limiter").state == STATE_OFF


async def test_unlabelled_relays_and_inputs_exist_but_start_disabled(hass: HomeAssistant, dragonfly: Dragonfly) -> None:
    await setup_integration(hass, dragonfly)

    registry = er.async_get(hass)
    for entity_id in ("switch.dragonfly_relay_3", "binary_sensor.dragonfly_sensor_5"):
        assert registry.async_get(entity_id).disabled_by is er.RegistryEntryDisabler.INTEGRATION


async def test_device_reports_the_dragonfly_firmware(hass: HomeAssistant, dragonfly: Dragonfly) -> None:
    entry = await setup_integration(hass, dragonfly)

    (device,) = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
    assert device.sw_version == "6.27"
    assert device.manufacturer == "Lunatico Astronomia"


async def test_turning_a_switch_on_and_off_energises_and_releases_the_relay(
    hass: HomeAssistant, dragonfly: Dragonfly
) -> None:
    await setup_integration(hass, dragonfly)

    await hass.services.async_call("switch", "turn_on", {"entity_id": LIGHT}, blocking=True)
    assert dragonfly.device.relays[LIGHT_RELAY] == 1
    assert hass.states.get(LIGHT).state == STATE_ON

    await hass.services.async_call("switch", "turn_off", {"entity_id": LIGHT}, blocking=True)
    assert dragonfly.device.relays[LIGHT_RELAY] == 0
    assert hass.states.get(LIGHT).state == STATE_OFF


async def test_a_relay_that_does_not_change_raises_instead_of_showing_as_on(
    hass: HomeAssistant, dragonfly: Dragonfly
) -> None:
    await setup_integration(hass, dragonfly)
    dragonfly.device.ignores_relay_changes = True

    with pytest.raises(HomeAssistantError, match="Could not energise Dragonfly relay 3"):
        await hass.services.async_call("switch", "turn_on", {"entity_id": LIGHT}, blocking=True)

    assert hass.states.get(LIGHT).state == STATE_OFF


async def test_a_change_the_bridge_interlock_refuses_raises_with_the_bridges_reason(
    hass: HomeAssistant, bridge: Dragonfly
) -> None:
    open_button, close_button = BRIDGE_INTERLOCKED_RELAYS
    bridge.device.relays[close_button] = 1
    await setup_integration(hass, bridge)

    with pytest.raises(HomeAssistantError, match="interlocked relay 1 is energised"):
        await hass.services.async_call(
            "switch", "turn_on", {"entity_id": "switch.dragonfly_roof_control_open"}, blocking=True
        )

    assert bridge.device.relays[open_button] == 0


async def test_changes_made_outside_home_assistant_show_up_on_the_next_poll(
    hass: HomeAssistant, dragonfly: Dragonfly
) -> None:
    await setup_integration(hass, dragonfly)

    dragonfly.device.relays[LIGHT_RELAY] = 1
    dragonfly.device.sensors[CLOSED_LIMITER_SENSOR] = LIMIT_NOT_REACHED
    await poll(hass)

    assert hass.states.get(LIGHT).state == STATE_ON
    assert hass.states.get(CLOSED_LIMITER).state == STATE_OFF


async def test_entities_go_unavailable_while_the_dragonfly_is_down_and_recover(
    hass: HomeAssistant, dragonfly: Dragonfly
) -> None:
    await setup_integration(hass, dragonfly)

    dragonfly.device.offline = True
    await poll(hass)
    assert hass.states.get(LIGHT).state == STATE_UNAVAILABLE

    dragonfly.device.offline = False
    await poll(hass)
    assert hass.states.get(LIGHT).state == STATE_OFF


async def test_an_error_reply_makes_entities_unavailable_rather_than_off(
    hass: HomeAssistant, dragonfly: Dragonfly
) -> None:
    await setup_integration(hass, dragonfly)
    dragonfly.device.relays[LIGHT_RELAY] = 1
    await poll(hass)

    dragonfly.device.canned_reply = "!error relio relayreadall:error -30 unknown command#"
    await poll(hass)

    assert hass.states.get(LIGHT).state == STATE_UNAVAILABLE


async def test_setup_is_retried_when_the_dragonfly_is_down(hass: HomeAssistant, dragonfly: Dragonfly) -> None:
    dragonfly.device.offline = True

    entry = await setup_integration(hass, dragonfly)

    assert entry.state is ConfigEntryState.SETUP_RETRY


async def test_unloading_leaves_the_entities_unavailable(hass: HomeAssistant, dragonfly: Dragonfly) -> None:
    entry = await setup_integration(hass, dragonfly)

    assert await hass.config_entries.async_unload(entry.entry_id)

    assert entry.state is ConfigEntryState.NOT_LOADED
    assert hass.states.get(LIGHT).state == STATE_UNAVAILABLE


async def test_diagnostics_include_settings_labels_and_last_state(hass: HomeAssistant, dragonfly: Dragonfly) -> None:
    entry = await setup_integration(hass, dragonfly)

    diagnostics = await async_get_config_entry_diagnostics(hass, entry)

    assert diagnostics["data"] == dragonfly.address
    assert diagnostics["info"]["firmware"] == "6.27"
    assert diagnostics["info"]["relay_names"][LIGHT_RELAY] == "obsy_main_light"
    assert diagnostics["state"]["sensors"][CLOSED_LIMITER_SENSOR] is True
