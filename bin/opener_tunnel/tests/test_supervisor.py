import sys
import threading

from opener_tunnel.supervisor import Supervisor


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
        self.terminated = False
        self.waited = False

    def poll(self) -> int | None:
        if self.terminated:
            return -15
        if self.running_polls > 0:
            self.running_polls -= 1
            return None
        return 255

    def terminate(self) -> None:
        self.terminated = True

    def wait(self) -> int:
        self.waited = True
        return -15


def test_tunnel_exit_makes_supervisor_exit_and_close_the_listener():
    server = FakeServer()
    tunnel = FakeTunnel(running_polls=1)
    started: list[list[str]] = []

    def start_process(command: list[str]) -> FakeTunnel:
        started.append(command)
        return tunnel

    result = Supervisor(
        server, ["ssh", "-N", "vm"], threading.Event(), start_process=start_process
    ).run()

    assert result == 1
    assert started == [["ssh", "-N", "vm"]]
    assert server.started and server.closed
    assert not tunnel.terminated


def test_stop_request_terminates_and_waits_for_the_tunnel():
    server = FakeServer()
    tunnel = FakeTunnel(running_polls=100)
    stop_event = threading.Event()
    stop_event.set()

    result = Supervisor(server, ["ssh"], stop_event, start_process=lambda _: tunnel).run()

    assert result == 0
    assert server.started and server.closed
    assert tunnel.terminated and tunnel.waited


def test_real_tunnel_process_exit_is_reported():
    server = FakeServer()
    command = [sys.executable, "-c", "raise SystemExit(3)"]

    result = Supervisor(server, command, threading.Event(), poll_interval=0.01).run()

    assert result == 1
    assert server.closed
