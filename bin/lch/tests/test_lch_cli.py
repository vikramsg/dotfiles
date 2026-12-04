from click.testing import CliRunner


def test_help_lists_install_and_run_commands():
    from lch.cli import main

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
