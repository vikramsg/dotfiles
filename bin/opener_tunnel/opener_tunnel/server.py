"""Serve browser requests over the local Unix socket."""

from __future__ import annotations

import logging
import socket
import stat
import subprocess
import time
from typing import TYPE_CHECKING
from urllib.parse import urlsplit

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from pathlib import Path


class InvalidRequestError(ValueError):
    """Raised when a socket message is not a valid browser request."""


def _run_browser(command: list[str]) -> None:
    subprocess.run(command, check=True, timeout=5)


def _read_url(connection: socket.socket, *, timeout: float) -> str:
    max_request_bytes = 8192
    deadline = time.monotonic() + timeout
    payload = bytearray()
    while b"\n" not in payload and len(payload) <= max_request_bytes:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("timed out")
        connection.settimeout(remaining)
        chunk = connection.recv(min(4096, max_request_bytes + 1 - len(payload)))
        if not chunk:
            break
        payload.extend(chunk)
    if len(payload) > max_request_bytes:
        raise InvalidRequestError("request is too large")

    message, separator, remainder = bytes(payload).partition(b"\n")
    if not separator:
        raise InvalidRequestError("request must end with a newline")
    if remainder:
        raise InvalidRequestError("request must contain one URL")
    try:
        url = message.removesuffix(b"\r").decode("utf-8")
        parsed = urlsplit(url)
        host = parsed.hostname
    except ValueError as exc:
        raise InvalidRequestError("URL is malformed") from exc
    if parsed.scheme.lower() not in {"http", "https"} or host in (None, ""):
        raise InvalidRequestError("URL is malformed")
    return url


class UnixSocketServer:
    """Own the local listener and dispatch one browser command per valid request."""

    def __init__(
        self,
        socket_path: Path,
        browser_command: Sequence[str],
        *,
        run_command: Callable[[list[str]], None] = _run_browser,
        request_timeout: float = 5,
    ) -> None:
        """Set the request deadline in seconds, independently of the accept timeout."""
        self.socket_path = socket_path
        self.browser_command = list(browser_command)
        self.run_command = run_command
        self.request_timeout = request_timeout
        self._listener: socket.socket | None = None
        self._owned_identity: tuple[int, int] | None = None

    def _open_url(self, url: str) -> bool:
        try:
            self.run_command([*self.browser_command, url])
        except subprocess.SubprocessError:
            # Process exceptions include argv, which can contain private URLs.
            return False
        return True

    def _handle_request(self, connection: socket.socket) -> None:
        logger = logging.getLogger(__name__)
        # SSH connects this socket before its channel confirmation reaches the VM.
        # Forwarded URL bytes can therefore arrive a full network round trip later.
        try:
            url = _read_url(connection, timeout=self.request_timeout)
            opened = self._open_url(url)
        except (InvalidRequestError, OSError) as exc:
            logger.warning("browser request rejected: %s", exc)
            response = f"ERROR: {exc}\n".encode()
        else:
            if opened:
                logger.info("browser request accepted")
                response = b"OK\n"
            else:
                logger.error("browser request rejected: browser command failed")
                response = b"ERROR: browser command failed\n"
        try:
            connection.settimeout(self.request_timeout)
            connection.sendall(response)
        except OSError as exc:
            logger.warning("browser response delivery failed: %s", exc)

    def start(self) -> None:
        """Bind and listen, leaving any preexisting socket in place on failure."""
        listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            listener.bind(str(self.socket_path))
            socket_stat = self.socket_path.lstat()
        except BaseException:
            listener.close()
            raise
        self._listener = listener
        self._owned_identity = (socket_stat.st_dev, socket_stat.st_ino)
        try:
            listener.listen()
        except BaseException:
            self.close()
            raise

    def accept_once(self, *, timeout: float) -> bool:
        """Handle one connection, returning false if none arrives within `timeout` seconds."""
        if self._listener is None:
            raise RuntimeError("socket listener is not started")
        self._listener.settimeout(timeout)
        try:
            connection, _address = self._listener.accept()
        except TimeoutError:
            return False

        with connection:
            self._handle_request(connection)
        return True

    def close(self) -> None:
        """Close the listener and remove its socket unless the path has been replaced."""
        if self._listener is not None:
            self._listener.close()
            self._listener = None

        owned_identity = self._owned_identity
        self._owned_identity = None
        if owned_identity is None:
            return
        try:
            socket_stat = self.socket_path.lstat()
        except FileNotFoundError:
            return
        if (
            socket_stat.st_dev,
            socket_stat.st_ino,
        ) == owned_identity and stat.S_ISSOCK(socket_stat.st_mode):
            self.socket_path.unlink()
