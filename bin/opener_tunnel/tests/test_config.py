import re
from pathlib import Path

import pytest

from opener_tunnel.config import ConfigError, load_config


def test_loads_commented_repository_config(tmp_path: Path) -> None:
    # GIVEN
    config_file = Path(__file__).resolve().parents[3] / "opener_tunnel/config.toml"

    # WHEN
    config = load_config(config_file, home=tmp_path, env={})

    # THEN
    assert config.socket_path == tmp_path / ".opener.sock"
    assert config.browser.command == ("open",)
    assert config.ssh.command == "ssh"
    assert config.vm.host == "vm-us"
    assert config.vm.socket_path == "/home/vikram_orbio_earth/.opener.sock"


@pytest.mark.parametrize("ssh_args", [[], ["-N", "-T"]])
def test_config_override_and_ssh_argv_order(tmp_path: Path, ssh_args: list[str]) -> None:
    # GIVEN
    config_file = tmp_path / "config.toml"
    config_file.write_text(
        f"""
socket_path = "~/local.sock"

[browser]
command = ["browser", "--new"]

[ssh]
command = "test-ssh"
args = {ssh_args}

[vm]
host = "vm-test"
socket_path = "/home/test/remote.sock"
""".strip()
        + "\n"
    )
    env = {"OPENER_TUNNEL_CONFIG_FILE": "~/config.toml"}

    # WHEN
    config = load_config(home=tmp_path, env=env)

    # THEN
    assert config.socket_path == tmp_path / "local.sock"
    assert config.ssh_argv() == [
        "test-ssh",
        *ssh_args,
        "-R",
        f"/home/test/remote.sock:{tmp_path}/local.sock",
        "vm-test",
    ]


def test_default_config_path(tmp_path: Path) -> None:
    # GIVEN
    expected_path = tmp_path / ".config/opener-tunnel/config.toml"

    # WHEN
    with pytest.raises(ConfigError, match=re.escape(str(expected_path))) as error:
        load_config(home=tmp_path, env={})

    # THEN
    assert str(error.value) == f"configuration file not found: {expected_path}"


@pytest.mark.parametrize(
    ("contents", "message"),
    [
        ("", "socket_path must be a non-empty string"),
        (
            """
socket_path = "~/socket"
[browser]
command = []
[ssh]
command = "ssh"
args = []
[vm]
host = "vm"
socket_path = "/tmp/socket"
""",
            "browser.command must be a non-empty array of strings",
        ),
    ],
)
def test_rejects_missing_or_malformed_required_values(tmp_path: Path, contents: str, message: str) -> None:
    # GIVEN
    config_file = tmp_path / "config.toml"
    config_file.write_text(contents)

    # WHEN
    with pytest.raises(ConfigError, match=re.escape(message)) as error:
        load_config(config_file, home=tmp_path, env={})

    # THEN
    assert str(error.value) == message
