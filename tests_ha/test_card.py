"""The dashboard card is served by Home Assistant and loaded into dashboards."""

from unittest.mock import patch

from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.typing import ClientSessionGenerator

from custom_components.lunatico_dragonfly import CARD_URL

from .conftest import Dragonfly, setup_integration


async def test_card_script_is_served(
    hass: HomeAssistant, direct: Dragonfly, hass_client: ClientSessionGenerator
) -> None:
    await setup_integration(hass, direct)

    response = await (await hass_client()).get(CARD_URL)

    assert response.status == 200
    assert "customElements.define(CARD_TYPE, DragonflyCard)" in await response.text()


async def test_card_is_loaded_into_dashboards_with_the_version_in_its_address(
    hass: HomeAssistant, direct: Dragonfly
) -> None:
    hass.config.components.add("frontend")

    with patch("custom_components.lunatico_dragonfly.add_extra_js_url") as add_extra_js_url:
        await setup_integration(hass, direct)

    (url,) = [call.args[1] for call in add_extra_js_url.call_args_list]
    assert url.startswith(f"{CARD_URL}?v=0.")
