"""UDP client for the Lunatico Dragonfly dome/relay controller.

Protocol notes (checked against a real Dragonfly, firmware 6.27, 2026-12-03):
every reply echoes the command up to its closing '#', then ':' and a payload,
for example ``!relio rldgrd 0 1#`` -> ``!relio rldgrd 0 1:0#``. A negative
payload is an error code (``-5`` for a bad relay id), and an unknown command
gets ``!error relio nosuchcmd:error -30 unknown command#``.

Because replies echo their command, the client matches each reply to the
command it sent and discards anything else, such as a late reply to an earlier
command. Without that, a stale reply could be read as the answer to the next
question, for example reporting a pressed roof button as released.
"""
import logging
import re
import socket
import time
from types import TracebackType

logger = logging.getLogger(__name__)

DEFAULT_TIMEOUT_SECONDS = 2.0
DEFAULT_ATTEMPTS = 3
REPLY_BUFFER_BYTES = 1024
SENSOR_COUNT = 8
RELAY_STATES = {"0": "open", "1": "closed"}  # relay contacts: "closed" means energised
ERROR_CODE = re.compile(r"-\d+")


class DragonflyError(Exception):
    """Base class for every failure talking to the Dragonfly."""


class DragonflyTimeoutError(DragonflyError, TimeoutError):
    """The Dragonfly sent no matching reply within the timeout, on every attempt."""


class DragonflyConnectionError(DragonflyError, ConnectionError):
    """The UDP socket failed (for example, the network is unreachable)."""


class DragonflyCommandError(DragonflyError):
    """The Dragonfly answered with an error (an error code or an !error reply)."""


class DragonflyProtocolError(DragonflyError):
    """The Dragonfly answered, but the payload was not what the command returns."""


class DragonFlyDomeController:
    OPERATIVES = ["", "Bootloader", "Error"]
    MODELS = ["Error", "Seletek", "Armadillo", "Platypus", "Dragonfly"]

    def __init__(self, ip: str, port: int, timeout: float = DEFAULT_TIMEOUT_SECONDS) -> None:
        """Create a client for the Dragonfly at ip:port. Use it as a context manager."""
        self.ip = ip
        self.port = port
        self.timeout = timeout
        self.sock: socket.socket | None = None

    def __enter__(self) -> "DragonFlyDomeController":
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_value: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        if self.sock:
            self.sock.close()

    def send_command(self, command: str, attempts: int = DEFAULT_ATTEMPTS) -> str:
        """Send a command and return the Dragonfly's full reply to that command.

        Replies to other commands are discarded. Retries only on silence, so pass
        attempts=1 for commands that must not be repeated (such as a toggle).

        Raises:
            DragonflyTimeoutError: no matching reply on any attempt.
            DragonflyCommandError: the Dragonfly answered with an error.
            DragonflyConnectionError: the socket failed.
        """
        if self.sock is None:
            raise RuntimeError("Connection not established; use the controller as a context manager.")
        if not command.endswith("#"):
            raise ValueError(f"Dragonfly commands end with '#': {command!r}")

        for attempt in range(1, attempts + 1):
            try:
                self._discard_pending_replies()
                self.sock.sendto(command.encode(), (self.ip, self.port))
                reply = self._await_reply_to(command)
            except OSError as error:
                raise DragonflyConnectionError(f"Socket error during command '{command}': {error}") from error
            if reply is not None:
                return reply
            logger.warning("No reply to %r (attempt %d of %d)", command, attempt, attempts)
        raise DragonflyTimeoutError(f"Command '{command}' timed out after {attempts} attempt(s)")

    def _discard_pending_replies(self) -> None:
        """Drop late replies to earlier commands that are already waiting on the socket."""
        assert self.sock is not None
        self.sock.setblocking(False)
        try:
            while True:
                stale, _ = self.sock.recvfrom(REPLY_BUFFER_BYTES)
                logger.info("Discarded stale reply %r", stale)
        except BlockingIOError:
            pass
        finally:
            self.sock.setblocking(True)

    def _await_reply_to(self, command: str) -> str | None:
        """Return the reply that answers command, or None if none arrives in time."""
        assert self.sock is not None
        echo = command[:-1] + ":"
        deadline = time.monotonic() + self.timeout
        while (remaining := deadline - time.monotonic()) > 0:
            self.sock.settimeout(remaining)
            try:
                data, _ = self.sock.recvfrom(REPLY_BUFFER_BYTES)
            except TimeoutError:
                return None
            reply = data.decode(errors="replace").strip()
            if reply.startswith(echo):
                payload = reply[len(echo):].rstrip("#")
                if ERROR_CODE.fullmatch(payload):
                    raise DragonflyCommandError(f"Dragonfly returned error code {payload} for '{command}'")
                return reply
            if self._is_error_reply_to(reply, command):
                raise DragonflyCommandError(f"Dragonfly rejected '{command}': {reply}")
            logger.info("Ignored reply %r while waiting for %r", reply, command)
        return None

    @staticmethod
    def _is_error_reply_to(reply: str, command: str) -> bool:
        """True for an '!error <verb>:...' reply whose verb starts this command."""
        if not reply.startswith("!error ") or ":" not in reply:
            return False
        verb = "!" + reply[len("!error "):reply.index(":")]
        return command.startswith(verb)

    @staticmethod
    def _payload(reply: str) -> str:
        return reply.split(":", 1)[1].rstrip("#")

    def get_relay_status(self, relay_id: int) -> str:
        """Return 'closed' (energised) or 'open' for a relay.

        Raises DragonflyProtocolError for any other answer, rather than guessing:
        callers use this to check that a roof button has been released.
        """
        reply = self.send_command(f"!relio rldgrd 0 {relay_id}#")
        payload = self._payload(reply)
        if payload not in RELAY_STATES:
            raise DragonflyProtocolError(f"Relay {relay_id} state {payload!r} is neither 0 nor 1")
        return RELAY_STATES[payload]

    def get_sensor_status(self, sensor_id: int) -> str:
        """Return a sensor's raw analogue reading, as the Dragonfly reports it."""
        reply = self.send_command(f"!relio snanrd 0 {sensor_id}#")
        payload = self._payload(reply)
        if not payload.isdigit():
            raise DragonflyProtocolError(f"Sensor {sensor_id} reading {payload!r} is not a number")
        return payload

    def get_active_sensors(self) -> list[bool]:
        """Return, for each sensor in order, whether the Dragonfly reads it as active.

        This is the Dragonfly's own on/off reading, using the threshold set in it.
        """
        reply = self.send_command("!relio sensorreadalldig#")
        payload = self._payload(reply)
        if not payload.isdigit():
            raise DragonflyProtocolError(f"Sensor states {payload!r} are not a number")
        return [bool(int(payload) >> sensor_id & 1) for sensor_id in range(SENSOR_COUNT)]

    def get_relay_data(self, relay_id: int) -> str:
        """Return the relay's configuration reply with its state appended after a comma."""
        relay_data = self.send_command(f"!relio getreldata {relay_id}#")
        return relay_data + "," + self.get_relay_status(relay_id)

    def get_sensor_data(self, sensor_id: int) -> str:
        """Return the sensor's configuration reply with its reading appended after a comma."""
        sensor_data = self.send_command(f"!relio getsendata {sensor_id}#")
        return sensor_data + "," + self.get_sensor_status(sensor_id)

    @staticmethod
    def parse_relay_info(relay_string: str) -> dict[str, object]:
        """Parse get_relay_data output into name, is_active and state."""
        parts = relay_string.split(",")
        return {
            "name": parts[0].split(":")[-1],
            "is_active": parts[3] == "1",
            "state": parts[-1],
        }

    @staticmethod
    def parse_sensor_info(sensor_string: str) -> dict[str, object]:
        """Parse get_sensor_data output into name and value."""
        parts = sensor_string.split(",")
        return {"name": parts[0].split(":")[-1], "value": parts[-1]}

    @staticmethod
    def parse_version_response(response: str) -> int:
        """Return the numeric version code from a '!seletek version' reply."""
        match = re.search(r"(\d+)", response)
        if match:
            return int(match.group(1))
        raise ValueError("No numeric version info found in response.")

    def change_relay_state(self, relay_id: int) -> str:
        """Toggle a relay. Sent once and never retried, since a repeat would toggle it back."""
        return self.send_command(f"!relio rlchg 2 {relay_id} 1#", attempts=1)

    def set_relay_state(self, relay_id: int, state: str) -> str:
        """Set a relay to 'closed' (energised) or 'open'. Safe to retry: it sets, not toggles."""
        if state not in ("open", "closed"):
            raise ValueError(f"Relay state must be 'open' or 'closed', not {state!r}")
        state_val = "1" if state == "closed" else "0"
        return self.send_command(f"!relio rlset 2 {relay_id} {state_val}#")

    def echo(self) -> str | None:
        """Return the model and firmware, e.g. 'Dragonfly fwv 6.27', or None if unparseable."""
        response = self.send_command("!seletek version#")
        try:
            res = self.parse_version_response(self._payload(response))
        except ValueError:
            logger.warning("Unparseable version reply %r", response)
            return None

        oper = res // 10000  # Operational mode
        model = (res // 1000) % 10  # Model
        fwmaj = (res // 100) % 10  # Firmware major version
        fwmin = res % 100  # Firmware minor version

        if oper >= len(self.OPERATIVES):
            oper = -1
        if model >= len(self.MODELS):
            model = 0

        version_info = f"{self.OPERATIVES[oper]} {self.MODELS[model]} fwv {fwmaj}.{fwmin}".strip()
        if self.MODELS[model] != "Dragonfly":
            logger.warning("Detected model is %s while Dragonfly model is expected.", self.MODELS[model])
        return version_info
