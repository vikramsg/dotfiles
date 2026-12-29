"""Supervise the SSH tunnel and socket listener as a single service."""

from __future__ import annotations

import logging
import signal
import subprocess
from contextlib import contextmanager
from functools import partial
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Sequence
    from threading import Event
    from types import FrameType


class _Listener(Protocol):
    def start(self) -> None:
        """Start accepting requests."""

    def accept_once(self, *, timeout: float) -> bool:
        """Handle one connection or return false on timeout."""

    def close(self) -> None:
        """Release the listener."""


class _Process(Protocol):
    def poll(self) -> int | None:
        """Return the exit status if the process has exited."""

    def terminate(self) -> None:
        """Request termination of the child."""

    def wait(self) -> int:
        """Reap the child and return its exit status."""


def _request_stop(stop_event: Event, _signum: int, _frame: FrameType | None) -> None:
    stop_event.set()


class Supervisor:
    """Run the socket listener while the SSH tunnel runs as a child process.

    The tunnel's output goes to this process's stdout/stderr, which lch logs. When
    the tunnel exits, run() returns 1 so that launchd's KeepAlive restarts the service.
    """

    def __init__(
        self,
        server: _Listener,
        tunnel_command: Sequence[str],
        stop_event: Event,
        *,
        start_process: Callable[[list[str]], _Process] = subprocess.Popen,
        poll_interval: float = 0.25,
    ) -> None:
        """Use the stop event to shut down both resources at the end of an accept cycle."""
        self.server = server
        self.tunnel_command = list(tunnel_command)
        self.stop_event = stop_event
        self.start_process = start_process
        self.poll_interval = poll_interval

    def run(self) -> int:
        """Return zero on a requested stop or one if the tunnel exits on its own."""
        logger = logging.getLogger(__name__)
        self.server.start()
        try:
            logger.info("socket listener started")
            tunnel = self.start_process(self.tunnel_command)
            try:
                logger.info("ssh tunnel started")
                while not self.stop_event.is_set():
                    exit_code = tunnel.poll()
                    if exit_code is not None:
                        logger.warning("ssh tunnel exited with code %s", exit_code)
                        return 1
                    self.server.accept_once(timeout=self.poll_interval)
                return 0
            finally:
                logger.info("cleanup started")
                if tunnel.poll() is None:
                    tunnel.terminate()
                    tunnel.wait()
        finally:
            self.server.close()
            logger.info("cleanup completed")


@contextmanager
def stop_on_signals(stop_event: Event) -> Generator[None]:
    """Set the stop event on SIGINT or SIGTERM until leaving the context."""
    previous_handlers: dict[signal.Signals, Callable[[int, FrameType | None], object] | int | None] = {}
    request_stop = partial(_request_stop, stop_event)
    try:
        for signal_number in (signal.SIGINT, signal.SIGTERM):
            previous_handlers[signal_number] = signal.signal(signal_number, request_stop)
        yield
    finally:
        for signal_number, handler in previous_handlers.items():
            signal.signal(signal_number, handler)
