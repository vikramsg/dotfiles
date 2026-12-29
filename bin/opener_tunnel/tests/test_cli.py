from click.testing import CliRunner

from opener_tunnel.cli import opener_app


def test_cli_exposes_run_without_doctor() -> None:
    # GIVEN
    runner = CliRunner()

    # WHEN
    result = runner.invoke(opener_app(), ["--help"])

    # THEN
    assert result.exit_code == 0
    assert "run" in result.output
    assert "doctor" not in result.output
