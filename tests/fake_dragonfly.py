"""A fake Dragonfly that speaks the real UDP protocol, for tests.

Reply formats were captured from a real Dragonfly (firmware 6.27) on 2026-12-03:
every reply echoes the command up to its closing '#', then ':' and a payload, e.g.
    !relio rldgrd 0 1#  ->  !relio rldgrd 0 1:0#
    !relio rlset 2 7 0# ->  !relio rlset 2 7 0:0#
    unknown command     ->  !error relio nosuchcmd:error -30 unknown command#
    bad relay id        ->  !relio rldgrd 0 99:-5#
and, on 2026-12-17, the read-all commands, which return one bit per channel:
    !relio relayreadall#     ->  !relio relayreadall:0#
    !relio sensorreadalldig# ->  !relio sensorreadalldig:6#

Faults can be queued to test how the client copes with a misbehaving device.
"""
import re
import socket
import threading
from collections.abc import Iterable
from dataclasses import dataclass, field

RELAY_COUNT = 8
SENSOR_COUNT = 8
FIRMWARE_CODE = 4627  # model 4 (Dragonfly), firmware 6.27
DIGITAL_THRESHOLD = 512  # an input reads as active above this, as configured in the real device


@dataclass
class FakeDragonfly:
    relay_names: list[str] = field(default_factory=lambda: [
        "roof_control_open", "roof_control_close", "", "obsy_main_light", "", "", "", ""])
    sensor_names: list[str] = field(default_factory=lambda: [
        "open_limiter", "closed_limiter", "cloudwatcher", "tilt_sensor", "", "", "", "is_horizontal"])
    relays: list[int] = field(default_factory=lambda: [0] * RELAY_COUNT)
    sensors: list[int] = field(default_factory=lambda: [15, 930, 957, 10, 11, 10, 11, 10])
    # Faults, consumed one per incoming command: "silent", "stale", "garbage", or "ignore_set".
    faults: list[str] = field(default_factory=list)
    received: list[str] = field(default_factory=list)
    firmware_code: int = FIRMWARE_CODE
    # While True, nothing is answered, as if the Dragonfly were switched off.
    offline: bool = False
    # While True, relay changes are acknowledged but not made.
    ignores_relay_changes: bool = False
    # Replaces the reply to every command, to stand in for some other device.
    canned_reply: str | None = None

    def __post_init__(self) -> None:
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._sock.bind(("127.0.0.1", 0))
        self._sock.settimeout(0.1)
        self.port = self._sock.getsockname()[1]
        self._running = True
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._running = False
        self._thread.join(timeout=2)
        self._sock.close()

    def _serve(self) -> None:
        while self._running:
            try:
                data, addr = self._sock.recvfrom(1024)
            except TimeoutError:
                continue
            command = data.decode().strip()
            self.received.append(command)
            fault = self.faults.pop(0) if self.faults else None
            if fault == "silent" or self.offline:
                continue
            if fault == "stale":
                # A late reply to an earlier, different command arrives first.
                self._sock.sendto(b"!relio rldgrd 0 6:1#", addr)
            if fault == "garbage":
                self._sock.sendto(b"\x00not a dragonfly reply", addr)
                continue
            reply = self.reply(command, ignore_set=(fault == "ignore_set"))
            self._sock.sendto(reply.encode(), addr)

    def reply(self, command: str, ignore_set: bool = False) -> str:
        """The reply a real Dragonfly gives to command, over UDP or its HTTP API alike."""
        if self.canned_reply is not None:
            return self.canned_reply
        ignore_set = ignore_set or self.ignores_relay_changes
        echo = command[:-1]  # without the closing '#'
        if command == "!seletek version#":
            return f"{echo}:{self.firmware_code}#"
        if command == "!relio relayreadall#":
            return f"{echo}:{_bitmask(self.relays)}#"
        if command == "!relio sensorreadalldig#":
            return f"{echo}:{_bitmask(self._digital(i) for i in range(SENSOR_COUNT))}#"
        if m := re.fullmatch(r"!relio sndgrd 0 (\d+)#", command):
            i = int(m[1])
            return f"{echo}:{self._digital(i)}#" if i < SENSOR_COUNT else f"{echo}:-5#"
        if m := re.fullmatch(r"!relio rldgrd 0 (\d+)#", command):
            return f"{echo}:{self._relay(int(m[1]))}#"
        if m := re.fullmatch(r"!relio getreldata (\d+)#", command):
            i = int(m[1])
            return f"{echo}:{self.relay_names[i]},Open1,Closed1,0,0,2000#" if i < RELAY_COUNT else f"{echo}:-5#"
        if m := re.fullmatch(r"!relio getsendata (\d+)#", command):
            i = int(m[1])
            return f"{echo}:{self.sensor_names[i]},Open,Closed,0,512,1024#" if i < SENSOR_COUNT else f"{echo}:-5#"
        if m := re.fullmatch(r"!relio snanrd 0 (\d+)#", command):
            i = int(m[1])
            return f"{echo}:{self.sensors[i]}#" if i < SENSOR_COUNT else f"{echo}:-5#"
        if m := re.fullmatch(r"!relio rlset 2 (\d+) ([01])#", command):
            i = int(m[1])
            if i >= RELAY_COUNT:
                return f"{echo}:-5#"
            if not ignore_set:
                self.relays[i] = int(m[2])
            return f"{echo}:0#"
        verb = command.strip("!#").split(" ")[:2]
        return f"!error {' '.join(verb)}:error -30 unknown command#"

    def _relay(self, i: int) -> int:
        return self.relays[i] if i < RELAY_COUNT else -5

    def _digital(self, i: int) -> int:
        return int(self.sensors[i] > DIGITAL_THRESHOLD)


def _bitmask(bits: Iterable[int]) -> int:
    """Channel n is bit n, as in the Dragonfly's read-all replies."""
    return sum(bit << index for index, bit in enumerate(bits))
