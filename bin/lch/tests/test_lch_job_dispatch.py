import json
import os
import plistlib
import selectors
import shutil
import signal
import subprocess
import sys
import time
from contextlib import suppress
from typing import TYPE_CHECKING

import pytest
from click.testing import CliRunner

from lch.cli import lch_app
from lch.config import LchConfig
from lch.jobs import get_job_identity
from lch.launchd import run_macos_application, stop_application

if TYPE_CHECKING:
    from pathlib import Path

    from .fakes import NativeCommands


@pytest.mark.parametrize(
    ("location", "override"),
    [
        (".local/bin", None),
        ("custom", "~/custom/capture-event"),
        ("fallback", "~/missing/capture-event"),
    ],
)
def test_run_replaces_lch_with_the_configured_command(tmp_path: Path, location: str, override: str | None) -> None:
    # GIVEN
    executable = tmp_path / location / "capture-event"
    executable.parent.mkdir(parents=True)
    executable.write_text(
        f"#!{sys.executable}\n"
        "import json, os, sys\n"
        "print(json.dumps([os.getpid(), *sys.argv[1:]]))\n"
        "raise SystemExit(23)\n",
        encoding="utf-8",
    )
    executable.chmod(0o755)
    config = tmp_path / "config.toml"
    config.write_text(
        '[services.lch-screenshot-clipboard]\ncommand = ["capture-event", "clipboard event"]\n',
        encoding="utf-8",
    )
    env = {"HOME": str(tmp_path), "LCH_CONFIG_FILE": str(config), "PATH": str(tmp_path / "fallback")}
    if override is not None:
        env["CAPTURE_EVENT_BIN_PATH"] = override
    expected_status = 23

    # WHEN
    with subprocess.Popen(
        [sys.executable, "-m", "lch.cli", "run", "lch-screenshot-clipboard"],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    ) as process:
        stdout, stderr = process.communicate(timeout=5)

    # THEN
    assert process.returncode == expected_status, stderr
    assert json.loads(stdout) == [process.pid, "clipboard event"]


def test_run_tries_later_path_entries_when_exec_fails(tmp_path: Path) -> None:
    # GIVEN
    for name, content, mode in (
        ("broken", "not an executable format\n", 0o755),
        ("denied", "#!/bin/sh\nexit 55\n", 0o644),
        ("working", "#!/bin/sh\nprintf '%s\\n' \"$1\"\n", 0o755),
    ):
        directory = tmp_path / name
        directory.mkdir()
        executable = directory / "capture-event"
        executable.write_text(content, encoding="utf-8")
        executable.chmod(mode)
    config = tmp_path / "config.toml"
    config.write_text('[services.capture]\ncommand = ["capture-event", "clipboard event"]\n', encoding="utf-8")
    env = {"HOME": str(tmp_path), "LCH_CONFIG_FILE": str(config), "PATH": "broken:denied:working"}

    # WHEN
    result = subprocess.run(
        [sys.executable, "-m", "lch.cli", "run", "capture"],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=5,
    )

    # THEN
    assert result.returncode == 0, result.stderr
    assert result.stdout == "clipboard event\n"


def test_macos_application_launches_with_lch_logs(native_commands: NativeCommands) -> None:
    # GIVEN
    settings = native_commands.settings("darwin")
    app = settings.home / "Example.app"
    executable = app / "Contents/MacOS/Example"
    executable.parent.mkdir(parents=True)
    executable.touch()
    (app / "Contents/Info.plist").write_bytes(plistlib.dumps({"CFBundleExecutable": "Example"}))
    job = get_job_identity("example", LchConfig(namespace="com.example"))
    logs = settings.home / "Library/Logs"

    # WHEN
    run_macos_application(app, job, settings, open_executable=native_commands.directory / "open")

    # THEN
    stdout_log = logs / "com.example.example.out.log"
    stderr_log = logs / "com.example.example.err.log"
    assert native_commands.calls("open") == [
        ["-W", "-g", "--stdout", str(stdout_log), "--stderr", str(stderr_log), str(app)]
    ]
    assert stdout_log.is_file()
    assert stderr_log.is_file()


@pytest.mark.parametrize("stop_signal", [signal.SIGTERM, signal.SIGINT])
def test_macos_application_shuts_down_when_lch_receives_a_signal(tmp_path: Path, stop_signal: signal.Signals) -> None:
    # GIVEN
    app = tmp_path / "Example.app"
    executable = app / "Contents/MacOS/Example"
    executable.parent.mkdir(parents=True)
    executable.touch()
    (app / "Contents/Info.plist").write_bytes(plistlib.dumps({"CFBundleExecutable": "Example"}))
    open_executable = tmp_path / "open"
    open_executable.write_text(
        f"#!{sys.executable}\n"
        "import signal\n"
        "def stop(_signum, _frame):\n"
        "    print('open stopped', flush=True)\n"
        "    raise SystemExit(0)\n"
        "signal.signal(signal.SIGTERM, stop)\n"
        "print('open ready', flush=True)\n"
        "signal.pause()\n",
        encoding="utf-8",
    )
    open_executable.chmod(0o755)
    dispatch = """
from pathlib import Path
import sys

from lch.config import LchConfig, LchSettings
from lch.jobs import get_job_identity
from lch.launchd import run_macos_application

app, open_executable = map(Path, sys.argv[1:])
settings = LchSettings(home=app.parent, platform="darwin", environ={})
run_macos_application(app, get_job_identity("example", LchConfig()), settings, open_executable=open_executable)
"""

    # WHEN
    with subprocess.Popen(
        [sys.executable, "-c", dispatch, str(app), str(open_executable)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    ) as process:
        try:
            stream = process.stdout
            assert stream is not None
            with selectors.DefaultSelector() as selector:
                selector.register(stream, selectors.EVENT_READ)
                assert selector.select(timeout=5), "Timed out waiting for the LaunchServices stand-in"
                assert stream.readline() == "open ready\n"
            process.send_signal(stop_signal)
            stdout, stderr = process.communicate(timeout=5)
        finally:
            if process.returncode is None:
                with suppress(ProcessLookupError):
                    os.killpg(process.pid, signal.SIGKILL)

    # THEN
    assert process.returncode == 0, stderr
    assert stdout == "open stopped\n"


@pytest.mark.skipif(sys.platform != "darwin", reason="requires macOS process tools")
def test_application_termination_stops_exact_native_executable(tmp_path: Path) -> None:
    # GIVEN
    executable = tmp_path / "Example Script"
    shutil.copyfile("/bin/sleep", executable)
    executable.chmod(0o755)
    subprocess.run(["/usr/bin/codesign", "--force", "--sign", "-", executable], check=True)

    # WHEN
    with subprocess.Popen([executable, "10"]) as process:
        try:
            time.sleep(0.1)
            assert process.poll() is None
            stop_application(executable, timeout=2)
            status = process.wait(timeout=1)
        finally:
            if process.poll() is None:
                process.kill()

    # THEN
    assert status < 0


@pytest.mark.skipif(sys.platform != "darwin", reason="requires macOS process tools")
def test_application_termination_ignores_path_split_across_arguments(tmp_path: Path) -> None:
    # GIVEN
    executable = tmp_path / "Example App"

    # WHEN
    with subprocess.Popen([sys.executable, "-c", "import time; time.sleep(10)", str(executable)]) as process:
        try:
            time.sleep(0.1)
            stop_application(executable, timeout=0.2)
            status = process.poll()
        finally:
            process.terminate()

    # THEN
    assert status is None


def test_linux_application_dispatch_reports_not_implemented(native_commands: NativeCommands) -> None:
    # GIVEN
    settings = native_commands.settings("linux")
    settings.config_file.parent.mkdir(parents=True)
    settings.config_file.write_text(
        """
namespace = "com.example"

[services.example.application]
type = "linux"
path = "/example.desktop"
""",
        encoding="utf-8",
    )

    # WHEN
    result = CliRunner().invoke(lch_app(), ["run", "example"], obj=settings)

    # THEN
    assert result.exit_code == 1
    assert str(result.exception) == "Linux application services are not implemented"
