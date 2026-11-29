import logging
import signal
import subprocess
import threading
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager

from opener_tunnel.server import UnixSocketServer


LOGGER = logging.getLogger(__name__)


class Supervisor:
    """Run the socket listener while the SSH tunnel runs as a child process.

    The tunnel's output goes to this process's stdout/stderr, which lch logs. When
    the tunnel exits, run() returns 1 so that launchd's KeepAlive restarts the service.
    """

    def __init__(
        self,
        server: UnixSocketServer,
        tunnel_command: Sequence[str],
        stop_event: threading.Event,
        *,
        start_process: Callable[[list[str]], subprocess.Popen] = subprocess.Popen,
        poll_interval: float = 0.25,
    ) -> None:
        self.server = server
        self.tunnel_command = list(tunnel_command)
        self.stop_event = stop_event
        self.start_process = start_process
        self.poll_interval = poll_interval

    def run(self) -> int:
        tunnel: subprocess.Popen | None = None
        try:
            self.server.start()
            LOGGER.info("socket listener started")
            tunnel = self.start_process(self.tunnel_command)
            LOGGER.info("ssh tunnel started")
            while not self.stop_event.is_set():
                exit_code = tunnel.poll()
                if exit_code is not None:
                    LOGGER.warning("ssh tunnel exited with code %s", exit_code)
                    return 1
                self.server.accept_once(timeout=self.poll_interval)
            return 0
        finally:
            LOGGER.info("cleanup started")
            if tunnel is not None and tunnel.poll() is None:
                tunnel.terminate()
                tunnel.wait()
            self.server.close()
            LOGGER.info("cleanup completed")


@contextmanager
def stop_on_signals(stop_event: threading.Event) -> Iterator[None]:
    previous_handlers: dict[signal.Signals, signal.Handlers] = {}

    def request_stop(_signum: int, _frame: object) -> None:
        stop_event.set()

    for signal_number in (signal.SIGINT, signal.SIGTERM):
        previous_handlers[signal_number] = signal.signal(signal_number, request_stop)
    try:
        yield
    finally:
        for signal_number, handler in previous_handlers.items():
            signal.signal(signal_number, handler)
