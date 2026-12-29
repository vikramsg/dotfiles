import re
import signal
import sys

import pytest

from opener_tunnel.supervisor import run_supervisor, stop_on_signals


def test_tunnel_exit_makes_supervisor_exit_and_close_the_listener() -> None:
    # GIVEN
    server = FakeServer()
    tunnel = FakeTunnel(running_polls=1)
    command = ["ssh", "-N", "vm"]

    # WHEN
    result = run_supervisor(server, command, lambda: False, start_process=tunnel.start)

    # THEN
    assert result == 1
    assert tunnel.commands == [command]
    assert server.started
    assert server.closed
    assert not tunnel.terminated


def test_stop_request_terminates_and_waits_for_the_tunnel() -> None:
    # GIVEN
    server = FakeServer()
    tunnel = FakeTunnel(running_polls=100)

    # WHEN
    result = run_supervisor(server, ["ssh"], lambda: True, start_process=tunnel.start)

    # THEN
    assert result == 0
    assert server.started
    assert server.closed
    assert tunnel.terminated
    assert tunnel.waited


def test_real_tunnel_process_exit_is_reported() -> None:
    # GIVEN
    server = FakeServer()
    command = [sys.executable, "-c", "raise SystemExit(3)"]

    # WHEN
    result = run_supervisor(server, command, lambda: False, poll_interval=0.01)

    # THEN
    assert result == 1
    assert server.closed


def test_listener_closes_when_termination_fails() -> None:
    # GIVEN
    server = FakeServer()
    tunnel = FakeTunnel(running_polls=100)
    message = "could not terminate tunnel"
    tunnel.terminate_error = OSError(message)

    # WHEN
    with pytest.raises(OSError, match=re.escape(message)):
        run_supervisor(server, ["ssh"], lambda: True, start_process=tunnel.start)

    # THEN
    assert server.closed


@pytest.mark.parametrize("stop_signal", [signal.SIGTERM, signal.SIGINT])
def test_stop_signals_request_shutdown_and_restore_previous_handler(stop_signal: signal.Signals) -> None:
    # GIVEN
    previous_handler = signal.getsignal(stop_signal)

    # WHEN
    with stop_on_signals() as stop_requested:
        initially_requested = stop_requested()
        signal.raise_signal(stop_signal)
        requested_after_signal = stop_requested()

    # THEN
    assert not initially_requested
    assert requested_after_signal
    assert signal.getsignal(stop_signal) == previous_handler


class FakeServer:
    def __init__(self) -> None:
        self.started = False
        self.closed = False

    def start(self) -> None:
        self.started = True

    def accept_once(self, *, timeout: float) -> bool:
        assert timeout > 0
        return False

    def close(self) -> None:
        self.closed = True


class FakeTunnel:
    """A child process that runs for `running_polls` polls, then exits with 255."""

    def __init__(self, running_polls: int) -> None:
        self.running_polls = running_polls
        self.commands: list[list[str]] = []
        self.terminate_error: OSError | None = None
        self.terminated = False
        self.waited = False

    def start(self, command: list[str]) -> FakeTunnel:
        self.commands.append(command)
        return self

    def poll(self) -> int | None:
        if self.terminated:
            return -signal.SIGTERM
        if self.running_polls > 0:
            self.running_polls -= 1
            return None
        return 255

    def terminate(self) -> None:
        if self.terminate_error is not None:
            raise self.terminate_error
        self.terminated = True

    def wait(self) -> int:
        self.waited = True
        return -signal.SIGTERM
