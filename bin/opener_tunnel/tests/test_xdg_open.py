import socket
import subprocess
import sys
import threading
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from collections.abc import Generator


WRAPPER = Path(__file__).resolve().parents[2] / "xdg-open"


def test_wrapper_accepts_explicit_browser_success(
    wrapper_peer: socket.socket, wrapper_environment: dict[str, str]
) -> None:
    # GIVEN
    peer = BrowserPeer(wrapper_peer, reply=b"OK\n")
    thread = threading.Thread(target=peer.respond)
    url = "https://example.com/pr"

    # WHEN
    thread.start()
    result = subprocess.run(
        ["/bin/bash", str(WRAPPER), url],
        env=wrapper_environment,
        capture_output=True,
        text=True,
        timeout=3,
        check=False,
    )
    thread.join(timeout=3)

    # THEN
    assert result.returncode == 0
    assert peer.received == f"{url}\n".encode()


@pytest.mark.parametrize("reply", [b"ERROR: browser command failed\n", b"", b"unexpected\n", None])
def test_wrapper_fails_without_explicit_browser_success(
    wrapper_peer: socket.socket, wrapper_environment: dict[str, str], reply: bytes | None
) -> None:
    # GIVEN
    peer = BrowserPeer(wrapper_peer, reply=reply)
    thread = threading.Thread(target=peer.respond)
    url = "https://example.com/pr"

    # WHEN
    thread.start()
    result = subprocess.run(
        ["/bin/bash", str(WRAPPER), url],
        env=wrapper_environment,
        capture_output=True,
        text=True,
        timeout=3,
        check=False,
    )
    thread.join(timeout=3)

    # THEN
    assert result.returncode != 0
    assert peer.received == f"{url}\n".encode()
    assert result.stderr


def test_wrapper_fails_when_socket_is_missing(wrapper_environment: dict[str, str]) -> None:
    # GIVEN
    url = "https://example.com/"

    # WHEN
    result = subprocess.run(
        ["/bin/bash", str(WRAPPER), url],
        env=wrapper_environment,
        capture_output=True,
        text=True,
        timeout=3,
        check=False,
    )

    # THEN
    assert result.returncode != 0


def test_wrapper_fails_when_socket_has_no_listener(socket_directory: Path, wrapper_environment: dict[str, str]) -> None:
    # GIVEN
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as listener:
        listener.bind(str(socket_directory / ".opener.sock"))

    # WHEN
    result = subprocess.run(
        ["/bin/bash", str(WRAPPER), "https://example.com/"],
        env=wrapper_environment,
        capture_output=True,
        text=True,
        timeout=3,
        check=False,
    )

    # THEN
    assert result.returncode != 0


class BrowserPeer:
    def __init__(self, listener: socket.socket, *, reply: bytes | None) -> None:
        self.listener = listener
        self.reply = reply
        self.received = b""

    def respond(self) -> None:
        with self.listener.accept()[0] as connection:
            connection.settimeout(3)
            self.received = connection.recv(8192)
            if self.reply is None:
                # Wait for the client to give up on receiving a reply.
                connection.recv(1)
            else:
                connection.sendall(self.reply)


@pytest.fixture
def wrapper_peer(socket_directory: Path) -> Generator[socket.socket]:
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as listener:
        listener.settimeout(3)
        listener.bind(str(socket_directory / ".opener.sock"))
        listener.listen()
        yield listener


@pytest.fixture
def wrapper_environment(socket_directory: Path) -> dict[str, str]:
    # Run the Linux branch on macOS with a socket-backed netcat test double.
    nc = socket_directory / "nc"
    nc.write_text(
        f"#!{Path(sys.executable).resolve()}\n"
        "import socket, sys\n"
        "s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)\n"
        "s.settimeout(0.1)\n"
        "s.connect(sys.argv[-1])\n"
        "s.sendall(sys.stdin.buffer.read())\n"
        "try:\n"
        " while data := s.recv(8192): sys.stdout.buffer.write(data)\n"
        "except TimeoutError: pass\n"
    )
    nc.chmod(0o755)
    return {"HOME": str(socket_directory), "OSTYPE": "linux-gnu", "PATH": str(socket_directory)}
