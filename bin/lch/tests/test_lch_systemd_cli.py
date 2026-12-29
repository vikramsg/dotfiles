from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from click.testing import CliRunner

from lch.cli import lch_app
from lch.config import CommandService, LchConfig
from lch.systemd import install_job, install_watcher, list_known_jobs

if TYPE_CHECKING:
    from .fakes import NativeCommands


def test_systemd_install_watcher_writes_explicit_dispatch_command(native_commands: NativeCommands) -> None:
    # GIVEN
    settings = native_commands.settings("linux")
    config = LchConfig(namespace="com.example")
    watched = settings.home / "watched"

    # WHEN
    path = install_watcher(
        "lch-example-watcher",
        config,
        settings,
        watch_path=watched,
        dispatch_command=("/usr/local/bin/example", "run", "source"),
    )

    # THEN
    assert f"PathModified={watched.resolve()}" in path.read_text(encoding="utf-8")
    assert "ExecStart=/usr/local/bin/example run source" in path.with_suffix(".service").read_text(encoding="utf-8")
    assert native_commands.calls("systemctl") == [
        ["--user", "daemon-reload"],
        ["--user", "enable", "--now", "com.example.lch-example-watcher.path"],
    ]


def test_systemd_list_includes_installed_generic_watchers_without_duplicates(native_commands: NativeCommands) -> None:
    # GIVEN
    settings = native_commands.settings("linux")
    config = LchConfig(
        namespace="com.example",
        services={"lch-example-watcher": CommandService(command=("example", "run"))},
    )
    unit_directory = settings.home / ".config/systemd/user"
    unit_directory.mkdir(parents=True)
    for label in ("com.example.lch-screenshot-clipboard", "com.example.lch-example-watcher"):
        (unit_directory / f"{label}.path").touch()
    (unit_directory / "com.example.lch-example-watcher.service").touch()
    native_commands.mark_loaded("com.example.lch-example-watcher.path")

    # WHEN
    jobs = list_known_jobs(config, settings)

    # THEN
    assert [(job.job_id, job.installed, job.loaded) for job in jobs] == [
        ("lch-example-watcher", True, True),
        ("lch-screenshot-clipboard", True, False),
    ]


def test_cli_install_uses_systemd_on_linux(native_commands: NativeCommands) -> None:
    # GIVEN
    settings = native_commands.settings("linux")
    settings.config_file.parent.mkdir(parents=True)
    settings.config_file.write_text('[services.lch-screenshot-clipboard]\ncommand = ["example"]\n', encoding="utf-8")

    # WHEN
    result = CliRunner().invoke(lch_app(), ["install", "lch-screenshot-clipboard"], obj=settings)

    # THEN
    assert result.exit_code == 0, result.output
    unit_path = settings.home / ".config/systemd/user/com.vikramsg.dotfiles.lch-screenshot-clipboard.service"
    assert Path(result.output.strip()) == unit_path
    assert unit_path.is_file()
    assert not (settings.home / "Library").exists()


def test_cli_status_uses_systemd_on_linux(native_commands: NativeCommands) -> None:
    # GIVEN
    settings = native_commands.settings("linux")
    label = "com.vikramsg.dotfiles.lch-screenshot-clipboard"
    native_commands.mark_loaded(f"{label}.service")

    # WHEN
    result = CliRunner().invoke(lch_app(), ["status", "lch-screenshot-clipboard"], obj=settings)

    # THEN
    assert result.exit_code == 0, result.output
    assert result.output.splitlines() == ["loaded"]
    assert native_commands.calls("systemctl") == [
        ["--user", "is-active", f"{label}.path"],
        ["--user", "is-active", f"{label}.service"],
    ]


@pytest.mark.parametrize("follow_flags", [[], ["--follow"]])
def test_cli_logs_runs_journalctl_on_linux(native_commands: NativeCommands, follow_flags: list[str]) -> None:
    # GIVEN
    settings = native_commands.settings("linux")
    label = "com.vikramsg.dotfiles.lch-example-watcher"
    journal_follow = ["-f"] if follow_flags else []

    # WHEN
    result = CliRunner().invoke(
        lch_app(), ["logs", "lch-example-watcher", "--lines", "50", *follow_flags], obj=settings
    )

    # THEN
    assert result.exit_code == 0, result.output
    assert native_commands.calls("journalctl") == [
        ["--user", "-n", "50", *journal_follow, "-u", f"{label}.service", "-u", f"{label}.path"],
    ]


def test_cli_logs_can_print_journalctl_commands(native_commands: NativeCommands) -> None:
    # GIVEN
    settings = native_commands.settings("linux")
    label = "com.vikramsg.dotfiles.lch-example-watcher"

    # WHEN
    result = CliRunner().invoke(lch_app(), ["logs", "lch-example-watcher", "--paths"], obj=settings)

    # THEN
    assert result.exit_code == 0, result.output
    assert result.output.splitlines() == [f"journalctl --user -u {label}.service", f"journalctl --user -u {label}.path"]
    assert not (native_commands.directory / "journalctl.calls").exists()


def test_systemd_install_runs_a_configured_command_service_and_keeps_it_running(
    native_commands: NativeCommands,
) -> None:
    # GIVEN
    settings = native_commands.settings("linux")
    config = LchConfig(namespace="com.example", services={"lch-watcher": CommandService(command=("example", "watch"))})

    # WHEN
    unit_path = install_job("lch-watcher", config, settings)

    # THEN
    assert unit_path == settings.home / ".config/systemd/user/com.example.lch-watcher.service"
    unit = unit_path.read_text(encoding="utf-8")
    assert f"ExecStart={settings.home}/.local/bin/lch run lch-watcher" in unit
    assert "Restart=always" in unit
    assert "WantedBy=default.target" in unit
    assert native_commands.calls("systemctl") == [
        ["--user", "daemon-reload"],
        ["--user", "enable", "com.example.lch-watcher.service"],
        ["--user", "restart", "com.example.lch-watcher.service"],
    ]
