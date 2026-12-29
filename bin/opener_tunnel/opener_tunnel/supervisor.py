"""Supervise the SSH tunnel and socket listener as a single service."""

from __future__ import annotations

import logging
import signal
import subprocess
from contextlib import contextmanager
from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Sequence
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


class _StopRequest:
    def __init__(self) -> None:
        self._requested = False

    def request(self, _signum: int, _frame: FrameType | None) -> None:
        self._requested = True

    def is_requested(self) -> bool:
        return self._requested


def run_supervisor(
    server: _Listener,
    tunnel_command: Sequence[str],
    stop_requested: Callable[[], bool],
    *,
    start_process: Callable[[list[str]], _Process] = subprocess.Popen,
    poll_interval: float = 0.25,
) -> int:
    """Serve while the SSH child runs; return one if it exits without a stop request."""
    logger = logging.getLogger(__name__)
    server.start()
    try:
        logger.info("socket listener started")
        tunnel = start_process(list(tunnel_command))
        try:
            logger.info("ssh tunnel started")
            while not stop_requested():
                exit_code = tunnel.poll()
                if exit_code is not None:
                    logger.warning("ssh tunnel exited with code %s", exit_code)
                    return 1
                server.accept_once(timeout=poll_interval)
            return 0
        finally:
            logger.info("cleanup started")
            if tunnel.poll() is None:
                tunnel.terminate()
                tunnel.wait()
    finally:
        server.close()
        logger.info("cleanup completed")


@contextmanager
def stop_on_signals() -> Generator[Callable[[], bool]]:
    """Provide a lock-free stop check for SIGINT and SIGTERM within the context."""
    previous_handlers: dict[signal.Signals, Callable[[int, FrameType | None], object] | int | None] = {}
    stopping = _StopRequest()
    try:
        for signal_number in (signal.SIGINT, signal.SIGTERM):
            previous_handlers[signal_number] = signal.signal(signal_number, stopping.request)
        yield stopping.is_requested
    finally:
        for signal_number, handler in previous_handlers.items():
            signal.signal(signal_number, handler)
