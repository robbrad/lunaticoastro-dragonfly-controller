"""Clients for a Lunatico Dragonfly: one talks to it directly, one through the REST bridge.

Both offer the same three operations (DragonflyClient), so nothing else in the
integration knows which is in use.

Directly, the Dragonfly serves its command protocol over HTTP: GET /slp/relio/rldgrd/0/3
runs the command ``!relio rldgrd 0 3#`` and returns the same text reply as the
UDP protocol, ``!relio rldgrd 0 3:0#``: the command echoed, then ':' and a
payload. A negative payload is an error code, and an unknown command gets
``!error relio nosuchcmd:error -30 unknown command#``. Every reply is HTTP 200.
Checked against a real Dragonfly, firmware 6.27, on 2026-12-17.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from enum import StrEnum
from http import HTTPStatus
from typing import Protocol

import aiohttp

CHANNEL_COUNT = 8  # a Dragonfly has 8 relays and 8 inputs
DIRECT_REQUEST_TIMEOUT = aiohttp.ClientTimeout(total=5)
# The bridge makes dozens of UDP exchanges per request, each with its own retries.
BRIDGE_REQUEST_TIMEOUT = aiohttp.ClientTimeout(total=20)
DRAGONFLY_MODEL_CODE = 4
BRIDGE_ENERGISED = "closed"  # the bridge reports relay contacts: "closed" means energised
BRIDGE_RELEASED = "open"


class Connection(StrEnum):
    """How the integration reaches the Dragonfly."""

    DIRECT = "direct"
    BRIDGE = "bridge"


class DragonflyError(Exception):
    """Base class for every failure talking to the Dragonfly."""


class DragonflyConnectionError(DragonflyError):
    """The Dragonfly could not be reached, or did not answer in time."""


class DragonflyReplyError(DragonflyError):
    """The Dragonfly answered with an error, or with something that is not a reply to the command."""


class DragonflyUnreachableError(DragonflyError):
    """The bridge answered, but the Dragonfly behind it did not."""


class BridgeTooOldError(DragonflyError):
    """The bridge predates version 0.16, which added each sensor's on/off state."""


class RelayNotChangedError(DragonflyError):
    """The Dragonfly accepted a relay change, but reading the relay back disagrees."""


@dataclass(frozen=True, slots=True)
class DragonflyState:
    """Every relay and input, as read in one poll. True is an energised relay or an active input."""

    relays: tuple[bool, ...]
    sensors: tuple[bool, ...]


@dataclass(frozen=True, slots=True)
class DragonflyInfo:
    """What does not change while the Dragonfly runs: firmware, and the labels set in it."""

    firmware: str
    relay_names: tuple[str, ...]
    sensor_names: tuple[str, ...]


class DragonflyClient(Protocol):
    """What the integration needs from a Dragonfly, however it is reached."""

    # Where a person can open the device (or the bridge) in a browser.
    configuration_url: str

    async def get_info(self) -> DragonflyInfo:
        """Read the firmware version and the label of every relay and input."""

    async def get_state(self) -> DragonflyState:
        """Read every relay and every input."""

    async def set_relay(self, index: int, *, energised: bool) -> None:
        """Energise or release a relay, raising unless it is confirmed to have changed."""


def create_client(session: aiohttp.ClientSession, connection: Connection, host: str, port: int) -> DragonflyClient:
    """Return the client for the chosen kind of connection."""
    if connection is Connection.BRIDGE:
        return BridgeClient(session, host, port)
    return DirectClient(session, host, port)


class DirectClient:
    """Talks to the Dragonfly itself. Requests are sent one at a time; it is a small embedded device."""

    def __init__(self, session: aiohttp.ClientSession, host: str, port: int) -> None:
        """Create a client for the Dragonfly at host:port, using the caller's session."""
        self._session = session
        self._request_lock = asyncio.Lock()
        self.base_url = f"http://{host}:{port}"
        self.configuration_url = self.base_url

    async def get_firmware(self) -> str:
        """Return the firmware version, e.g. '6.27'.

        Raises DragonflyReplyError if the device is a different Lunatico product.
        """
        code = _number(await self._command("seletek", "version"))
        model = (code // 1000) % 10
        if model != DRAGONFLY_MODEL_CODE:
            raise DragonflyReplyError(f"Version code {code} is not a Dragonfly's")
        return f"{(code // 100) % 10}.{code % 100:02d}"

    async def get_info(self) -> DragonflyInfo:
        """Read the firmware version and the label of every relay and input."""
        firmware = await self.get_firmware()
        relay_names = [await self._name("getreldata", index) for index in range(CHANNEL_COUNT)]
        sensor_names = [await self._name("getsendata", index) for index in range(CHANNEL_COUNT)]
        return DragonflyInfo(firmware, tuple(relay_names), tuple(sensor_names))

    async def get_state(self) -> DragonflyState:
        """Read every relay and every input."""
        relays = _number(await self._command("relio", "relayreadall"))
        sensors = _number(await self._command("relio", "sensorreadalldig"))
        return DragonflyState(_bits(relays), _bits(sensors))

    async def set_relay(self, index: int, *, energised: bool) -> None:
        """Energise or release a relay, then read it back.

        Raises RelayNotChangedError if the relay does not read back as asked.
        """
        wanted = int(energised)
        await self._command("relio", "rlset", 2, index, wanted)
        actual = _number(await self._command("relio", "rldgrd", 0, index))
        if actual != wanted:
            raise RelayNotChangedError(f"Relay {index} reads {actual} after setting it to {wanted}")

    async def _name(self, command: str, index: int) -> str:
        return (await self._command("relio", command, index)).split(",")[0].strip()

    async def _command(self, group: str, command: str, *arguments: int) -> str:
        """Run one command and return its payload."""
        words = [group, command, *(str(argument) for argument in arguments)]
        url = f"{self.base_url}/slp/{'/'.join(words)}"
        try:
            async with self._request_lock, self._session.get(url, timeout=DIRECT_REQUEST_TIMEOUT) as response:
                response.raise_for_status()
                reply = (await response.text()).strip()
        except (aiohttp.ClientError, TimeoutError) as error:
            raise DragonflyConnectionError(f"Cannot reach the Dragonfly at {self.base_url}: {error!r}") from error

        echo = f"!{' '.join(words)}:"
        if not reply.startswith(echo) or not reply.endswith("#"):
            raise DragonflyReplyError(f"Unexpected reply to '{' '.join(words)}': {reply[:80]!r}")
        payload = reply[len(echo) : -1]
        if payload.startswith("-") and payload[1:].isdigit():
            raise DragonflyReplyError(f"The Dragonfly returned error {payload} for '{' '.join(words)}'")
        return payload


def _number(payload: str) -> int:
    if not payload.isdigit():
        raise DragonflyReplyError(f"Expected a number from the Dragonfly, got {payload!r}")
    return int(payload)


def _bits(mask: int) -> tuple[bool, ...]:
    """Channel n is bit n of the mask."""
    return tuple(bool(mask >> index & 1) for index in range(CHANNEL_COUNT))


class BridgeClient:
    """Talks to the REST bridge (server.py in this repository), which talks UDP to the Dragonfly.

    The bridge's relay interlock, if configured, applies to every change made here.
    """

    def __init__(self, session: aiohttp.ClientSession, host: str, port: int) -> None:
        """Create a client for the bridge at host:port, using the caller's session."""
        self._session = session
        self.base_url = f"http://{host}:{port}"
        self.configuration_url = f"{self.base_url}/docs"

    async def get_info(self) -> DragonflyInfo:
        """Read the firmware version and the label of every relay and input.

        Raises DragonflyUnreachableError if the bridge is up but the Dragonfly is not,
        and BridgeTooOldError if the bridge does not report sensors' on/off states.
        """
        health = await self._request("GET", "/health")
        relays, sensors = _channels(await self._request("GET", "/all"))
        if any("active" not in sensor for sensor in sensors):
            raise BridgeTooOldError("The bridge is older than version 0.16; update its Docker image")
        # The bridge reports e.g. "Dragonfly fwv 6.27".
        firmware = str(health.get("dragonfly") or "").rpartition("fwv ")[2]
        return DragonflyInfo(
            firmware, tuple(str(relay["name"]) for relay in relays), tuple(str(sensor["name"]) for sensor in sensors)
        )

    async def get_state(self) -> DragonflyState:
        """Read every relay and every input."""
        relays, sensors = _channels(await self._request("GET", "/all"))
        try:
            return DragonflyState(
                tuple(_bridge_relay_energised(relay["state"]) for relay in relays),
                tuple(sensor["active"] is True for sensor in sensors),
            )
        except KeyError as error:
            raise DragonflyReplyError(f"The bridge's reply is missing {error}") from error

    async def set_relay(self, index: int, *, energised: bool) -> None:
        """Energise or release a relay. The bridge reads the relay back before answering.

        Raises DragonflyReplyError if the bridge's interlock refuses, or the relay did not change.
        """
        state = BRIDGE_ENERGISED if energised else BRIDGE_RELEASED
        await self._request("PUT", f"/relay/{index}", {"state": state})

    async def _request(self, method: str, path: str, params: dict[str, str] | None = None) -> dict[str, object]:
        try:
            async with self._session.request(
                method, self.base_url + path, params=params, timeout=BRIDGE_REQUEST_TIMEOUT
            ) as response:
                status = response.status
                body = await response.json(content_type=None)
        except (aiohttp.ClientError, TimeoutError) as error:
            raise DragonflyConnectionError(f"Cannot reach the bridge at {self.base_url}: {error!r}") from error
        except ValueError as error:
            raise DragonflyReplyError(f"The bridge at {self.base_url} did not answer with JSON") from error

        if not isinstance(body, dict):
            raise DragonflyReplyError(f"Unexpected reply from the bridge: {body!r}")
        if status == HTTPStatus.OK:
            return body
        detail = str(body.get("detail") or body.get("dragonfly") or f"HTTP {status}")
        if status in (HTTPStatus.SERVICE_UNAVAILABLE, HTTPStatus.GATEWAY_TIMEOUT):
            raise DragonflyUnreachableError(detail)
        raise DragonflyReplyError(detail)


def _channels(body: dict[str, object]) -> tuple[list[dict[str, object]], list[dict[str, object]]]:
    """The relays and sensors in the body of the bridge's GET /all."""
    relays, sensors = body.get("relays"), body.get("sensors")
    for channels in (relays, sensors):
        if not (
            isinstance(channels, list)
            and len(channels) == CHANNEL_COUNT
            and all(isinstance(channel, dict) and "name" in channel for channel in channels)
        ):
            raise DragonflyReplyError("The reply does not list 8 relays and 8 sensors as the bridge's does")
    return relays, sensors  # type: ignore[return-value]


def _bridge_relay_energised(state: object) -> bool:
    if state == BRIDGE_ENERGISED:
        return True
    if state == BRIDGE_RELEASED:
        return False
    raise DragonflyReplyError(f"Relay state {state!r} from the bridge is neither 'open' nor 'closed'")
