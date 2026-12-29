import json
import os
import signal
import socket
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TYPE_CHECKING
from urllib.parse import quote

import pytest
from pydantic import BaseModel

from rex_profile.profiles import (
    Profile,
    ProfileError,
    ServerStatus,
    discover_profiles,
    open_profile,
    probe_server,
    remove_profile,
    restart_profile,
    setup_profile,
    stop_profile,
)

if TYPE_CHECKING:
    from collections.abc import Iterator

CONFIG = Path("/repo/rex/init.lua")
MAIN = "unix:///Users/someone/Library/Application%20Support/rex/server.sock"


def test_setup_starts_the_profile_server_on_its_own_socket_and_never_the_callers(
    root: Path, command: list[str], environ: dict[str, str], log: _RexLog
) -> None:
    # GIVEN
    work = Profile(name="work", root=root)

    # WHEN
    status = setup_profile(work, command, environ, CONFIG)

    # THEN
    assert status.endpoint == work.endpoint
    calls = log.calls()
    (start,) = [call for call in calls if "start" in call.args]
    assert start.env["REX_RUNTIME_DIR"] == str(work.dir)
    assert start.args == [
        "--autostart=false",
        "server",
        "start",
        "--state-dir",
        str(work.dir / "state"),
        "--config",
        str(CONFIG),
        "--json",
    ]
    for call in calls:
        assert call.args[0] == "--autostart=false"
        assert "REX_SERVER" not in call.env
        assert "REX_HOME" not in call.env
    (probe,) = [call for call in calls if "status" in call.args]
    assert probe.args[probe.args.index("-S") + 1] == work.endpoint


def test_setup_again_or_at_once_starts_one_server(
    root: Path, command: list[str], environ: dict[str, str], log: _RexLog
) -> None:
    # GIVEN
    work = Profile(name="work", root=root)

    # WHEN
    with ThreadPoolExecutor(4) as pool:
        pending = [pool.submit(setup_profile, work, command, environ, CONFIG) for _ in range(4)]
        statuses = [future.result() for future in pending]
    setup_profile(work, command, environ, CONFIG)

    # THEN
    assert len(log.starts()) == 1
    assert len({status.pid for status in statuses}) == 1


def test_a_start_whose_pid_is_not_the_server_on_the_socket_fails(
    root: Path, command: list[str], environ: dict[str, str]
) -> None:
    # GIVEN
    work = Profile(name="work", root=root)
    environ["FAKE_REX_START_PID"] = "1"

    # WHEN
    with pytest.raises(ProfileError, match="PID 1"):
        setup_profile(work, command, environ, CONFIG)

    # THEN
    assert work.socket.is_socket()


@pytest.mark.parametrize("socket_state", ["refusing", "missing"])
def test_a_runtime_record_naming_a_running_server_blocks_remove_behind_a_refusing_or_missing_socket(
    root: Path, command: list[str], environ: dict[str, str], log: _RexLog, dead_pid: int, socket_state: str
) -> None:
    # GIVEN
    # macOS refuses connections to a live server whose queue is full; unlinking its socket also leaves it running.
    work = Profile(name="work", root=root)
    record = work.dir / "servers/fake/runtime.json"
    record.parent.mkdir(parents=True)
    if socket_state == "refusing":
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as server:
            server.bind(str(work.socket))
            server.listen()
    record.write_text(json.dumps({"endpoint": work.endpoint, "pid": os.getpid()}), encoding="utf-8")

    # WHEN
    with pytest.raises(ProfileError, match="its server is running"):
        remove_profile(work, command, environ)
    with pytest.raises(ProfileError, match="its server is running"):
        setup_profile(work, command, environ, CONFIG)

    # THEN
    assert work.dir.is_dir()
    assert log.starts() == []

    record.write_text(json.dumps({"endpoint": work.endpoint, "pid": dead_pid}), encoding="utf-8")
    remove_profile(work, command, environ)
    assert not work.dir.exists()


def test_a_dead_socket_is_started_again_and_can_be_removed(
    root: Path, command: list[str], environ: dict[str, str], log: _RexLog
) -> None:
    # GIVEN
    work = Profile(name="work", root=root)
    work.dir.mkdir(parents=True)
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as server:
        server.bind(str(work.socket))
        server.listen()

    # WHEN
    setup_profile(work, command, environ, CONFIG)

    # THEN
    assert len(log.starts()) == 1

    stop_profile(work, command, environ)
    remove_profile(work, command, environ)
    assert not work.dir.exists()


def test_a_file_at_the_socket_path_blocks_setup_and_remove(
    root: Path, command: list[str], environ: dict[str, str], log: _RexLog
) -> None:
    # GIVEN
    work = Profile(name="work", root=root)
    work.dir.mkdir(parents=True)
    work.socket.write_text("", encoding="utf-8")

    # WHEN
    with pytest.raises(ProfileError, match="not a socket"):
        setup_profile(work, command, environ, CONFIG)
    with pytest.raises(ProfileError, match="not a socket"):
        remove_profile(work, command, environ)

    # THEN
    assert work.socket.is_file()
    assert log.starts() == []


def test_a_symlink_to_a_socket_blocks_setup_and_remove(
    base: Path, root: Path, command: list[str], environ: dict[str, str], log: _RexLog, listener: socket.socket
) -> None:
    # GIVEN
    work = Profile(name="work", root=root)
    work.dir.mkdir(parents=True)
    elsewhere = base / "elsewhere.sock"
    listener.bind(str(elsewhere))
    listener.listen()
    work.socket.symlink_to(elsewhere)

    # WHEN
    with pytest.raises(ProfileError, match="not a socket"):
        setup_profile(work, command, environ, CONFIG)
    with pytest.raises(ProfileError, match="not a socket"):
        remove_profile(work, command, environ)

    # THEN
    assert work.socket.is_symlink()
    assert log.starts() == []


def test_a_listener_without_a_status_reply_blocks_setup_and_remove(
    root: Path, command: list[str], environ: dict[str, str], log: _RexLog, listener: socket.socket
) -> None:
    # GIVEN
    work = Profile(name="work", root=root)
    work.dir.mkdir(parents=True)
    listener.bind(str(work.socket))
    listener.listen()

    # WHEN
    with pytest.raises(ProfileError, match="not answering as Rex"):
        setup_profile(work, command, environ, CONFIG)
    with pytest.raises(ProfileError, match="not answering as Rex"):
        remove_profile(work, command, environ)

    # THEN
    assert work.socket.is_socket()
    assert log.starts() == []


@pytest.mark.parametrize(
    "status_reply",
    [
        ("Error: no JSON here", "status Rex doesn't write"),
        (json.dumps({"endpoint": MAIN, "pid": 1}), "another server"),
    ],
)
def test_an_invalid_status_reply_blocks_setup_and_remove(
    root: Path,
    command: list[str],
    environ: dict[str, str],
    log: _RexLog,
    listener: socket.socket,
    status_reply: tuple[str, str],
) -> None:
    # GIVEN
    work = Profile(name="work", root=root)
    work.dir.mkdir(parents=True)
    reply, message = status_reply
    work.socket.with_name("server.sock.status").write_text(reply, encoding="utf-8")
    listener.bind(str(work.socket))
    listener.listen()

    # WHEN
    with pytest.raises(ProfileError, match=message):
        setup_profile(work, command, environ, CONFIG)
    with pytest.raises(ProfileError, match=message):
        remove_profile(work, command, environ)

    # THEN
    assert work.socket.is_socket()
    assert log.starts() == []


def test_endpoint_spellings_of_the_same_socket_match(base: Path) -> None:
    # GIVEN
    real = base / "Application Support"
    real.mkdir()
    (base / "link").symlink_to(real)
    work = Profile(name="work", root=base / "link/rex-profile")
    resolved = real.resolve() / "rex-profile/work/server.sock"
    endpoints = (
        work.endpoint,
        f"unix://{quote(str(resolved))}",
        f"unix://{base}/Application Support/rex-profile/work/server.sock",
        f"unix://{quote(str(work.dir))}/../work/server.sock",
    )

    # WHEN
    statuses = [ServerStatus.from_json(json.dumps({"endpoint": endpoint, "pid": 7}), work) for endpoint in endpoints]

    # THEN
    assert [status.pid for status in statuses] == [7] * len(endpoints)


def test_status_replies_naming_a_different_socket_are_refused(root: Path) -> None:
    # GIVEN
    work = Profile(name="work", root=root)
    endpoints = (Profile(name="other", root=root).endpoint, MAIN, "tcp://127.0.0.1:7777")

    # WHEN
    refusals = []
    for endpoint in endpoints:
        with pytest.raises(ProfileError) as error:
            ServerStatus.from_json(json.dumps({"endpoint": endpoint, "pid": 7}), work)
        refusals.append(error.value)

    # THEN
    assert all("another server" in str(error) for error in refusals)


def test_stop_ends_only_the_named_server_and_keeps_its_state(
    root: Path, command: list[str], environ: dict[str, str]
) -> None:
    # GIVEN
    work = Profile(name="work", root=root)
    other = Profile(name="other", root=root)
    setup_profile(work, command, environ, CONFIG)
    other_status = setup_profile(other, command, environ, CONFIG)
    saved_sessions = work.dir / "state/sessions"
    saved_sessions.parent.mkdir()
    saved_sessions.write_text("saved", encoding="utf-8")

    # WHEN
    stopped = stop_profile(work, command, environ)

    # THEN
    assert stopped
    assert probe_server(work, command, environ) is None
    assert not work.socket.exists()
    assert not (work.dir / "servers/fake/runtime.json").exists()
    assert saved_sessions.read_text(encoding="utf-8") == "saved"
    assert probe_server(other, command, environ) == other_status


def test_stop_is_a_no_op_for_a_stopped_profile(
    root: Path, command: list[str], environ: dict[str, str], log: _RexLog
) -> None:
    # GIVEN
    work = Profile(name="work", root=root)
    work.dir.mkdir(parents=True)

    # WHEN
    stopped = stop_profile(work, command, environ)

    # THEN
    assert not stopped
    assert work.dir.is_dir()
    assert log.calls() == []


def test_stop_is_a_no_op_for_a_missing_profile(
    root: Path, command: list[str], environ: dict[str, str], log: _RexLog
) -> None:
    # GIVEN
    work = Profile(name="work", root=root)

    # WHEN
    stopped = stop_profile(work, command, environ)

    # THEN
    assert not stopped
    assert not work.dir.exists()
    assert log.calls() == []


def test_restart_replaces_a_running_server(root: Path, command: list[str], environ: dict[str, str]) -> None:
    # GIVEN
    work = Profile(name="work", root=root)
    original = setup_profile(work, command, environ, CONFIG)

    # WHEN
    restarted = restart_profile(work, command, environ, CONFIG)

    # THEN
    assert restarted.pid != original.pid
    assert restarted.endpoint == original.endpoint
    assert probe_server(work, command, environ) == restarted


def test_restart_starts_a_stopped_profile(root: Path, command: list[str], environ: dict[str, str]) -> None:
    # GIVEN
    work = Profile(name="work", root=root)
    work.dir.mkdir(parents=True)

    # WHEN
    started = restart_profile(work, command, environ, CONFIG)

    # THEN
    assert started.endpoint == work.endpoint
    assert probe_server(work, command, environ) == started


def test_restart_refuses_a_missing_profile(
    root: Path, command: list[str], environ: dict[str, str], log: _RexLog
) -> None:
    # GIVEN
    work = Profile(name="work", root=root)

    # WHEN
    with pytest.raises(ProfileError, match="does not exist"):
        restart_profile(work, command, environ, CONFIG)

    # THEN
    assert not work.dir.exists()
    assert log.calls() == []


def test_remove_refuses_a_running_server(root: Path, command: list[str], environ: dict[str, str]) -> None:
    # GIVEN
    work = Profile(name="work", root=root)
    running = setup_profile(work, command, environ, CONFIG)

    # WHEN
    with pytest.raises(ProfileError, match="server is running"):
        remove_profile(work, command, environ)

    # THEN
    assert work.dir.is_dir()
    assert probe_server(work, command, environ) == running

    stop_profile(work, command, environ)
    remove_profile(work, command, environ)
    assert not work.dir.exists()


def test_setup_and_remove_leave_a_file_or_symlink_at_the_profile_path(
    base: Path, root: Path, command: list[str], environ: dict[str, str], log: _RexLog
) -> None:
    # GIVEN
    root.mkdir(parents=True)
    (root / "notes").write_text("mine", encoding="utf-8")
    elsewhere = base / "elsewhere"
    elsewhere.mkdir()
    (root / "linked").symlink_to(elsewhere)

    # WHEN
    for name in ("notes", "linked"):
        profile = Profile(name=name, root=root)
        with pytest.raises(ProfileError, match="not a directory"):
            setup_profile(profile, command, environ, CONFIG)
        with pytest.raises(ProfileError, match="not a directory"):
            remove_profile(profile, command, environ)

    # THEN
    assert (root / "notes").read_text(encoding="utf-8") == "mine"
    assert elsewhere.is_dir()
    assert log.starts() == []


def test_open_sets_up_a_missing_profile_and_starts_a_new_app_instance_each_time(
    base: Path, root: Path, command: list[str], environ: dict[str, str], log: _RexLog, opener: list[str]
) -> None:
    # GIVEN
    work = Profile(name="work", root=root)
    app = base / "Rex.app"
    app.mkdir()

    # WHEN
    open_profile(work, command, environ, CONFIG, opener, app)
    open_profile(work, command, environ, CONFIG, opener, app)

    # THEN
    launch = f"-n -a {app} --env REX_SERVER={work.endpoint}"
    assert (base / "launches").read_text(encoding="utf-8").splitlines() == [launch] * 2
    assert len(log.starts()) == 1


def test_open_without_the_app_starts_nothing(
    base: Path, root: Path, command: list[str], environ: dict[str, str], log: _RexLog, opener: list[str]
) -> None:
    # GIVEN
    work = Profile(name="work", root=root)
    app = base / "Rex.app"

    # WHEN
    with pytest.raises(ProfileError, match="not installed"):
        open_profile(work, command, environ, CONFIG, opener, app)

    # THEN
    assert log.calls() == []
    assert not (base / "launches").exists()


def test_names_outside_lower_case_letters_digits_dash_and_underscore_or_too_long_are_refused(root: Path) -> None:
    # GIVEN
    names = ("Work", "../work", "a b", "a/b", "", "w" * 60)

    # WHEN
    for name in names:
        with pytest.raises(ProfileError, match=r"lower-case letters|over 103 bytes"):
            Profile(name=name, root=root)

    # THEN
    assert not root.exists()


def test_discover_lists_only_profile_directories(
    base: Path, root: Path, command: list[str], environ: dict[str, str]
) -> None:
    # GIVEN
    setup_profile(Profile(name="work", root=root), command, environ, CONFIG)
    (root / "agent_test").mkdir()
    (root / "Old").mkdir()
    (root / "notes").write_text("", encoding="utf-8")
    (root / "linked").symlink_to(base)

    # WHEN
    profiles = discover_profiles(root)

    # THEN
    assert [profile.name for profile in profiles] == ["agent_test", "work"]


class _RexCall(BaseModel):
    args: list[str]
    env: dict[str, str]


class _RexLog:
    def __init__(self, path: Path) -> None:
        self.path = path

    def calls(self) -> list[_RexCall]:
        if not self.path.exists():
            return []
        return [_RexCall.model_validate_json(line) for line in self.path.read_text(encoding="utf-8").splitlines()]

    def starts(self) -> list[_RexCall]:
        return [call for call in self.calls() if "start" in call.args]


@pytest.fixture
def base() -> Iterator[Path]:
    # Under /tmp: pytest's tmp_path on macOS can exceed the 103-byte socket path limit.
    with TemporaryDirectory(prefix="rp-", dir="/tmp") as directory:
        path = Path(directory)
        try:
            yield path
        finally:
            pids = path / "pids"
            if pids.exists():
                for pid in pids.read_text(encoding="utf-8").split():
                    with suppress(ProcessLookupError):
                        os.kill(int(pid), signal.SIGKILL)


@pytest.fixture
def root(base: Path) -> Path:
    # A space exercises the percent-encoding required for Rex's default path on macOS.
    return base / "Application Support/rex-profile"


@pytest.fixture
def command() -> list[str]:
    return [sys.executable, str(Path(__file__).with_name("fake_rex") / "cli.py")]


@pytest.fixture
def environ(base: Path) -> dict[str, str]:
    return {
        "FAKE_REX_LOG": str(base / "log"),
        "FAKE_REX_PIDS": str(base / "pids"),
        "REX_SERVER": MAIN,
        "REX_HOME": MAIN,
    }


@pytest.fixture
def log(base: Path) -> _RexLog:
    return _RexLog(base / "log")


@pytest.fixture
def opener(base: Path) -> list[str]:
    # Record arguments in place of launching the macOS app.
    record = "import sys; open(sys.argv[1], 'a').write(' '.join(sys.argv[2:]) + '\\n')"
    return [sys.executable, "-c", record, str(base / "launches")]


@pytest.fixture
def dead_pid() -> int:
    with subprocess.Popen([sys.executable, "-c", ""]) as child:
        child.wait()
        return child.pid


@pytest.fixture
def listener() -> Iterator[socket.socket]:
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as server:
        yield server
