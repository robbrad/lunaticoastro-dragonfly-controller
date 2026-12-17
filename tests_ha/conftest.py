"""Fixtures that run Home Assistant against a fake Dragonfly, with nothing mocked in between.

The fake is tests/fake_dragonfly.py, whose replies were captured from a real
Dragonfly. It is reached both ways the integration supports, and most tests run
once for each:

- directly, served as the real one serves it: GET /slp/<group>/<command>/<args>;
- through the real bridge (server.py), which talks UDP to the fake.
"""

import threading
from collections.abc import AsyncIterator, Iterator, Mapping
from dataclasses import dataclass
from datetime import timedelta

import pytest
import uvicorn
from aiohttp import web
from aiohttp.test_utils import TestServer
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.lunatico_dragonfly.api import Connection
from custom_components.lunatico_dragonfly.const import CONF_CONNECTION, DOMAIN
from server import Settings, create_app
from tests.fake_dragonfly import FakeDragonfly

HOST = "127.0.0.1"
LIMIT_REACHED = 930
LIMIT_NOT_REACHED = 15
BRIDGE_INTERLOCKED_RELAYS = (0, 1)


@dataclass(frozen=True)
class Dragonfly:
    """A fake Dragonfly and one way of reaching it. Change `device` to move relays and inputs."""

    device: FakeDragonfly
    connection: Connection
    port: int

    @property
    def address(self) -> dict[str, object]:
        """The config entry data that reaches this Dragonfly."""
        return {CONF_CONNECTION: self.connection.value, CONF_HOST: HOST, CONF_PORT: self.port}

    @property
    def relay_changes(self) -> list[str]:
        """The relay-setting commands the device received, e.g. 'relio rlset 2 0 1'."""
        return [command.strip("!#") for command in self.device.received if " rlset " in command]


@pytest.fixture(autouse=True)
def _enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Let Home Assistant load the integration from custom_components/."""


@pytest.fixture
def device(socket_enabled: None) -> Iterator[FakeDragonfly]:
    fake = FakeDragonfly()
    yield fake
    fake.stop()


@pytest.fixture
async def direct(device: FakeDragonfly) -> AsyncIterator[Dragonfly]:
    """The fake Dragonfly, reached through its own HTTP API."""

    async def run_command(request: web.Request) -> web.Response:
        command = f"!{request.match_info['command'].replace('/', ' ')}#"
        device.received.append(command)
        if device.offline:
            return web.Response(status=500, text="Internal Server Error")
        return web.Response(text=device.reply(command) + "\n")

    app = web.Application()
    app.router.add_get("/slp/{command:.+}", run_command)
    server = TestServer(app)
    await server.start_server()
    yield Dragonfly(device, Connection.DIRECT, server.port)
    await server.close()


@pytest.fixture
def bridge(device: FakeDragonfly) -> Iterator[Dragonfly]:
    """The fake Dragonfly, reached through the real bridge with its roof relays interlocked."""
    settings = Settings(
        dragonfly_ip=HOST,
        dragonfly_port=device.port,
        interlocked_relays=(BRIDGE_INTERLOCKED_RELAYS,),
        reply_timeout_seconds=0.05,
    )
    server = uvicorn.Server(uvicorn.Config(create_app(settings), host=HOST, port=0, log_level="warning"))
    thread = threading.Thread(target=server.run)
    thread.start()
    while not server.started:
        thread.join(timeout=0.01)
        assert thread.is_alive(), "the bridge failed to start"
    yield Dragonfly(device, Connection.BRIDGE, server.servers[0].sockets[0].getsockname()[1])
    server.should_exit = True
    thread.join()


@pytest.fixture(params=list(Connection))
def dragonfly(request: pytest.FixtureRequest, direct: Dragonfly, bridge: Dragonfly) -> Dragonfly:
    """The fake Dragonfly, reached each way in turn."""
    return bridge if request.param is Connection.BRIDGE else direct


async def setup_integration(
    hass: HomeAssistant, dragonfly: Dragonfly, options: Mapping[str, object] | None = None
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
