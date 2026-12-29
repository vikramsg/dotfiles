import re
import signal
import sys
import threading

import pytest

from opener_tunnel.supervisor import Supervisor


def test_tunnel_exit_makes_supervisor_exit_and_close_the_listener() -> None:
    # GIVEN
    server = FakeServer()
    tunnel = FakeTunnel(running_polls=1)
    command = ["ssh", "-N", "vm"]

    # WHEN
    result = Supervisor(server, command, threading.Event(), start_process=tunnel.start).run()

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
    stop_event = threading.Event()
    stop_event.set()

    # WHEN
    result = Supervisor(server, ["ssh"], stop_event, start_process=tunnel.start).run()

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
    result = Supervisor(server, command, threading.Event(), poll_interval=0.01).run()

    # THEN
    assert result == 1
    assert server.closed


def test_listener_closes_when_termination_fails() -> None:
    # GIVEN
    server = FakeServer()
    tunnel = FakeTunnel(running_polls=100)
    message = "could not terminate tunnel"
    tunnel.terminate_error = OSError(message)
    stop_event = threading.Event()
    stop_event.set()

    # WHEN
    with pytest.raises(OSError, match=re.escape(message)):
        Supervisor(server, ["ssh"], stop_event, start_process=tunnel.start).run()

    # THEN
    assert server.closed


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
