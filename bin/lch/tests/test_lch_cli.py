import plistlib
import sys

import pytest
from click.testing import CliRunner

from lch.cli import main


def test_help_lists_install_and_run_commands():
    runner = CliRunner()
    result = runner.invoke(main, ["--help"])

    assert result.exit_code == 0
    assert "install" in result.output
    assert "run" in result.output
    assert "list" in result.output
    assert "config" in result.output


def test_list_shows_known_jobs_with_install_and_load_status(monkeypatch):
    from types import SimpleNamespace

    import lch.cli as cli_module

    monkeypatch.setattr(cli_module.sys, "platform", "linux")
    monkeypatch.setattr(
        cli_module,
        "list_known_jobs_systemd",
        lambda: [
            SimpleNamespace(
                job_id="lch-screenshot-clipboard",
                installed=True,
                loaded=True,
                label="com.vikramsg.dotfiles.lch-screenshot-clipboard",
            ),
            SimpleNamespace(
                job_id="lch-example",
                installed=True,
                loaded=True,
                label="com.vikramsg.dotfiles.lch-example",
            )
        ],
    )

    runner = CliRunner()
    result = runner.invoke(cli_module.main, ["list"])

    assert result.exit_code == 0
    assert "JOB" in result.output
    assert "lch-screenshot-clipboard" in result.output
    assert "lch-example" in result.output
    assert "yes" in result.output
    assert "com.vikramsg.dotfiles.lch-screenshot-clipboard" in result.output
    assert "com.vikramsg.dotfiles.lch-example" in result.output


def test_config_reports_effective_paths_and_namespace_format(monkeypatch):
    import lch.cli as cli_module

    monkeypatch.setattr(
        cli_module,
        "render_lch_config",
        lambda: "CONFIG_FILE  ~/.config/lch/config.toml\nNAMESPACE  com.vikramsg.dotfiles\nLCH_BIN  ~/.local/bin/lch",
    )

    runner = CliRunner()
    result = runner.invoke(cli_module.main, ["config"])

    assert result.exit_code == 0
    assert result.output.splitlines() == [
        "CONFIG_FILE  ~/.config/lch/config.toml",
        "NAMESPACE  com.vikramsg.dotfiles",
        "LCH_BIN  ~/.local/bin/lch",
    ]


def test_list_respects_command_service_platform_scope(tmp_path, platform_config):
    # GIVEN
    config_file, current_os = platform_config
    launch_agents = tmp_path / "Library" / "LaunchAgents"
    launch_agents.mkdir(parents=True)
    label = "com.example.foreign"
    (launch_agents / f"{label}.plist").write_bytes(plistlib.dumps({"Label": label}))
    systemd_units = tmp_path / ".config" / "systemd" / "user"
    systemd_units.mkdir(parents=True)
    (systemd_units / f"{label}.path").touch()

    # WHEN
    result = CliRunner().invoke(
        main, ["list"], env={"HOME": str(tmp_path), "LCH_CONFIG_FILE": str(config_file)}
    )

    # THEN
    assert result.exit_code == 0, result.output
    assert {line.split()[0] for line in result.output.splitlines()[1:]} == {current_os, "shared"}


@pytest.mark.parametrize("command", ["install", "run"])
def test_commands_reject_services_scoped_to_a_different_platform(
    tmp_path, platform_config, command
):
    # GIVEN
    config_file, current_os = platform_config

    # WHEN
    result = CliRunner().invoke(
        main, [command, "foreign"], env={"HOME": str(tmp_path), "LCH_CONFIG_FILE": str(config_file)}
    )

    # THEN
    assert result.exit_code == 1
    assert result.output == f"Error: foreign is not supported on {current_os}\n"
    assert list(tmp_path.iterdir()) == [config_file]


@pytest.fixture
def platform_config(tmp_path):
    current_os, other_os = ("macos", "linux") if sys.platform == "darwin" else ("linux", "macos")
    config_file = tmp_path / "config.toml"
    config_file.write_text(
        'namespace = "com.example"\n'
        f'[services.{current_os}]\ncommand = ["true"]\nos = ["{current_os}"]\n'
        f'[services.foreign]\ncommand = ["true"]\nos = ["{other_os}"]\n'
        '[services.shared]\ncommand = ["true"]\n'
    )
    return config_file, current_os
