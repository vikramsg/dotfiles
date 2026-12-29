import plistlib
from pathlib import Path
from typing import TYPE_CHECKING

from click.testing import CliRunner

from lch.cli import lch_app
from lch.config import CommandService, LchConfig
from lch.launchd import install_job, install_watcher, list_known_jobs, logs_job

if TYPE_CHECKING:
    from .fakes import NativeCommands


def test_launch_agent_paths_follow_label_conventions(native_commands: NativeCommands) -> None:
    # GIVEN
    settings = native_commands.settings("darwin")
    config = LchConfig(namespace="com.example")

    # WHEN
    paths = logs_job("lch-example", config, settings)

    # THEN
    assert paths.plist_path == settings.home / "Library/LaunchAgents/com.example.lch-example.plist"
    assert paths.stdout_log_path == settings.home / "Library/Logs/com.example.lch-example.out.log"
    assert paths.stderr_log_path == settings.home / "Library/Logs/com.example.lch-example.err.log"


def test_install_service_plist_has_persistent_policy_without_watch_paths(native_commands: NativeCommands) -> None:
    # GIVEN
    settings = native_commands.settings("darwin")
    config = LchConfig(services={"lch-opener-tunnel": CommandService(command=("opener-tunnel", "run"))})
    restart_seconds = 10

    # WHEN
    path = install_job("lch-opener-tunnel", config, settings)

    # THEN
    plist = plistlib.loads(path.read_bytes())
    assert plist["ProgramArguments"] == [str(settings.home / ".local/bin/lch"), "run", "lch-opener-tunnel"]
    assert plist["RunAtLoad"] is True
    assert plist["KeepAlive"] is True
    assert plist["ThrottleInterval"] == restart_seconds
    assert plist["EnvironmentVariables"] == {
        "PATH": f"{settings.home / '.local/bin'}:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin",
    }
    assert "WatchPaths" not in plist


def test_install_watcher_plist_stores_explicit_path_and_dispatch_command(native_commands: NativeCommands) -> None:
    # GIVEN
    settings = native_commands.settings("darwin")
    config = LchConfig()
    watch_path = settings.home / "watched"
    command = ("/usr/local/bin/example", "run", "source")

    # WHEN
    path = install_watcher("lch-example-watcher", config, settings, watch_path=watch_path, dispatch_command=command)

    # THEN
    plist = plistlib.loads(path.read_bytes())
    assert plist["Label"] == "com.vikramsg.dotfiles.lch-example-watcher"
    assert plist["WatchPaths"] == [str(watch_path.resolve())]
    assert plist["ProgramArguments"] == list(command)


def test_list_known_jobs_includes_installed_watchers_without_duplicates(native_commands: NativeCommands) -> None:
    # GIVEN
    settings = native_commands.settings("darwin")
    config = LchConfig(
        namespace="com.example",
        services={"lch-example-watcher": CommandService(command=("example", "run"))},
    )
    launch_agents = settings.home / "Library/LaunchAgents"
    launch_agents.mkdir(parents=True)
    for label in ("com.example.lch-screenshot-clipboard", "com.example.lch-example-watcher"):
        (launch_agents / f"{label}.plist").write_bytes(plistlib.dumps({"Label": label}))
    native_commands.mark_loaded("com.example.lch-example-watcher")

    # WHEN
    jobs = list_known_jobs(config, settings)

    # THEN
    assert [(job.job_id, job.installed, job.loaded) for job in jobs] == [
        ("lch-example-watcher", True, True),
        ("lch-screenshot-clipboard", True, False),
    ]


def test_install_status_logs_and_uninstall_use_expected_paths(native_commands: NativeCommands) -> None:
    # GIVEN
    settings = native_commands.settings("darwin")
    settings.config_file.parent.mkdir(parents=True)
    settings.config_file.write_text('[services.example]\ncommand = ["true"]\n', encoding="utf-8")
    label = "com.vikramsg.dotfiles.example"
    native_commands.mark_loaded(label)
    logs = settings.home / "Library/Logs"
    path = settings.home / "Library/LaunchAgents" / f"{label}.plist"
    app = lch_app()
    runner = CliRunner()

    # WHEN
    installed = runner.invoke(app, ["install", "example"], obj=settings)
    installed_path_exists = path.is_file()
    status = runner.invoke(app, ["status", "example"], obj=settings)
    paths = runner.invoke(app, ["logs", "example", "--paths"], obj=settings)
    uninstalled = runner.invoke(app, ["uninstall", "example"], obj=settings)

    # THEN
    assert installed.exit_code == status.exit_code == paths.exit_code == uninstalled.exit_code == 0
    assert installed.output.strip() == uninstalled.output.strip() == str(path)
    assert installed_path_exists
    assert not path.exists()
    assert status.output.strip() == "loaded"
    assert paths.output.splitlines() == [str(logs / f"{label}.out.log"), str(logs / f"{label}.err.log")]
    assert native_commands.calls("launchctl") == [
        ["unload", str(path)],
        ["load", str(path)],
        ["list", label],
        ["unload", str(path)],
    ]


def test_install_watcher_command_passes_explicit_contract_to_launchd(native_commands: NativeCommands) -> None:
    # GIVEN
    settings = native_commands.settings("darwin")
    watch_path = settings.home / "watched path"
    command = ["/usr/local/bin/example", "run", "source event"]

    # WHEN
    result = CliRunner().invoke(
        lch_app(), ["install-watcher", "lch-example-watcher", str(watch_path), *command], obj=settings
    )

    # THEN
    assert result.exit_code == 0, result.output
    plist = plistlib.loads(Path(result.output.strip()).read_bytes())
    assert plist["Label"] == "com.vikramsg.dotfiles.lch-example-watcher"
    assert plist["WatchPaths"] == [str(watch_path.resolve())]
    assert plist["ProgramArguments"] == command


def test_logs_command_shows_launchd_log_contents_by_default(native_commands: NativeCommands) -> None:
    # GIVEN
    settings = native_commands.settings("darwin")
    logs = settings.home / "Library/Logs"
    logs.mkdir(parents=True)
    stdout = logs / "com.vikramsg.dotfiles.lch-example-watcher.out.log"
    stderr = logs / "com.vikramsg.dotfiles.lch-example-watcher.err.log"
    stdout.write_text("stdout full log\n", encoding="utf-8")
    stderr.write_text("stderr full log\n", encoding="utf-8")

    # WHEN
    result = CliRunner().invoke(lch_app(), ["logs", "lch-example-watcher", "--lines", "50"], obj=settings)

    # THEN
    assert result.exit_code == 0, result.output
    assert "== stdout: ~/Library/Logs/com.vikramsg.dotfiles.lch-example-watcher.out.log ==\n\n" in result.output
    assert "== stderr: ~/Library/Logs/com.vikramsg.dotfiles.lch-example-watcher.err.log ==\n\n" in result.output
    assert "stdout full log" in result.output
    assert "stderr full log" in result.output
    assert native_commands.calls("tail") == [["-n", "50", str(stdout)], ["-n", "50", str(stderr)]]


def test_logs_command_can_follow_one_launchd_stream(native_commands: NativeCommands) -> None:
    # GIVEN
    settings = native_commands.settings("darwin")
    stderr = settings.home / "Library/Logs/com.vikramsg.dotfiles.lch-example-watcher.err.log"

    # WHEN
    result = CliRunner().invoke(
        lch_app(), ["logs", "lch-example-watcher", "--follow", "--lines", "10", "--stream", "stderr"], obj=settings
    )

    # THEN
    assert result.exit_code == 0, result.output
    assert native_commands.calls("tail") == [["-n", "10", "-F", str(stderr)]]


def test_logs_command_can_print_one_launchd_log_path(native_commands: NativeCommands) -> None:
    # GIVEN
    settings = native_commands.settings("darwin")
    stderr = settings.home / "Library/Logs/com.vikramsg.dotfiles.lch-example-watcher.err.log"

    # WHEN
    result = CliRunner().invoke(
        lch_app(), ["logs", "lch-example-watcher", "--paths", "--stream", "stderr"], obj=settings
    )

    # THEN
    assert result.exit_code == 0, result.output
    assert result.output.splitlines() == [str(stderr)]
