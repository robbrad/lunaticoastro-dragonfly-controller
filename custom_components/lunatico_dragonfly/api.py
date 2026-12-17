"""Client for the HTTP API built into the Lunatico Dragonfly.

The Dragonfly serves its command protocol over HTTP: GET /slp/relio/rldgrd/0/3
runs the command ``!relio rldgrd 0 3#`` and returns the same text reply as the
UDP protocol, ``!relio rldgrd 0 3:0#``: the command echoed, then ':' and a
payload. A negative payload is an error code, and an unknown command gets
``!error relio nosuchcmd:error -30 unknown command#``. Every reply is HTTP 200.
Checked against a real Dragonfly, firmware 6.27, on 2026-12-17.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass

import aiohttp

CHANNEL_COUNT = 8  # a Dragonfly has 8 relays and 8 inputs
REQUEST_TIMEOUT = aiohttp.ClientTimeout(total=5)
DRAGONFLY_MODEL_CODE = 4


class DragonflyError(Exception):
    """Base class for every failure talking to the Dragonfly."""


class DragonflyConnectionError(DragonflyError):
    """The Dragonfly could not be reached, or did not answer in time."""


class DragonflyReplyError(DragonflyError):
    """The Dragonfly answered with an error, or with something that is not a reply to the command."""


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


class DragonflyClient:
    """Talks to one Dragonfly. Requests are sent one at a time; it is a small embedded device."""

    def __init__(self, session: aiohttp.ClientSession, host: str, port: int) -> None:
        """Create a client for the Dragonfly at host:port, using the caller's session."""
        self._session = session
        self._request_lock = asyncio.Lock()
        self.base_url = f"http://{host}:{port}"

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
            async with self._request_lock, self._session.get(url, timeout=REQUEST_TIMEOUT) as response:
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
