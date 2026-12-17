"""Adding a Dragonfly and changing its options, against a fake Dragonfly over real HTTP."""

from collections.abc import AsyncIterator

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer
from homeassistant.config_entries import SOURCE_USER
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.lunatico_dragonfly.const import (
    CONF_BUTTON_MODE,
    CONF_CLOSE_RELAY,
    CONF_CLOSED_SENSOR,
    CONF_CONNECTION,
    CONF_MOVE_REQUIRES_ON,
    CONF_OPEN_BLOCKED_BY,
    CONF_OPEN_RELAY,
    CONF_OPEN_SENSOR,
    CONF_PULSE_SECONDS,
    CONF_ROOF,
    CONF_ROOF_ENABLED,
    CONF_SCAN_INTERVAL,
    CONF_TRAVEL_TIMEOUT,
    DOMAIN,
)

from .conftest import HOST, Dragonfly, setup_integration

ROOF_FORM = {
    CONF_ROOF_ENABLED: True,
    CONF_OPEN_RELAY: "0",
    CONF_CLOSE_RELAY: "1",
    CONF_OPEN_SENSOR: "0",
    CONF_CLOSED_SENSOR: "1",
    CONF_BUTTON_MODE: "hold_until_limit",
    CONF_PULSE_SECONDS: 0.5,
    CONF_TRAVEL_TIMEOUT: 45,
    CONF_MOVE_REQUIRES_ON: ["binary_sensor.mount_parked"],
}
SAVED_ROOF = {
    CONF_OPEN_RELAY: 0,
    CONF_CLOSE_RELAY: 1,
    CONF_OPEN_SENSOR: 0,
    CONF_CLOSED_SENSOR: 1,
    CONF_BUTTON_MODE: "hold_until_limit",
    CONF_PULSE_SECONDS: 0.5,
    CONF_TRAVEL_TIMEOUT: 45,
    CONF_MOVE_REQUIRES_ON: ["binary_sensor.mount_parked"],
    CONF_OPEN_BLOCKED_BY: [],
}


async def submit_address(hass: HomeAssistant, address: dict[str, object]) -> dict[str, object]:
    """Start adding a Dragonfly: choose the kind of connection, then give its address."""
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.MENU
    return await answer_address_form(hass, result, address)


async def answer_address_form(
    hass: HomeAssistant, menu: dict[str, object], address: dict[str, object]
) -> dict[str, object]:
    form = await hass.config_entries.flow.async_configure(menu["flow_id"], {"next_step_id": address[CONF_CONNECTION]})
    return await hass.config_entries.flow.async_configure(form["flow_id"], host_and_port(address))


def host_and_port(address: dict[str, object]) -> dict[str, object]:
    return {CONF_HOST: address[CONF_HOST], CONF_PORT: address[CONF_PORT]}


async def submit_roof(hass: HomeAssistant, entry_id: str, form: dict[str, object]) -> dict[str, object]:
    result = await hass.config_entries.options.async_init(entry_id)
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"next_step_id": "roof"})
    return await hass.config_entries.options.async_configure(result["flow_id"], form)


@pytest.fixture
async def old_bridge(socket_enabled: None) -> AsyncIterator[dict[str, object]]:
    """The address of a bridge from before version 0.16, whose sensors have no on/off state."""

    async def get_all(_: web.Request) -> web.Response:
        relays = [{"name": "", "is_active": False, "state": "open"}] * 8
        sensors = [{"name": "", "value": "15"}] * 8
        return web.json_response({"relays": relays, "sensors": sensors})

    async def health(_: web.Request) -> web.Response:
        return web.json_response({"bridge": "ok", "dragonfly": "Dragonfly fwv 6.27"})

    app = web.Application()
    app.router.add_get("/all", get_all)
    app.router.add_get("/health", health)
    server = TestServer(app)
    await server.start_server()
    yield {CONF_CONNECTION: "bridge", CONF_HOST: HOST, CONF_PORT: server.port}
    await server.close()


async def test_adding_a_dragonfly_that_answers_creates_the_entry(hass: HomeAssistant, dragonfly: Dragonfly) -> None:
    result = await submit_address(hass, dragonfly.address)
    await hass.async_block_till_done(wait_background_tasks=True)

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == dragonfly.address
    assert hass.states.get("switch.dragonfly_obsy_main_light") is not None


async def test_an_address_where_nothing_listens_is_reported_and_can_be_corrected(
    hass: HomeAssistant, dragonfly: Dragonfly, unused_tcp_port: int
) -> None:
    result = await submit_address(hass, {**dragonfly.address, CONF_PORT: unused_tcp_port})
    assert result["errors"] == {"base": "cannot_connect"}

    result = await hass.config_entries.flow.async_configure(result["flow_id"], host_and_port(dragonfly.address))

    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_a_web_server_that_is_not_a_dragonfly_is_rejected(hass: HomeAssistant, direct: Dragonfly) -> None:
    direct.device.canned_reply = "<html>It works!</html>"

    result = await submit_address(hass, direct.address)

    assert result["errors"] == {"base": "not_a_dragonfly"}


async def test_another_lunatico_product_is_rejected(hass: HomeAssistant, direct: Dragonfly) -> None:
    armadillo_firmware_code = 2301
    direct.device.firmware_code = armadillo_firmware_code

    result = await submit_address(hass, direct.address)

    assert result["errors"] == {"base": "not_a_dragonfly"}


async def test_a_bridge_whose_dragonfly_is_not_answering_is_reported_as_such(
    hass: HomeAssistant, bridge: Dragonfly
) -> None:
    bridge.device.offline = True

    result = await submit_address(hass, bridge.address)

    assert result["errors"] == {"base": "dragonfly_unreachable"}


async def test_a_web_server_that_is_not_the_bridge_is_rejected(
    hass: HomeAssistant, bridge: Dragonfly, direct: Dragonfly
) -> None:
    result = await submit_address(hass, {**bridge.address, CONF_PORT: direct.port})

    assert result["errors"] == {"base": "not_a_bridge"}


async def test_a_bridge_too_old_to_report_sensor_states_is_rejected(
    hass: HomeAssistant, old_bridge: dict[str, object]
) -> None:
    result = await submit_address(hass, old_bridge)

    assert result["errors"] == {"base": "bridge_too_old"}


async def test_the_same_dragonfly_cannot_be_added_twice(hass: HomeAssistant, dragonfly: Dragonfly) -> None:
    await setup_integration(hass, dragonfly)

    result = await submit_address(hass, dragonfly.address)

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_reconfigure_moves_the_entry_to_a_new_address(hass: HomeAssistant, dragonfly: Dragonfly) -> None:
    old_address = {**dragonfly.address, CONF_HOST: "dragonfly.invalid"}
    entry = MockConfigEntry(domain=DOMAIN, title="Dragonfly", data=old_address)
    entry.add_to_hass(hass)

    result = await answer_address_form(hass, await entry.start_reconfigure_flow(hass), dragonfly.address)
    await hass.async_block_till_done(wait_background_tasks=True)

    assert result["reason"] == "reconfigure_successful"
    assert entry.data == dragonfly.address
    assert hass.states.get("switch.dragonfly_obsy_main_light") is not None


async def test_reconfigure_can_switch_from_direct_to_the_bridge_keeping_the_entities(
    hass: HomeAssistant, direct: Dragonfly, bridge: Dragonfly
) -> None:
    entry = await setup_integration(hass, direct)
    light = er.async_get(hass).async_get("switch.dragonfly_obsy_main_light")

    result = await answer_address_form(hass, await entry.start_reconfigure_flow(hass), bridge.address)
    await hass.async_block_till_done(wait_background_tasks=True)

    assert result["reason"] == "reconfigure_successful"
    assert entry.data == bridge.address
    assert er.async_get(hass).async_get("switch.dragonfly_obsy_main_light").id == light.id
    assert hass.states.get("switch.dragonfly_obsy_main_light").state == "off"


async def test_polling_option_is_saved_and_applied(hass: HomeAssistant, dragonfly: Dragonfly) -> None:
    entry = await setup_integration(hass, dragonfly)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"next_step_id": "polling"})
    result = await hass.config_entries.options.async_configure(result["flow_id"], {CONF_SCAN_INTERVAL: 30})
    await hass.async_block_till_done(wait_background_tasks=True)

    assert entry.options == {CONF_SCAN_INTERVAL: 30}
    assert entry.runtime_data.coordinator.update_interval.total_seconds() == 30


async def test_roof_form_offers_relays_and_sensors_by_their_dragonfly_labels(
    hass: HomeAssistant, dragonfly: Dragonfly
) -> None:
    entry = await setup_integration(hass, dragonfly)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"next_step_id": "roof"})

    choices = {str(key): field.config.get("options") for key, field in result["data_schema"].schema.items()}
    assert choices[CONF_OPEN_RELAY][0] == {"value": "0", "label": "Relay 1: roof_control_open"}
    assert choices[CONF_OPEN_RELAY][2] == {"value": "2", "label": "Relay 3"}
    assert choices[CONF_CLOSED_SENSOR][1] == {"value": "1", "label": "Sensor 2: closed_limiter"}


async def test_saving_the_roof_form_creates_the_roof(hass: HomeAssistant, dragonfly: Dragonfly) -> None:
    entry = await setup_integration(hass, dragonfly, {CONF_SCAN_INTERVAL: 30})

    result = await submit_roof(hass, entry.entry_id, ROOF_FORM)
    await hass.async_block_till_done(wait_background_tasks=True)

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options == {CONF_SCAN_INTERVAL: 30, CONF_ROOF: SAVED_ROOF}
    assert hass.states.get("cover.dragonfly_roof") is not None


async def test_roof_form_rejects_one_input_as_both_limit_switches(hass: HomeAssistant, dragonfly: Dragonfly) -> None:
    entry = await setup_integration(hass, dragonfly)

    result = await submit_roof(hass, entry.entry_id, {**ROOF_FORM, CONF_CLOSED_SENSOR: "0"})

    assert result["errors"] == {"base": "same_sensor"}


async def test_roof_form_accepts_one_relay_for_both_buttons_only_with_a_short_press(
    hass: HomeAssistant, dragonfly: Dragonfly
) -> None:
    entry = await setup_integration(hass, dragonfly)
    single_button = {**ROOF_FORM, CONF_OPEN_RELAY: "6", CONF_CLOSE_RELAY: "6"}

    result = await submit_roof(hass, entry.entry_id, single_button)
    assert result["errors"] == {"base": "single_button_needs_pulse"}

    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {**single_button, CONF_BUTTON_MODE: "pulse"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_unticking_the_roof_removes_it_and_keeps_other_options(hass: HomeAssistant, dragonfly: Dragonfly) -> None:
    entry = await setup_integration(hass, dragonfly, {CONF_SCAN_INTERVAL: 30, CONF_ROOF: SAVED_ROOF})

    await submit_roof(hass, entry.entry_id, {**ROOF_FORM, CONF_ROOF_ENABLED: False})
    await hass.async_block_till_done(wait_background_tasks=True)

    assert entry.options == {CONF_SCAN_INTERVAL: 30}
    assert hass.states.get("cover.dragonfly_roof") is None
