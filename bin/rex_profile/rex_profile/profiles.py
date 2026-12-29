"""Rex profiles: Rex servers of their own, each opened in its own Rex app instance.

A profile <name> is the directory <root>/<name> and the Rex server that runs from it: its socket is
<root>/<name>/server.sock and its saved sessions are in <root>/<name>/state. Every server reads the same
config file, so keys and actions are shared. Server operations are scoped to the named profile.
"""

import fcntl
import os
import re
import shutil
import socket
import stat
import subprocess
from contextlib import contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Self
from urllib.parse import quote, unquote

from pydantic import BaseModel, ValidationError, model_validator

if TYPE_CHECKING:
    from collections.abc import Generator, Mapping, Sequence


class ProfileError(Exception):
    """A profile operation could not safely finish."""


class Profile(BaseModel, frozen=True, strict=True):
    """A named Rex server and its state directory underneath the profiles root."""

    name: str
    root: Path

    @model_validator(mode="after")
    def _validate_socket_path(self) -> Self:
        # Case-insensitive APFS would put `Work` and `work` in the same directory.
        if not re.fullmatch(r"[a-z0-9_-]+", self.name):
            raise ProfileError(f"{self.name!r}: use lower-case letters, digits, - and _")
        # macOS refuses a Unix socket path over 103 bytes. Rex checks this too, but only after setup made the directory.
        max_socket_bytes = 103
        if len(os.fsencode(self.socket)) > max_socket_bytes:
            raise ProfileError(
                f"{self.name!r}: the socket path {self.socket} is over {max_socket_bytes} bytes; use a shorter name"
            )
        return self

    @property
    def dir(self) -> Path:
        """The directory containing the socket, state, and runtime records."""
        return self.root / self.name

    @property
    def socket(self) -> Path:
        """The server's socket; Rex puts it here because setup starts it with REX_RUNTIME_DIR=<dir>."""
        return self.dir / "server.sock"

    @property
    def endpoint(self) -> str:
        """A percent-encoded Unix endpoint for Rex's `-S` option."""
        return f"unix://{quote(str(self.socket))}"

    def recorded_server_alive(self) -> bool:
        """Check for a runtime record that cannot rule out a live server.

        `server start` with REX_RUNTIME_DIR=<dir> writes `<dir>/servers/<id>/runtime.json` with the server's PID and
        removes it on a clean stop. A record left by a crash names a dead PID, or a reused one, which reads as alive.
        """
        for record in self.dir.glob("servers/*/runtime.json"):
            try:
                os.kill(_ServerPid.model_validate_json(record.read_bytes()).pid, 0)
            except ProcessLookupError:
                continue
            except PermissionError, ValidationError:
                # A malformed record or a PID owned by another user cannot show the server stopped.
                return True
            return True
        return False

    def has_dir(self) -> bool:
        """Check for the profile directory, refusing a file or symlink at its path."""
        if not self.dir.exists(follow_symlinks=False):
            return False
        if self.dir.is_symlink() or not self.dir.is_dir():
            raise ProfileError(f"{self.dir} is not a directory; leaving it")
        return True


class _ServerPid(BaseModel, frozen=True, strict=True):
    pid: int


class ServerStatus(_ServerPid):
    """A Rex server that answered `server status --json` on a profile's socket."""

    endpoint: str

    @classmethod
    def from_json(cls, text: str, profile: Profile) -> Self:
        """Parse a status reply, refusing one that is malformed or names another socket.

        Rex writes the endpoint the client dialed, percent-encoded and cleaned (`..` resolved, `/tmp` kept as
        dialed), so both sides are decoded and resolved before they are compared.
        """
        try:
            status = cls.model_validate_json(text)
        except ValidationError:
            raise ProfileError(f"{profile.endpoint} answered with a status Rex doesn't write: {text.strip()}") from None
        endpoint = status.endpoint
        socket_path = Path(unquote(endpoint.removeprefix("unix://")))
        if not endpoint.startswith("unix://") or socket_path.resolve() != profile.socket.resolve():
            raise ProfileError(f"{profile.endpoint} answered as {endpoint}, another server; leaving it")
        return status


def _run_rex(
    command: Sequence[str], environ: Mapping[str, str], args: Sequence[str], **extra_env: str
) -> subprocess.CompletedProcess[str]:
    # Autostart would use the default state. In a Rex terminal, REX_SERVER and REX_HOME target the main server.
    env = {key: value for key, value in environ.items() if key not in ("REX_SERVER", "REX_HOME")}
    return subprocess.run(
        [*command, "--autostart=false", *args], env=env | extra_env, capture_output=True, text=True, check=False
    )


def _check_stopped(profile: Profile, socket_state: str) -> None:
    if profile.recorded_server_alive():
        raise ProfileError(f"{profile.socket} {socket_state} but its server is running; leaving it")


def _start_server(profile: Profile, command: Sequence[str], environ: Mapping[str, str], config: Path) -> ServerStatus:
    # Rex's idempotent `server start` returns when the server is ready; verify its PID on this profile's socket.
    result = _run_rex(
        command,
        environ,
        ["server", "start", "--state-dir", str(profile.dir / "state"), "--config", str(config), "--json"],
        REX_RUNTIME_DIR=str(profile.dir),
    )
    if result.returncode != 0:
        raise ProfileError(f"rex server start failed for {profile.name}: {result.stderr.strip()}")
    try:
        pid = _ServerPid.model_validate_json(result.stdout).pid
    except ValidationError:
        raise ProfileError(f"rex server start printed no PID: {result.stdout.strip()}") from None
    status = probe_server(profile, command, environ)
    if status is None or status.pid != pid:
        raise ProfileError(f"rex server start reported PID {pid}, but {profile.endpoint} answers with {status}")
    return status


def _stop_server(profile: Profile, command: Sequence[str], environ: Mapping[str, str]) -> None:
    result = _run_rex(command, environ, ["-S", profile.endpoint, "server", "stop"], REX_RUNTIME_DIR=str(profile.dir))
    if result.returncode != 0:
        raise ProfileError(f"rex server stop failed for {profile.name}: {result.stderr.strip()}")
    if probe_server(profile, command, environ) is not None:
        raise ProfileError(f"rex server stop succeeded, but {profile.endpoint} still answers")


@contextmanager
def _profiles_lock(root: Path) -> Generator[None]:
    """Serialize changes so checking a socket and acting on it happen together.

    It is one file for every profile, outside their directories, so removing a profile never deletes a held lock.
    """
    root.mkdir(parents=True, exist_ok=True)
    with (root / ".lock").open("w", encoding="utf-8") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def probe_server(profile: Profile, command: Sequence[str], environ: Mapping[str, str]) -> ServerStatus | None:
    """Return the server on the profile's socket, or None when it has stopped.

    Raise ProfileError when the path is not a socket, a runtime record may name a live server behind a missing or
    refusing socket, or the listener does not answer as this profile's Rex server.
    """
    try:
        mode = profile.socket.lstat().st_mode
    except FileNotFoundError:
        # Unlinking a live server's socket does not stop it.
        _check_stopped(profile, "is missing")
        return None
    if not stat.S_ISSOCK(mode):
        raise ProfileError(f"{profile.socket} is not a socket; leaving it")
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as probe:
        # A listener whose queue is full can hold connect() open; give up after a second instead.
        probe.settimeout(1)
        try:
            probe.connect(str(profile.socket))
        except ConnectionRefusedError:
            # macOS also refuses when a live server's queue is full.
            _check_stopped(profile, "refuses connections")
            return None
        except OSError as error:
            raise ProfileError(f"{profile.socket} is not accepting connections: {error}") from None
    result = _run_rex(command, environ, ["-S", profile.endpoint, "server", "status", "--json"])
    if result.returncode != 0:
        raise ProfileError(f"{profile.endpoint} is listening but not answering as Rex: {result.stderr.strip()}")
    return ServerStatus.from_json(result.stdout, profile)


def setup_profile(profile: Profile, command: Sequence[str], environ: Mapping[str, str], config: Path) -> ServerStatus:
    """Create the profile's directory if missing and start its server unless one already answers."""
    with _profiles_lock(profile.root):
        if not profile.has_dir():
            profile.dir.mkdir()
        return probe_server(profile, command, environ) or _start_server(profile, command, environ, config)


def open_profile(
    profile: Profile, command: Sequence[str], environ: Mapping[str, str], config: Path, opener: Sequence[str], app: Path
) -> None:
    """Set up the profile, then start a new instance of the app on its server with `<opener> -n -a <app>`.

    A missing app is refused before the server starts. Each call starts another instance, even when one is already
    on this server: the stock app offers no way to reach an existing instance other than the first, the main app.
    """
    if not app.is_dir():
        raise ProfileError(f"{app} is not installed")
    setup_profile(profile, command, environ, config)
    subprocess.run([*opener, "-n", "-a", str(app), "--env", f"REX_SERVER={profile.endpoint}"], check=True)


def stop_profile(profile: Profile, command: Sequence[str], environ: Mapping[str, str]) -> bool:
    """Return whether a running server was stopped. A missing profile counts as stopped."""
    with _profiles_lock(profile.root):
        if not profile.has_dir() or probe_server(profile, command, environ) is None:
            return False
        _stop_server(profile, command, environ)
        return True


def restart_profile(profile: Profile, command: Sequence[str], environ: Mapping[str, str], config: Path) -> ServerStatus:
    """Start an existing profile's server, stopping it first if it is running."""
    with _profiles_lock(profile.root):
        if not profile.has_dir():
            raise ProfileError(f"profile {profile.name} does not exist; run rex-profile setup {profile.name}")
        if probe_server(profile, command, environ) is not None:
            _stop_server(profile, command, environ)
        return _start_server(profile, command, environ, config)


def remove_profile(profile: Profile, command: Sequence[str], environ: Mapping[str, str]) -> None:
    """Delete the profile's directory and saved sessions; refuse while anything listens on its socket."""
    with _profiles_lock(profile.root):
        if not profile.has_dir():
            return
        if probe_server(profile, command, environ) is not None:
            raise ProfileError(
                f"{profile.name}'s server is running; stopping it ends its programs. Stop it with\n"
                f"  rex-profile stop {profile.name}\n"
                "then remove the profile again."
            )
        shutil.rmtree(profile.dir)


def discover_profiles(root: Path) -> list[Profile]:
    """Find real directories with valid profile names, excluding the lock and symlinks."""
    profiles = []
    for path in sorted(root.glob("*")):
        if path.is_symlink() or not path.is_dir():
            continue
        try:
            profiles.append(Profile(name=path.name, root=root))
        except ProfileError:
            continue
    return profiles
