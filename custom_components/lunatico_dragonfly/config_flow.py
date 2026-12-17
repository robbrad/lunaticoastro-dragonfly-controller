"""Config and options flows for the Lunatico Dragonfly integration."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

import voluptuous as vol
from homeassistant.config_entries import (
    SOURCE_RECONFIGURE,
    ConfigEntryState,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import callback
from homeassistant.helpers import selector
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import (
    CHANNEL_COUNT,
    BridgeTooOldError,
    Connection,
    DragonflyConnectionError,
    DragonflyError,
    DragonflyUnreachableError,
    create_client,
)
from .const import (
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
    DEFAULT_BRIDGE_PORT,
    DEFAULT_DIRECT_PORT,
    DEFAULT_PULSE_SECONDS,
    DEFAULT_SCAN_INTERVAL_SECONDS,
    DEFAULT_TRAVEL_TIMEOUT_SECONDS,
    DOMAIN,
)
from .coordinator import DragonflyConfigEntry
from .options import ButtonMode

SAFETY_ENTITY_DOMAINS = ["binary_sensor", "input_boolean"]


def _seconds(minimum: float, maximum: float, step: float = 1) -> selector.NumberSelector:
    return selector.NumberSelector(
        selector.NumberSelectorConfig(
            min=minimum, max=maximum, step=step, unit_of_measurement="s", mode=selector.NumberSelectorMode.BOX
        )
    )


class DragonflyConfigFlow(ConfigFlow, domain=DOMAIN):
    """Asks how to reach the Dragonfly (directly or through the bridge) and checks it answers."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: DragonflyConfigEntry) -> DragonflyOptionsFlow:
        """Return the options flow."""
        return DragonflyOptionsFlow()

    async def async_step_user(self, user_input: dict[str, object] | None = None) -> ConfigFlowResult:
        """Add a Dragonfly: choose the kind of connection."""
        return self.async_show_menu(step_id="user", menu_options=list(Connection))

    async def async_step_reconfigure(self, user_input: dict[str, object] | None = None) -> ConfigFlowResult:
        """Change an existing entry's address or kind of connection."""
        return self.async_show_menu(step_id="reconfigure", menu_options=list(Connection))

    async def async_step_direct(self, user_input: dict[str, object] | None = None) -> ConfigFlowResult:
        """Ask for the Dragonfly's own address."""
        return await self._address_step(Connection.DIRECT, DEFAULT_DIRECT_PORT, user_input)

    async def async_step_bridge(self, user_input: dict[str, object] | None = None) -> ConfigFlowResult:
        """Ask for the REST bridge's address."""
        return await self._address_step(Connection.BRIDGE, DEFAULT_BRIDGE_PORT, user_input)

    async def _address_step(
        self, connection: Connection, default_port: int, user_input: dict[str, object] | None
    ) -> ConfigFlowResult:
        reconfiguring = self.source == SOURCE_RECONFIGURE
        errors: dict[str, str] = {}
        if user_input is not None:
            data = {
                CONF_CONNECTION: connection.value,
                CONF_HOST: str(user_input[CONF_HOST]).strip(),
                CONF_PORT: int(str(user_input[CONF_PORT])),
            }
            if not reconfiguring:
                self._async_abort_entries_match(data)
            errors = await self._check(connection, data)
            if not errors and reconfiguring:
                return self.async_update_reload_and_abort(self._get_reconfigure_entry(), data=data)
            if not errors:
                return self.async_create_entry(title="Dragonfly", data=data)

        shown: Mapping[str, object] = user_input or {}
        if not shown and reconfiguring and self._get_reconfigure_entry().data.get(CONF_CONNECTION) == connection:
            shown = self._get_reconfigure_entry().data
        schema = vol.Schema(
            {
                vol.Required(CONF_HOST, default=shown.get(CONF_HOST, vol.UNDEFINED)): selector.TextSelector(),
                vol.Required(CONF_PORT, default=shown.get(CONF_PORT, default_port)): vol.All(
                    vol.Coerce(int), vol.Range(min=1, max=65535)
                ),
            }
        )
        return self.async_show_form(step_id=connection.value, data_schema=schema, errors=errors)

    async def _check(self, connection: Connection, data: Mapping[str, object]) -> dict[str, str]:
        """Read the Dragonfly once, and say what is wrong if that fails."""
        client = create_client(
            async_get_clientsession(self.hass), connection, str(data[CONF_HOST]), int(str(data[CONF_PORT]))
        )
        try:
            await client.get_info()
        except DragonflyConnectionError:
            return {"base": "cannot_connect"}
        except DragonflyUnreachableError:
            return {"base": "dragonfly_unreachable"}
        except BridgeTooOldError:
            return {"base": "bridge_too_old"}
        except DragonflyError:
            return {"base": "not_a_bridge" if connection is Connection.BRIDGE else "not_a_dragonfly"}
        return {}


class DragonflyOptionsFlow(OptionsFlow):
    """Poll rate, and which relays and inputs are the roof."""

    async def async_step_init(self, user_input: dict[str, object] | None = None) -> ConfigFlowResult:
        """Choose what to change."""
        return self.async_show_menu(step_id="init", menu_options=["polling", "roof"])

    async def async_step_polling(self, user_input: dict[str, object] | None = None) -> ConfigFlowResult:
        """How often to read the Dragonfly."""
        options = self.config_entry.options
        if user_input is not None:
            return self.async_create_entry(
                data={**options, CONF_SCAN_INTERVAL: int(float(str(user_input[CONF_SCAN_INTERVAL])))}
            )
        schema = vol.Schema(
            {
                vol.Required(
                    CONF_SCAN_INTERVAL, default=options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL_SECONDS)
                ): _seconds(2, 300)
            }
        )
        return self.async_show_form(step_id="polling", data_schema=schema)

    async def async_step_roof(self, user_input: dict[str, object] | None = None) -> ConfigFlowResult:
        """Choose the roof's button relays and limit switches, or remove the roof."""
        options = {key: value for key, value in self.config_entry.options.items() if key != CONF_ROOF}
        errors: dict[str, str] = {}
        if user_input is not None:
            if not user_input[CONF_ROOF_ENABLED]:
                return self.async_create_entry(data=options)
            roof = _roof_from_form(user_input)
            if roof[CONF_OPEN_SENSOR] == roof[CONF_CLOSED_SENSOR]:
                errors["base"] = "same_sensor"
            elif roof[CONF_OPEN_RELAY] == roof[CONF_CLOSE_RELAY] and roof[CONF_BUTTON_MODE] != ButtonMode.PULSE:
                errors["base"] = "single_button_needs_pulse"
            else:
                return self.async_create_entry(data={**options, CONF_ROOF: roof})
        return self.async_show_form(step_id="roof", data_schema=self._roof_schema(user_input), errors=errors)

    def _roof_schema(self, user_input: Mapping[str, object] | None) -> vol.Schema:
        saved: Mapping[str, object] = self.config_entry.options.get(CONF_ROOF) or {}
        shown = user_input if user_input is not None else {CONF_ROOF_ENABLED: bool(saved), **saved}
        relay_names, sensor_names = self._channel_names()

        def channel(key: str, kind: str, names: Sequence[str], default: int) -> dict[vol.Marker, object]:
            choices = [
                selector.SelectOptionDict(value=str(index), label=f"{kind} {index + 1}" + (f": {name}" if name else ""))
                for index, name in enumerate(names)
            ]
            return {
                vol.Required(key, default=str(shown.get(key, default))): selector.SelectSelector(
                    selector.SelectSelectorConfig(options=choices, mode=selector.SelectSelectorMode.DROPDOWN)
                )
            }

        def entities(key: str) -> dict[vol.Marker, object]:
            return {
                vol.Optional(key, description={"suggested_value": shown.get(key, [])}): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain=SAFETY_ENTITY_DOMAINS, multiple=True)
                )
            }

        return vol.Schema(
            {
                vol.Required(CONF_ROOF_ENABLED, default=bool(shown.get(CONF_ROOF_ENABLED))): selector.BooleanSelector(),
                **channel(CONF_OPEN_RELAY, "Relay", relay_names, 0),
                **channel(CONF_CLOSE_RELAY, "Relay", relay_names, 1),
                **channel(CONF_OPEN_SENSOR, "Sensor", sensor_names, 0),
                **channel(CONF_CLOSED_SENSOR, "Sensor", sensor_names, 1),
                vol.Required(
                    CONF_BUTTON_MODE, default=shown.get(CONF_BUTTON_MODE, ButtonMode.HOLD_UNTIL_LIMIT)
                ): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=[mode.value for mode in ButtonMode],
                        translation_key=CONF_BUTTON_MODE,
                        mode=selector.SelectSelectorMode.LIST,
                    )
                ),
                vol.Required(
                    CONF_PULSE_SECONDS, default=shown.get(CONF_PULSE_SECONDS, DEFAULT_PULSE_SECONDS)
                ): _seconds(0.1, 10, step=0.1),
                vol.Required(
                    CONF_TRAVEL_TIMEOUT, default=shown.get(CONF_TRAVEL_TIMEOUT, DEFAULT_TRAVEL_TIMEOUT_SECONDS)
                ): _seconds(5, 900),
                **entities(CONF_MOVE_REQUIRES_ON),
                **entities(CONF_OPEN_BLOCKED_BY),
            }
        )

    def _channel_names(self) -> tuple[Sequence[str], Sequence[str]]:
        """The relay and input labels set in the Dragonfly, or blanks if it isn't loaded."""
        if self.config_entry.state is not ConfigEntryState.LOADED:
            return [""] * CHANNEL_COUNT, [""] * CHANNEL_COUNT
        info = self.config_entry.runtime_data.coordinator.info
        return info.relay_names, info.sensor_names


def _roof_from_form(user_input: Mapping[str, object]) -> dict[str, object]:
    return {
        **{
            key: int(str(user_input[key]))
            for key in (CONF_OPEN_RELAY, CONF_CLOSE_RELAY, CONF_OPEN_SENSOR, CONF_CLOSED_SENSOR)
        },
        CONF_BUTTON_MODE: str(user_input[CONF_BUTTON_MODE]),
        CONF_PULSE_SECONDS: float(str(user_input[CONF_PULSE_SECONDS])),
        CONF_TRAVEL_TIMEOUT: int(float(str(user_input[CONF_TRAVEL_TIMEOUT]))),
        CONF_MOVE_REQUIRES_ON: list(user_input.get(CONF_MOVE_REQUIRES_ON) or []),  # type: ignore[call-overload]
        CONF_OPEN_BLOCKED_BY: list(user_input.get(CONF_OPEN_BLOCKED_BY) or []),  # type: ignore[call-overload]
    }
