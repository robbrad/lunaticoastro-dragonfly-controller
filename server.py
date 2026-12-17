"""HTTP bridge to a Lunatico Dragonfly: read sensors and relays, and set relays.

Run with `uvicorn server:app`. Configuration comes from environment variables
(see Settings.from_env). Response shapes are relied on by Home Assistant, both
by YAML rest sensors and by this repository's integration in bridge mode
(GET /all, GET /health, PUT /relay/{id}?state=...), so only ever add to them.
"""
import logging
import os
import threading
from enum import Enum
from typing import Annotated

from fastapi import FastAPI, Path, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, field_validator

from dragonfly_dome.controller import (
    DEFAULT_TIMEOUT_SECONDS,
    DragonFlyDomeController,
    DragonflyError,
    DragonflyTimeoutError,
)

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

RELAY_COUNT = 8
SENSOR_COUNT = 8
RelayId = Annotated[int, Path(ge=0, lt=RELAY_COUNT)]
SensorId = Annotated[int, Path(ge=0, lt=SENSOR_COUNT)]


class Status(str, Enum):
    """Relay contact state: 'closed' energises the relay (presses the button)."""

    OPEN = "open"
    CLOSED = "closed"


class Settings(BaseModel):
    """Bridge configuration, parsed once at startup."""

    model_config = ConfigDict(frozen=True)

    dragonfly_ip: str = "127.0.0.1"
    dragonfly_port: int = 10000
    # Pairs of relays that must never be energised together, e.g. roof open/close buttons.
    interlocked_relays: tuple[tuple[int, int], ...] = ()
    reply_timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS

    @field_validator("interlocked_relays")
    @classmethod
    def _valid_pairs(cls, pairs: tuple[tuple[int, int], ...]) -> tuple[tuple[int, int], ...]:
        for first, second in pairs:
            if first == second or not (0 <= first < RELAY_COUNT and 0 <= second < RELAY_COUNT):
                raise ValueError(f"Interlock pair {first}:{second} must be two different relays 0-{RELAY_COUNT - 1}")
        return pairs

    @classmethod
    def from_env(cls) -> "Settings":
        """Read DRAGONFLY_IP, DRAGONFLY_PORT, DRAGONFLY_TIMEOUT_SECONDS and RELAY_INTERLOCK.

        RELAY_INTERLOCK lists relay pairs as "a:b", comma-separated, e.g. "0:1".
        """
        pairs = tuple(
            tuple(int(relay) for relay in pair.split(":"))
            for pair in os.getenv("RELAY_INTERLOCK", "").split(",")
            if pair.strip()
        )
        return cls(
            dragonfly_ip=os.getenv("DRAGONFLY_IP", cls.model_fields["dragonfly_ip"].default),
            dragonfly_port=int(os.getenv("DRAGONFLY_PORT", str(cls.model_fields["dragonfly_port"].default))),
            interlocked_relays=pairs,
            reply_timeout_seconds=float(os.getenv("DRAGONFLY_TIMEOUT_SECONDS", str(DEFAULT_TIMEOUT_SECONDS))),
        )


class RelayInterlockError(Exception):
    """Refused: energising this relay while its interlocked partner is energised."""


class RelayNotChangedError(Exception):
    """The Dragonfly acknowledged a relay change, but reading the relay back disagrees."""


def create_app(settings: Settings) -> FastAPI:
    """Build the bridge API for the Dragonfly described by settings."""
    app = FastAPI(title="Dragonfly bridge")
    partner_of = {a: b for a, b in settings.interlocked_relays} | {b: a for a, b in settings.interlocked_relays}
    # One relay change at a time, so the interlock check and the change can't interleave.
    relay_write_lock = threading.Lock()
    logger.info("Dragonfly at %s:%d, interlocked relays %s",
                settings.dragonfly_ip, settings.dragonfly_port, settings.interlocked_relays or "none")

    def connect() -> DragonFlyDomeController:
        return DragonFlyDomeController(settings.dragonfly_ip, settings.dragonfly_port,
                                       timeout=settings.reply_timeout_seconds)

    def error(status_code: int, exc: Exception) -> JSONResponse:
        logger.error("%s: %s", type(exc).__name__, exc)
        return JSONResponse(status_code=status_code, content={"detail": str(exc)})

    @app.exception_handler(DragonflyTimeoutError)
    def dragonfly_timeout(_: Request, exc: DragonflyTimeoutError) -> JSONResponse:
        return error(504, exc)

    @app.exception_handler(DragonflyError)
    def dragonfly_failed(_: Request, exc: DragonflyError) -> JSONResponse:
        return error(502, exc)

    @app.exception_handler(RelayNotChangedError)
    def relay_not_changed(_: Request, exc: RelayNotChangedError) -> JSONResponse:
        return error(502, exc)

    @app.exception_handler(RelayInterlockError)
    def relay_interlocked(_: Request, exc: RelayInterlockError) -> JSONResponse:
        return error(409, exc)

    @app.get("/sensor/{sensor_id}")
    def get_sensor_data(sensor_id: SensorId) -> dict[str, object]:
        with connect() as controller:
            return {"sensor": read_sensors(controller)[sensor_id]}

    @app.get("/relay/{relay_id}")
    def get_relay_data(relay_id: RelayId) -> dict[str, object]:
        with connect() as controller:
            return {"relay": controller.parse_relay_info(controller.get_relay_data(relay_id))}

    @app.get("/sensors")
    def get_all_sensor_data() -> dict[str, object]:
        with connect() as controller:
            return {"sensors": read_sensors(controller)}

    @app.get("/relays")
    def get_all_relay_data() -> dict[str, object]:
        with connect() as controller:
            return {"relays": read_relays(controller)}

    @app.get("/all")
    def get_all_data() -> dict[str, object]:
        with connect() as controller:
            return {"sensors": read_sensors(controller), "relays": read_relays(controller)}

    @app.put("/relay/{relay_id}")
    def set_relay_state(relay_id: RelayId, state: Status) -> dict[str, object]:
        """Set a relay, refusing to energise one whose interlocked partner is energised."""
        with relay_write_lock, connect() as controller:
            partner = partner_of.get(relay_id)
            if state is Status.CLOSED and partner is not None and controller.get_relay_status(partner) == "closed":
                raise RelayInterlockError(f"Relay {relay_id} not energised: interlocked relay {partner} is energised")
            reply = controller.set_relay_state(relay_id, state.value)
            actual = controller.get_relay_status(relay_id)
            if actual != state.value:
                raise RelayNotChangedError(f"Relay {relay_id} is still {actual} after setting it {state.value}")
            logger.info("Relay %d set %s", relay_id, actual)
            return {"status": reply, "relay_id": relay_id, "state": actual}

    @app.get("/health")
    def health() -> JSONResponse:
        """200 with the Dragonfly's firmware if it answers, else 503."""
        try:
            with connect() as controller:
                version = controller.echo()
        except DragonflyError as exc:
            logger.warning("Health check: Dragonfly not answering: %s", exc)
            return JSONResponse(status_code=503, content={"bridge": "ok", "dragonfly": f"unreachable: {exc}"})
        return JSONResponse(content={"bridge": "ok", "dragonfly": version})

    return app


def read_sensors(controller: DragonFlyDomeController) -> list[dict[str, object]]:
    """Each sensor's name, raw reading, and whether the Dragonfly reads it as active."""
    active = controller.get_active_sensors()
    return [
        controller.parse_sensor_info(controller.get_sensor_data(i)) | {"active": active[i]}
        for i in range(SENSOR_COUNT)
    ]


def read_relays(controller: DragonFlyDomeController) -> list[dict[str, object]]:
    return [controller.parse_relay_info(controller.get_relay_data(i)) for i in range(RELAY_COUNT)]


app = create_app(Settings.from_env())

if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="0.0.0.0", port=8080)
