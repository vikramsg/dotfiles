import contextlib
import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import quote

import pytest

from rex_profile.profiles import (
    Profile,
    ProfileError,
    Rex,
    ServerStatus,
    discover_profiles,
    open_profile,
    remove_profile,
    restart_profile,
    setup_profile,
    stop_profile,
)

FAKE_REX = Path(__file__).with_name("fake_rex.py")
CONFIG = Path("/repo/rex/init.lua")
MAIN = "unix:///Users/someone/Library/Application%20Support/rex/server.sock"


@pytest.fixture
def base():
    # Under /tmp: pytest's tmp_path on macOS makes socket paths longer than the 103 bytes allowed.
    path = Path(tempfile.mkdtemp(prefix="rp-", dir="/tmp"))
    yield path
    pids = path / "pids"
    if pids.exists():
        for pid in pids.read_text().split():
            with contextlib.suppress(ProcessLookupError):
                os.kill(int(pid), signal.SIGKILL)
    shutil.rmtree(path)


@pytest.fixture
def root(base):
    # "Application Support" puts a space in every endpoint, as in the main server's.
    return base / "Application Support/rex-profile"


def make_rex(base: Path, **env: str) -> Rex:
    environ = {
        "PATH": os.environ["PATH"],
        "FAKE_REX_LOG": str(base / "log"),
        "FAKE_REX_PIDS": str(base / "pids"),
        "REX_SERVER": MAIN,
        "REX_HOME": MAIN,
        **env,
    }
    return Rex([sys.executable, str(FAKE_REX)], environ)


@pytest.fixture
def rex(base):
    return make_rex(base)


def calls(base: Path) -> list[dict]:
    log = base / "log"
    return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []


def starts(base: Path) -> list[dict]:
    return [call for call in calls(base) if "start" in call["args"]]


def recorder(base: Path) -> list[str]:
    """Stand in for `/usr/bin/open`: append its arguments to `<base>/launches`."""
    record = "import sys; open(sys.argv[1], 'a').write(' '.join(sys.argv[2:]) + '\\n')"
    return [sys.executable, "-c", record, str(base / "launches")]


def dead_pid() -> int:
    child = subprocess.Popen([sys.executable, "-c", ""])
    child.wait()
    return child.pid


def listen(path: Path) -> socket.socket:
    server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    server.bind(str(path))
    server.listen()
    return server


def test_setup_starts_the_profile_server_on_its_own_socket_and_never_the_callers(base, root, rex):
    work = Profile("work", root)

    status = setup_profile(work, rex, CONFIG)

    assert status.endpoint == work.endpoint
    (start,) = starts(base)
    assert start["env"]["REX_RUNTIME_DIR"] == str(work.dir)
    assert start["args"] == [
        "--autostart=false",
        *["server", "start", "--state-dir", str(work.dir / "state"), "--config", str(CONFIG), "--json"],
    ]
    for call in calls(base):
        assert call["args"][0] == "--autostart=false"
        assert "REX_SERVER" not in call["env"] and "REX_HOME" not in call["env"]
        if "status" in call["args"]:
            assert call["args"][call["args"].index("-S") + 1] == work.endpoint


def test_setup_again_or_at_once_starts_one_server(base, root, rex):
    work = Profile("work", root)

    with ThreadPoolExecutor(4) as pool:
        statuses = list(pool.map(lambda _: setup_profile(work, rex, CONFIG), range(4)))
    setup_profile(work, rex, CONFIG)

    assert len(starts(base)) == 1
    assert len({status.pid for status in statuses}) == 1


def test_a_start_whose_pid_is_not_the_server_on_the_socket_fails(base, root):
    with pytest.raises(ProfileError, match="PID 1"):
        setup_profile(Profile("work", root), make_rex(base, FAKE_REX_START_PID="1"), CONFIG)


@pytest.mark.parametrize("socket_state", ["refusing", "missing"])
def test_a_runtime_record_naming_a_running_server_blocks_remove_behind_a_refusing_or_missing_socket(
    base, root, rex, socket_state
):
    # macOS refuses connections to a live server whose queue is full, and an unlinked socket path doesn't stop one.
    work = Profile("work", root)
    record = work.dir / "servers/fake/runtime.json"
    record.parent.mkdir(parents=True)
    if socket_state == "refusing":
        listen(work.socket).close()
    record.write_text(json.dumps({"endpoint": work.endpoint, "pid": os.getpid()}))

    with pytest.raises(ProfileError, match="its server is running"):
        remove_profile(work, rex)
    with pytest.raises(ProfileError, match="its server is running"):
        setup_profile(work, rex, CONFIG)
    assert work.dir.is_dir()
    assert starts(base) == []

    record.write_text(json.dumps({"endpoint": work.endpoint, "pid": dead_pid()}))
    remove_profile(work, rex)
    assert not work.dir.exists()


def test_a_dead_socket_is_started_again_and_can_be_removed(base, root, rex):
    work = Profile("work", root)
    work.dir.mkdir(parents=True)
    listen(work.socket).close()

    setup_profile(work, rex, CONFIG)
    assert len(starts(base)) == 1

    stop_profile(work, rex)
    remove_profile(work, rex)
    assert not work.dir.exists()


@pytest.mark.parametrize("state", ["regular file", "symlink", "not answering", "malformed status", "another endpoint"])
def test_a_socket_that_is_not_the_profiles_server_blocks_setup_and_remove(base, root, rex, state):
    work = Profile("work", root)
    work.dir.mkdir(parents=True)
    status = work.socket.with_name("server.sock.status")
    if state == "regular file":
        work.socket.write_text("")
    elif state == "symlink":
        server = listen(base / "elsewhere.sock")
        work.socket.symlink_to(base / "elsewhere.sock")
    else:
        server = listen(work.socket)
    if state == "malformed status":
        status.write_text("Error: no JSON here")
    if state == "another endpoint":
        status.write_text(json.dumps({"endpoint": MAIN, "pid": 1}))

    with pytest.raises(ProfileError):
        setup_profile(work, rex, CONFIG)
    with pytest.raises(ProfileError):
        remove_profile(work, rex)

    assert os.path.lexists(work.socket)
    assert starts(base) == []
    if state != "regular file":
        server.close()


def test_endpoint_spellings_of_the_same_socket_match(base):
    real = base / "Application Support"
    real.mkdir()
    (base / "link").symlink_to(real)
    work = Profile("work", base / "link/rex-profile")
    resolved = Path(os.path.realpath(real)) / "rex-profile/work/server.sock"

    for endpoint in (
        work.endpoint,
        f"unix://{quote(str(resolved))}",
        f"unix://{base}/Application Support/rex-profile/work/server.sock",
        f"unix://{quote(str(work.dir))}/../work/server.sock",
    ):
        assert ServerStatus.from_json(json.dumps({"endpoint": endpoint, "pid": 7}), work).pid == 7

    for endpoint in (Profile("other", work.root).endpoint, MAIN, "tcp://127.0.0.1:7777"):
        with pytest.raises(ProfileError, match="another server"):
            ServerStatus.from_json(json.dumps({"endpoint": endpoint, "pid": 7}), work)


def test_stop_ends_only_the_named_server_and_keeps_its_state(root, rex):
    work = Profile("work", root)
    other = Profile("other", root)
    setup_profile(work, rex, CONFIG)
    other_status = setup_profile(other, rex, CONFIG)
    saved_sessions = work.dir / "state/sessions"
    saved_sessions.parent.mkdir()
    saved_sessions.write_text("saved")

    assert stop_profile(work, rex)

    assert rex.probe(work) is None
    assert not work.socket.exists()
    assert not (work.dir / "servers/fake/runtime.json").exists()
    assert saved_sessions.read_text() == "saved"
    assert rex.probe(other) == other_status


def test_stop_is_a_no_op_for_a_stopped_profile(base, root, rex):
    work = Profile("work", root)
    work.dir.mkdir(parents=True)

    assert not stop_profile(work, rex)

    assert work.dir.is_dir()
    assert calls(base) == []


def test_stop_is_a_no_op_for_a_missing_profile(base, root, rex):
    work = Profile("work", root)

    assert not stop_profile(work, rex)

    assert not work.dir.exists()
    assert calls(base) == []


def test_restart_replaces_a_running_server(root, rex):
    work = Profile("work", root)
    original = setup_profile(work, rex, CONFIG)

    restarted = restart_profile(work, rex, CONFIG)

    assert restarted.pid != original.pid
    assert restarted.endpoint == original.endpoint
    assert rex.probe(work) == restarted


def test_restart_starts_a_stopped_profile(root, rex):
    work = Profile("work", root)
    work.dir.mkdir(parents=True)

    started = restart_profile(work, rex, CONFIG)

    assert started.endpoint == work.endpoint
    assert rex.probe(work) == started


def test_restart_refuses_a_missing_profile(base, root, rex):
    work = Profile("work", root)

    with pytest.raises(ProfileError):
        restart_profile(work, rex, CONFIG)

    assert not work.dir.exists()
    assert calls(base) == []


def test_remove_refuses_a_running_server(root, rex):
    work = Profile("work", root)
    running = setup_profile(work, rex, CONFIG)

    with pytest.raises(ProfileError):
        remove_profile(work, rex)

    assert work.dir.is_dir()
    assert rex.probe(work) == running

    stop_profile(work, rex)
    remove_profile(work, rex)

    assert not work.dir.exists()


def test_setup_and_remove_leave_a_file_or_symlink_at_the_profile_path(base, root, rex):
    root.mkdir(parents=True)
    (root / "notes").write_text("mine")
    elsewhere = base / "elsewhere"
    elsewhere.mkdir()
    (root / "linked").symlink_to(elsewhere)

    for name in ("notes", "linked"):
        with pytest.raises(ProfileError, match="not a directory"):
            setup_profile(Profile(name, root), rex, CONFIG)
        with pytest.raises(ProfileError, match="not a directory"):
            remove_profile(Profile(name, root), rex)

    assert (root / "notes").read_text() == "mine"
    assert elsewhere.is_dir()
    assert starts(base) == []


def test_open_sets_up_a_missing_profile_and_starts_a_new_app_instance_each_time(base, root, rex):
    work = Profile("work", root)
    app = base / "Rex.app"
    app.mkdir()

    open_profile(work, rex, CONFIG, recorder(base), app)
    open_profile(work, rex, CONFIG, recorder(base), app)

    launch = f"-n -a {app} --env REX_SERVER={work.endpoint}"
    assert (base / "launches").read_text().splitlines() == [launch] * 2
    assert len(starts(base)) == 1


def test_open_without_the_app_starts_nothing(base, root, rex):
    with pytest.raises(ProfileError, match="not installed"):
        open_profile(Profile("work", root), rex, CONFIG, recorder(base), base / "Rex.app")

    assert calls(base) == []
    assert not (base / "launches").exists()


def test_names_outside_lower_case_letters_digits_dash_and_underscore_or_too_long_are_refused(root):
    for name in ("Work", "../work", "a b", "a/b", "", "w" * 60):
        with pytest.raises(ProfileError):
            Profile(name, root)

    assert not root.exists()


def test_discover_lists_only_profile_directories(base, root, rex):
    setup_profile(Profile("work", root), rex, CONFIG)
    (root / "agent_test").mkdir()
    (root / "Old").mkdir()
    (root / "notes").write_text("")
    (root / "linked").symlink_to(base)

    assert [profile.name for profile in discover_profiles(root)] == ["agent_test", "work"]
