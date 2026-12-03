"""The Dragonfly client library (published on PyPI), against a fake Dragonfly."""
import pytest

from dragonfly_dome.controller import (
    DragonflyCommandError,
    DragonFlyDomeController,
    DragonflyTimeoutError,
)

TIMEOUT = 0.2


def test_relay_status_for_an_id_the_dragonfly_rejects_raises_command_error(dragonfly):
    with DragonFlyDomeController("127.0.0.1", dragonfly.port, timeout=TIMEOUT) as controller:

        with pytest.raises(DragonflyCommandError, match="-5"):
            controller.get_relay_status(99)


def test_unknown_command_raises_command_error_with_the_dragonflys_message(dragonfly):
    with DragonFlyDomeController("127.0.0.1", dragonfly.port, timeout=TIMEOUT) as controller:

        with pytest.raises(DragonflyCommandError, match="unknown command"):
            controller.send_command("!relio nosuchcmd 0#")


def test_set_relay_state_with_an_unknown_state_raises_value_error(dragonfly):
    with DragonFlyDomeController("127.0.0.1", dragonfly.port, timeout=TIMEOUT) as controller:

        with pytest.raises(ValueError, match="sideways"):
            controller.set_relay_state(3, "sideways")

    assert dragonfly.received == []


def test_toggling_a_relay_is_sent_once_and_never_retried(dragonfly):
    dragonfly.faults = ["silent"] * 3

    with DragonFlyDomeController("127.0.0.1", dragonfly.port, timeout=TIMEOUT) as controller:
        with pytest.raises(DragonflyTimeoutError):
            controller.change_relay_state(3)

    assert dragonfly.received == ["!relio rlchg 2 3 1#"]


def test_timeout_error_is_still_a_builtin_timeout_error_for_existing_callers(dragonfly):
    dragonfly.faults = ["silent"] * 3

    with DragonFlyDomeController("127.0.0.1", dragonfly.port, timeout=TIMEOUT) as controller:
        with pytest.raises(TimeoutError):
            controller.get_relay_status(0)
