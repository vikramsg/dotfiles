import plistlib
from typing import TYPE_CHECKING

import pytest
from click.testing import CliRunner

from lch.cli import lch_app
from lch.config import LchSettings

if TYPE_CHECKING:
    from pathlib import Path

    from .fakes import NativeCommands


def test_help_lists_install_and_run_commands() -> None:
    # GIVEN
    app = lch_app()

    # WHEN
    result = CliRunner().invoke(app, ["--help"])

    # THEN
    assert result.exit_code == 0
    for command in ("install", "run", "list", "config"):
        assert command in result.output


def test_list_shows_known_jobs_with_install_and_load_status(native_commands: NativeCommands) -> None:
    # GIVEN
    settings = native_commands.settings("linux")
    settings.config_file.parent.mkdir(parents=True)
    settings.config_file.write_text(
        '[services.lch-example]\ncommand = ["true"]\n[services.uninstalled]\ncommand = ["true"]\n',
        encoding="utf-8",
    )
    unit_directory = settings.home / ".config/systemd/user"
    unit_directory.mkdir(parents=True)
    (unit_directory / "com.vikramsg.dotfiles.lch-example.service").touch()
    native_commands.mark_loaded("com.vikramsg.dotfiles.lch-example.service")

    # WHEN
    result = CliRunner().invoke(lch_app(), ["list"], obj=settings)

    # THEN
    assert result.exit_code == 0, result.output
    assert result.output.splitlines()[1:] == [
        "lch-example  yes  yes  com.vikramsg.dotfiles.lch-example",
        "uninstalled  no  no  com.vikramsg.dotfiles.uninstalled",
    ]


def test_config_reports_effective_paths_and_namespace_format(tmp_path: Path) -> None:
    # GIVEN
    config_file = tmp_path / "settings.toml"
    config_file.write_text('namespace = "com.example"\n', encoding="utf-8")
    settings = LchSettings(
        home=tmp_path, platform="darwin", environ={"LCH_CONFIG_FILE": str(config_file), "LCH_BIN_PATH": "~/bin/lch"}
    )

    # WHEN
    result = CliRunner().invoke(lch_app(), ["config"], obj=settings)

    # THEN
    assert result.exit_code == 0, result.output
    assert result.output.splitlines()[:5] == [
        f"CONFIG_FILE  {config_file}",
        "NAMESPACE  com.example",
        "LCH_BIN  ~/bin/lch",
        "LAUNCHAGENTS_DIR  ~/Library/LaunchAgents",
        "LOGS_DIR  ~/Library/Logs",
    ]


def test_list_respects_command_service_platform_scope(platform_config: tuple[LchSettings, str]) -> None:
    # GIVEN
    settings, current_os = platform_config
    launch_agents = settings.home / "Library/LaunchAgents"
    launch_agents.mkdir(parents=True)
    label = "com.example.foreign"
    (launch_agents / f"{label}.plist").write_bytes(plistlib.dumps({"Label": label}))
    systemd_units = settings.home / ".config/systemd/user"
    systemd_units.mkdir(parents=True)
    (systemd_units / f"{label}.path").touch()

    # WHEN
    result = CliRunner().invoke(lch_app(), ["list"], obj=settings)

    # THEN
    assert result.exit_code == 0, result.output
    assert {line.split()[0] for line in result.output.splitlines()[1:]} == {current_os, "shared"}


@pytest.mark.parametrize("command", ["install", "run"])
def test_commands_reject_services_scoped_to_a_different_platform(
    platform_config: tuple[LchSettings, str], command: str
) -> None:
    # GIVEN
    settings, current_os = platform_config

    # WHEN
    result = CliRunner().invoke(lch_app(), [command, "foreign"], obj=settings)

    # THEN
    assert result.exit_code == 1
    assert result.output == f"Error: foreign is not supported on {current_os}\n"
    assert not (settings.home / "Library").exists()
    assert not (settings.home / ".config/systemd").exists()


@pytest.fixture(params=[("darwin", "macos", "linux"), ("linux", "linux", "macos")])
def platform_config(request: pytest.FixtureRequest, native_commands: NativeCommands) -> tuple[LchSettings, str]:
    platform, current_os, other_os = request.param
    settings = native_commands.settings(platform)
    config_file = settings.config_file
    config_file.parent.mkdir(parents=True)
    config_file.write_text(
        'namespace = "com.example"\n'
        f'[services.{current_os}]\ncommand = ["true"]\nos = ["{current_os}"]\n'
        f'[services.foreign]\ncommand = ["true"]\nos = ["{other_os}"]\n'
        '[services.shared]\ncommand = ["true"]\n',
        encoding="utf-8",
    )
    return settings, str(current_os)
