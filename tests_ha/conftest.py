"""Fixtures that run Home Assistant against a fake Dragonfly over real HTTP.

The fake is tests/fake_dragonfly.py, whose replies were captured from a real
Dragonfly, served the way the real one serves them: GET /slp/<group>/<command>/<args>.
"""

from collections.abc import AsyncIterator, Mapping
from dataclasses import dataclass, field
from datetime import timedelta

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.lunatico_dragonfly.const import DOMAIN
from tests.fake_dragonfly import FakeDragonfly

LIMIT_REACHED = 930
LIMIT_NOT_REACHED = 15


@dataclass
class HttpDragonfly:
    """A fake Dragonfly on the network. Change `device` to move relays and inputs."""

    device: FakeDragonfly
    host: str = ""
    port: int = 0
    # While True, every request fails, as if the Dragonfly had crashed.
    broken: bool = False
    # While True, relay changes are acknowledged but not made.
    ignores_relay_changes: bool = False
    # Overrides the reply to every command, to stand in for some other web server.
    canned_reply: str | None = None
    requests: list[str] = field(default_factory=list)

    @property
    def address(self) -> dict[str, object]:
        return {CONF_HOST: self.host, CONF_PORT: self.port}

    @property
    def relay_changes(self) -> list[str]:
        """The relay-setting commands received, e.g. 'relio rlset 2 0 1'."""
        return [command for command in self.requests if " rlset " in command]

    async def handle(self, request: web.Request) -> web.Response:
        command = request.match_info["command"].replace("/", " ")
        self.requests.append(command)
        if self.broken:
            return web.Response(status=500, text="Internal Server Error")
        if self.canned_reply is not None:
            return web.Response(text=self.canned_reply)
        return web.Response(text=self.device.reply(f"!{command}#", ignore_set=self.ignores_relay_changes) + "\n")


@pytest.fixture(autouse=True)
def _enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Let Home Assistant load the integration from custom_components/."""


@pytest.fixture
async def dragonfly(socket_enabled: None) -> AsyncIterator[HttpDragonfly]:
    device = FakeDragonfly()
    fake = HttpDragonfly(device)
    app = web.Application()
    app.router.add_get("/slp/{command:.+}", fake.handle)
    server = TestServer(app)
    await server.start_server()
    fake.host, fake.port = "127.0.0.1", server.port
    yield fake
    await server.close()
    device.stop()


async def setup_integration(
    hass: HomeAssistant, dragonfly: HttpDragonfly, options: Mapping[str, object] | None = None
) -> MockConfigEntry:
    entry = MockConfigEntry(domain=DOMAIN, title="Dragonfly", data=dragonfly.address, options=dict(options or {}))
    entry.add_to_hass(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    return entry


async def poll(hass: HomeAssistant, seconds: float = 10) -> None:
    """Move time on, and wait for the poll (and anything it started) to finish."""
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=seconds))
    await hass.async_block_till_done(wait_background_tasks=True)
