"""Rex profiles: Rex servers of their own, each opened in its own Rex app instance.

A profile <name> is the directory <root>/<name> and the Rex server that runs from it: its socket is
<root>/<name>/server.sock and its saved sessions are in <root>/<name>/state. Every server reads the same
config file, so keys and actions are shared. Server operations are scoped to the named profile.
"""

import fcntl
import json
import os
import re
import shutil
import socket
import stat
import subprocess
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote, unquote


class ProfileError(Exception):
    pass


@dataclass(frozen=True)
class Profile:
    name: str
    root: Path

    def __post_init__(self) -> None:
        # Lower case only: APFS ignores case, so `Work` and `work` would be one directory and one server.
        if not re.fullmatch(r"[a-z0-9_-]+", self.name):
            raise ProfileError(f"{self.name!r}: use lower-case letters, digits, - and _")
        # macOS refuses a Unix socket path over 103 bytes. Rex checks this too, but only after setup made the directory.
        if len(os.fsencode(self.socket)) > 103:
            raise ProfileError(f"{self.name!r}: the socket path {self.socket} is over 103 bytes; use a shorter name")

    @property
    def dir(self) -> Path:
        return self.root / self.name

    @property
    def socket(self) -> Path:
        """The server's socket; Rex puts it here because setup starts it with REX_RUNTIME_DIR=<dir>."""
        return self.dir / "server.sock"

    @property
    def endpoint(self) -> str:
        return f"unix://{quote(str(self.socket))}"

    def recorded_server_alive(self) -> bool:
        """Whether a Rex runtime record in the profile's directory names a process that is still running.

        `server start` with REX_RUNTIME_DIR=<dir> writes `<dir>/servers/<id>/runtime.json` with the server's PID and
        removes it on a clean stop. A record left by a crash names a dead PID, or a reused one, which reads as alive.
        """
        for record in self.dir.glob("servers/*/runtime.json"):
            try:
                os.kill(json.loads(record.read_text())["pid"], 0)
            except ProcessLookupError:
                continue
            except PermissionError:
                pass  # Another user's process holds that PID: treated as running.
            except json.JSONDecodeError, TypeError, KeyError:
                pass  # A record that can't be read can't show the server stopped.
            return True
        return False

    def has_dir(self) -> bool:
        """Whether the profile's directory exists; anything else at its path (a file, a symlink) is refused."""
        if not os.path.lexists(self.dir):
            return False
        if self.dir.is_symlink() or not self.dir.is_dir():
            raise ProfileError(f"{self.dir} is not a directory; leaving it")
        return True


@dataclass(frozen=True)
class ServerStatus:
    """A Rex server that answered `server status --json` on a profile's socket."""

    endpoint: str
    pid: int

    @classmethod
    def from_json(cls, text: str, profile: Profile) -> ServerStatus:
        """Parse a status reply, refusing one that is malformed or names another socket.

        Rex writes the endpoint the client dialed, percent-encoded and cleaned (`..` resolved, `/tmp` kept as
        dialed), so both sides are decoded and resolved before they are compared.
        """
        try:
            reply = json.loads(text)
            endpoint, pid = reply["endpoint"], reply["pid"]
        except (json.JSONDecodeError, TypeError, KeyError) as error:
            raise ProfileError(f"{profile.endpoint} answered with a status Rex doesn't write: {error}") from None
        if not isinstance(endpoint, str) or not isinstance(pid, int):
            raise ProfileError(f"{profile.endpoint} answered with a status Rex doesn't write: {text.strip()}")
        path = unquote(endpoint.removeprefix("unix://"))
        if not endpoint.startswith("unix://") or os.path.realpath(path) != os.path.realpath(profile.socket):
            raise ProfileError(f"{profile.endpoint} answered as {endpoint}, another server; leaving it")
        return cls(endpoint, pid)


@dataclass(frozen=True)
class Rex:
    """The `rex` command, run only against a profile's socket.

    Every call passes --autostart=false, so a missing server is never started with default state, and runs without
    REX_SERVER and REX_HOME, which a Rex terminal sets to the main server.
    """

    command: list[str]
    environ: Mapping[str, str]

    def probe(self, profile: Profile) -> ServerStatus | None:
        """The server on the profile's socket, or None when it has stopped: no socket or a refusing one, and no runtime
        record naming a running server.

        Raises ProfileError, before any change, when the path is not a socket, a runtime record names a running
        server behind a missing or refusing socket, or a listener doesn't answer as the profile's Rex server.
        """
        try:
            mode = os.lstat(profile.socket).st_mode
        except FileNotFoundError:
            # A server keeps running after its socket path is unlinked, so a missing socket doesn't show it stopped.
            return self._stopped(profile, "is missing")
        if not stat.S_ISSOCK(mode):
            raise ProfileError(f"{profile.socket} is not a socket; leaving it")
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as probe:
            # A listener whose queue is full can hold connect() open; give up after a second instead.
            probe.settimeout(1)
            try:
                probe.connect(str(profile.socket))
            except ConnectionRefusedError:
                # macOS also refuses when a live server's queue is full, so a refusal alone doesn't mean it stopped.
                return self._stopped(profile, "refuses connections")
            except OSError as error:
                raise ProfileError(f"{profile.socket} is not accepting connections: {error}") from None
        result = self._run(["-S", profile.endpoint, "server", "status", "--json"])
        if result.returncode != 0:
            raise ProfileError(f"{profile.endpoint} is listening but not answering as Rex: {result.stderr.strip()}")
        return ServerStatus.from_json(result.stdout, profile)

    @staticmethod
    def _stopped(profile: Profile, socket_state: str) -> None:
        if profile.recorded_server_alive():
            raise ProfileError(f"{profile.socket} {socket_state} but its server is running; leaving it")

    def start(self, profile: Profile, config: Path) -> ServerStatus:
        """Start the profile's server with Rex's own detached `server start`, and check it is the one on the socket.

        `server start` is idempotent and waits until the server is ready. Its PID must match the status on the
        profile's socket afterwards.
        """
        result = self._run(
            ["server", "start", "--state-dir", str(profile.dir / "state"), "--config", str(config), "--json"],
            REX_RUNTIME_DIR=str(profile.dir),
        )
        if result.returncode != 0:
            raise ProfileError(f"rex server start failed for {profile.name}: {result.stderr.strip()}")
        try:
            pid = json.loads(result.stdout)["pid"]
        except json.JSONDecodeError, TypeError, KeyError:
            raise ProfileError(f"rex server start printed no PID: {result.stdout.strip()}") from None
        status = self.probe(profile)
        if status is None or status.pid != pid:
            raise ProfileError(f"rex server start reported PID {pid}, but {profile.endpoint} answers with {status}")
        return status

    def stop(self, profile: Profile) -> None:
        result = self._run(["-S", profile.endpoint, "server", "stop"], REX_RUNTIME_DIR=str(profile.dir))
        if result.returncode != 0:
            raise ProfileError(f"rex server stop failed for {profile.name}: {result.stderr.strip()}")
        if self.probe(profile) is not None:
            raise ProfileError(f"rex server stop succeeded, but {profile.endpoint} still answers")

    def _run(self, args: list[str], **extra_env: str) -> subprocess.CompletedProcess[str]:
        env = {key: value for key, value in self.environ.items() if key not in ("REX_SERVER", "REX_HOME")}
        return subprocess.run(
            [*self.command, "--autostart=false", *args], env=env | extra_env, capture_output=True, text=True
        )


@contextmanager
def profiles_lock(root: Path) -> Iterator[None]:
    """Serialize changes so checking a socket and acting on it happen together.

    It is one file for every profile, outside their directories, so removing a profile never deletes a held lock.
    """
    root.mkdir(parents=True, exist_ok=True)
    with (root / ".lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def setup_profile(profile: Profile, rex: Rex, config: Path) -> ServerStatus:
    """Create the profile's directory if missing and start its server unless one already answers."""
    with profiles_lock(profile.root):
        if not profile.has_dir():
            profile.dir.mkdir()
        return rex.probe(profile) or rex.start(profile, config)


def open_profile(profile: Profile, rex: Rex, config: Path, opener: list[str], app: Path) -> None:
    """Set up the profile, then start a new instance of the app on its server with `<opener> -n -a <app>`.

    A missing app is refused before the server starts. Each call starts another instance, even when one is already
    on this server: the stock app offers no way to reach an existing instance other than the first, the main app.
    """
    if not app.is_dir():
        raise ProfileError(f"{app} is not installed")
    setup_profile(profile, rex, config)
    subprocess.run([*opener, "-n", "-a", str(app), "--env", f"REX_SERVER={profile.endpoint}"], check=True)


def stop_profile(profile: Profile, rex: Rex) -> bool:
    """Return whether a running server was stopped. A missing profile counts as stopped."""
    with profiles_lock(profile.root):
        if not profile.has_dir() or rex.probe(profile) is None:
            return False
        rex.stop(profile)
        return True


def restart_profile(profile: Profile, rex: Rex, config: Path) -> ServerStatus:
    """Start an existing profile's server, stopping it first if it is running."""
    with profiles_lock(profile.root):
        if not profile.has_dir():
            raise ProfileError(f"profile {profile.name} does not exist; run rex-profile setup {profile.name}")
        if rex.probe(profile) is not None:
            rex.stop(profile)
        return rex.start(profile, config)


def remove_profile(profile: Profile, rex: Rex) -> None:
    """Delete the profile's directory and saved sessions; refuse while anything listens on its socket."""
    with profiles_lock(profile.root):
        if not profile.has_dir():
            return
        if rex.probe(profile) is not None:
            raise ProfileError(
                f"{profile.name}'s server is running; stopping it ends its programs. Stop it with\n"
                f"  rex-profile stop {profile.name}\n"
                "then remove the profile again."
            )
        shutil.rmtree(profile.dir)


def discover_profiles(root: Path) -> list[Profile]:
    """The profiles under root: real directories with a profile's name. Other entries, such as the lock, are skipped."""
    profiles = []
    for path in sorted(root.glob("*")):
        if path.is_symlink() or not path.is_dir():
            continue
        try:
            profiles.append(Profile(path.name, root))
        except ProfileError:
            continue
    return profiles
