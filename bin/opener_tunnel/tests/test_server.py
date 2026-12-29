import socket
import subprocess
import sys
import threading
from typing import TYPE_CHECKING

import pytest

from opener_tunnel.server import UnixSocketServer

if TYPE_CHECKING:
    from collections.abc import Generator
    from pathlib import Path


def test_valid_url_reaches_configured_browser_command(
    server: UnixSocketServer, browser: BrowserRunner, client: socket.socket
) -> None:
    # GIVEN
    thread = threading.Thread(target=server.accept_once, kwargs={"timeout": 2})
    url = "https://example.com/path?q=1"

    # WHEN
    thread.start()
    client.sendall(f"{url}\n".encode())
    response = client.recv(8192)
    thread.join(timeout=3)
    server.close()

    # THEN
    assert not thread.is_alive()
    assert response == b"OK\n"
    assert browser.calls == [["browser", "--new-window", url]]
    assert not server.socket_path.exists()


@pytest.mark.parametrize(
    "url", ["file:///tmp/a", "javascript:alert(1)", "not-a-url", "https:///path", "https://:443/path"]
)
def test_rejects_invalid_urls(
    server: UnixSocketServer, browser: BrowserRunner, client: socket.socket, url: str
) -> None:
    # GIVEN
    thread = threading.Thread(target=server.accept_once, kwargs={"timeout": 2})

    # WHEN
    thread.start()
    client.sendall(f"{url}\n".encode())
    response = client.recv(8192)
    thread.join(timeout=3)

    # THEN
    assert browser.calls == []
    assert response == b"ERROR: URL is malformed\n"


def test_url_arriving_after_poll_interval_is_opened(
    server: UnixSocketServer, browser: BrowserRunner, client: socket.socket
) -> None:
    # GIVEN
    poll_interval = 0.01
    thread = threading.Thread(target=server.accept_once, kwargs={"timeout": poll_interval})
    url = "https://example.com/delayed"

    # WHEN
    thread.start()
    threading.Event().wait(0.1)
    client.sendall(f"{url}\n".encode())
    response = client.recv(8192)
    thread.join(timeout=3)

    # THEN
    assert response == b"OK\n"
    assert browser.calls == [["browser", "--new-window", url]]


def test_browser_timeout_is_reported(server: UnixSocketServer, browser: BrowserRunner, client: socket.socket) -> None:
    # GIVEN
    browser.failure = subprocess.TimeoutExpired("browser", 5)
    thread = threading.Thread(target=server.accept_once, kwargs={"timeout": 2})

    # WHEN
    thread.start()
    client.sendall(b"https://example.com/\n")
    response = client.recv(8192)
    thread.join(timeout=3)

    # THEN
    assert response == b"ERROR: browser command failed\n"


def test_browser_nonzero_exit_is_reported(socket_directory: Path) -> None:
    # GIVEN
    command = [sys.executable, "-c", "raise SystemExit(1)"]
    server = UnixSocketServer(socket_directory / "s", command)
    server.start()
    thread = threading.Thread(target=server.accept_once, kwargs={"timeout": 2})

    # WHEN
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
            client.settimeout(3)
            client.connect(str(server.socket_path))
            thread.start()
            client.sendall(b"https://example.com/\n")
            response = client.recv(8192)
            thread.join(timeout=3)
    finally:
        server.close()

    # THEN
    assert response == b"ERROR: browser command failed\n"


def test_incomplete_request_expires_and_next_request_succeeds(
    server: UnixSocketServer, browser: BrowserRunner, client: socket.socket
) -> None:
    # GIVEN
    first_request = threading.Thread(target=server.accept_once, kwargs={"timeout": 2})
    next_request = threading.Thread(target=server.accept_once, kwargs={"timeout": 2})
    url = "https://example.com/complete"

    # WHEN
    first_request.start()
    client.sendall(b"https://example.com/incomplete")
    incomplete_reply = client.recv(8192)
    first_request.join(timeout=3)
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as next_client:
        next_client.connect(str(server.socket_path))
        next_client.settimeout(3)
        next_request.start()
        next_client.sendall(f"{url}\n".encode())
        complete_reply = next_client.recv(8192)
        next_request.join(timeout=3)

    # THEN
    assert incomplete_reply == b"ERROR: timed out\n"
    assert complete_reply == b"OK\n"
    assert browser.calls == [["browser", "--new-window", url]]


def test_cleanup_preserves_replacement_path(server: UnixSocketServer) -> None:
    # GIVEN
    socket_path = server.socket_path
    socket_path.unlink()
    socket_path.write_text("not the owned socket")

    # WHEN
    server.close()

    # THEN
    assert socket_path.read_text() == "not the owned socket"


class BrowserRunner:
    def __init__(self) -> None:
        self.calls: list[list[str]] = []
        self.failure: subprocess.SubprocessError | None = None

    def run(self, command: list[str]) -> None:
        self.calls.append(command)
        if self.failure is not None:
            raise self.failure


@pytest.fixture
def browser() -> BrowserRunner:
    return BrowserRunner()


@pytest.fixture
def server(socket_directory: Path, browser: BrowserRunner) -> Generator[UnixSocketServer]:
    server = UnixSocketServer(
        socket_directory / "s", ["browser", "--new-window"], run_command=browser.run, request_timeout=1
    )
    server.start()
    try:
        yield server
    finally:
        server.close()


@pytest.fixture
def client(server: UnixSocketServer) -> Generator[socket.socket]:
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
        connection.settimeout(3)
        connection.connect(str(server.socket_path))
        yield connection
