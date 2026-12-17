"""Adding a Dragonfly and changing its options, against a fake Dragonfly over real HTTP."""

from homeassistant.config_entries import SOURCE_USER
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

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
    CONF_ROOF_ENABLED,
    CONF_SCAN_INTERVAL,
    CONF_TRAVEL_TIMEOUT,
    DOMAIN,
)

from .conftest import HttpDragonfly, setup_integration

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
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    return await hass.config_entries.flow.async_configure(result["flow_id"], address)


async def submit_roof(hass: HomeAssistant, entry_id: str, form: dict[str, object]) -> dict[str, object]:
    result = await hass.config_entries.options.async_init(entry_id)
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"next_step_id": "roof"})
    return await hass.config_entries.options.async_configure(result["flow_id"], form)


async def test_adding_a_dragonfly_that_answers_creates_the_entry(hass: HomeAssistant, dragonfly: HttpDragonfly) -> None:
    result = await submit_address(hass, dragonfly.address)
    await hass.async_block_till_done(wait_background_tasks=True)

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == dragonfly.address
    assert hass.states.get("switch.dragonfly_obsy_main_light") is not None


async def test_an_address_where_nothing_listens_is_reported_and_can_be_corrected(
    hass: HomeAssistant, dragonfly: HttpDragonfly
) -> None:
    dragonfly.broken = True
    result = await submit_address(hass, dragonfly.address)
    assert result["errors"] == {"base": "cannot_connect"}

    dragonfly.broken = False
    result = await hass.config_entries.flow.async_configure(result["flow_id"], dragonfly.address)

    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_a_web_server_that_is_not_a_dragonfly_is_rejected(hass: HomeAssistant, dragonfly: HttpDragonfly) -> None:
    dragonfly.canned_reply = "<html>It works!</html>"

    result = await submit_address(hass, dragonfly.address)

    assert result["errors"] == {"base": "not_a_dragonfly"}


async def test_another_lunatico_product_is_rejected(hass: HomeAssistant, dragonfly: HttpDragonfly) -> None:
    armadillo_firmware_code = 2301
    dragonfly.device.firmware_code = armadillo_firmware_code

    result = await submit_address(hass, dragonfly.address)

    assert result["errors"] == {"base": "not_a_dragonfly"}


async def test_the_same_dragonfly_cannot_be_added_twice(hass: HomeAssistant, dragonfly: HttpDragonfly) -> None:
    await setup_integration(hass, dragonfly)

    result = await submit_address(hass, dragonfly.address)

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_reconfigure_moves_the_entry_to_a_new_address(hass: HomeAssistant, dragonfly: HttpDragonfly) -> None:
    old_address = {CONF_HOST: "dragonfly.invalid", CONF_PORT: 80}
    entry = MockConfigEntry(domain=DOMAIN, title="Dragonfly", data=old_address)
    entry.add_to_hass(hass)

    result = await entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], dragonfly.address)
    await hass.async_block_till_done(wait_background_tasks=True)

    assert result["reason"] == "reconfigure_successful"
    assert entry.data == dragonfly.address
    assert hass.states.get("switch.dragonfly_obsy_main_light") is not None


async def test_polling_option_is_saved_and_applied(hass: HomeAssistant, dragonfly: HttpDragonfly) -> None:
    entry = await setup_integration(hass, dragonfly)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"next_step_id": "polling"})
    result = await hass.config_entries.options.async_configure(result["flow_id"], {CONF_SCAN_INTERVAL: 30})
    await hass.async_block_till_done(wait_background_tasks=True)

    assert entry.options == {CONF_SCAN_INTERVAL: 30}
    assert entry.runtime_data.coordinator.update_interval.total_seconds() == 30


async def test_roof_form_offers_relays_and_sensors_by_their_dragonfly_labels(
    hass: HomeAssistant, dragonfly: HttpDragonfly
) -> None:
    entry = await setup_integration(hass, dragonfly)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"next_step_id": "roof"})

    choices = {str(key): field.config.get("options") for key, field in result["data_schema"].schema.items()}
    assert choices[CONF_OPEN_RELAY][0] == {"value": "0", "label": "Relay 1: roof_control_open"}
    assert choices[CONF_OPEN_RELAY][2] == {"value": "2", "label": "Relay 3"}
    assert choices[CONF_CLOSED_SENSOR][1] == {"value": "1", "label": "Sensor 2: closed_limiter"}


async def test_saving_the_roof_form_creates_the_roof(hass: HomeAssistant, dragonfly: HttpDragonfly) -> None:
    entry = await setup_integration(hass, dragonfly, {CONF_SCAN_INTERVAL: 30})

    result = await submit_roof(hass, entry.entry_id, ROOF_FORM)
    await hass.async_block_till_done(wait_background_tasks=True)

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options == {CONF_SCAN_INTERVAL: 30, CONF_ROOF: SAVED_ROOF}
    assert hass.states.get("cover.dragonfly_roof") is not None


async def test_roof_form_rejects_one_input_as_both_limit_switches(
    hass: HomeAssistant, dragonfly: HttpDragonfly
) -> None:
    entry = await setup_integration(hass, dragonfly)

    result = await submit_roof(hass, entry.entry_id, {**ROOF_FORM, CONF_CLOSED_SENSOR: "0"})

    assert result["errors"] == {"base": "same_sensor"}


async def test_roof_form_accepts_one_relay_for_both_buttons_only_with_a_short_press(
    hass: HomeAssistant, dragonfly: HttpDragonfly
) -> None:
    entry = await setup_integration(hass, dragonfly)
    single_button = {**ROOF_FORM, CONF_OPEN_RELAY: "6", CONF_CLOSE_RELAY: "6"}

    result = await submit_roof(hass, entry.entry_id, single_button)
    assert result["errors"] == {"base": "single_button_needs_pulse"}

    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {**single_button, CONF_BUTTON_MODE: "pulse"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_unticking_the_roof_removes_it_and_keeps_other_options(
    hass: HomeAssistant, dragonfly: HttpDragonfly
) -> None:
    entry = await setup_integration(hass, dragonfly, {CONF_SCAN_INTERVAL: 30, CONF_ROOF: SAVED_ROOF})

    await submit_roof(hass, entry.entry_id, {**ROOF_FORM, CONF_ROOF_ENABLED: False})
    await hass.async_block_till_done(wait_background_tasks=True)

    assert entry.options == {CONF_SCAN_INTERVAL: 30}
    assert hass.states.get("cover.dragonfly_roof") is None
