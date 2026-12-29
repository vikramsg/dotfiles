from pathlib import Path

import pytest
from pydantic import ValidationError

from lch.config import CommandService, LchConfig, LchSettings, load_config
from lch.jobs import get_job_identity, get_service_definition


def test_load_config_reads_namespace_from_effective_file(tmp_path: Path) -> None:
    # GIVEN
    config_file = tmp_path / "custom.toml"
    config_file.write_text('namespace = "com.example.dotfiles"\n', encoding="utf-8")
    settings = LchSettings(home=tmp_path, platform="linux", environ={"LCH_CONFIG_FILE": str(config_file)})

    # WHEN
    config = load_config(settings)

    # THEN
    assert config.namespace == "com.example.dotfiles"


def test_get_job_identity_uses_namespace_without_a_registered_job() -> None:
    # GIVEN
    config = LchConfig(namespace="com.example.dotfiles")

    # WHEN
    identity = get_job_identity("lch-example-watcher", config)

    # THEN
    assert identity.job_id == "lch-example-watcher"
    assert identity.label == "com.example.dotfiles.lch-example-watcher"


def test_load_config_uses_default_path_when_override_is_absent(settings: LchSettings) -> None:
    # GIVEN
    config_file = settings.home / ".config/lch/config.toml"
    config_file.parent.mkdir(parents=True)
    config_file.write_text('namespace = "com.example.default"\n', encoding="utf-8")

    # WHEN
    config = load_config(settings)

    # THEN
    assert settings.config_file == config_file
    assert config.namespace == "com.example.default"


def test_load_config_reads_commented_service(settings: LchSettings) -> None:
    # GIVEN
    config_file = settings.home / "config.toml"
    config_file.write_text(
        """
# Prefix used for labels.
namespace = "com.example.dotfiles"

[services.lch-opener-tunnel]
# Persistent domain command.
command = ["opener-tunnel", "run"]
""",
        encoding="utf-8",
    )

    # WHEN
    config = load_config(settings, path=config_file)
    service = get_service_definition("lch-opener-tunnel", config, settings)

    # THEN
    assert service.label == "com.example.dotfiles.lch-opener-tunnel"
    assert service.service == CommandService(command=("opener-tunnel", "run"))
    assert config.services["lch-opener-tunnel"] == service.service


def test_repository_toml_loads_with_configured_services(settings: LchSettings) -> None:
    # GIVEN
    config_file = Path(__file__).resolve().parents[3] / "lch/config.toml"

    # WHEN
    config = load_config(settings, path=config_file)

    # THEN
    assert config.namespace == "com.vikramsg.dotfiles"
    assert config.services["lch-opener-tunnel"] == CommandService(command=("opener-tunnel", "run"))
    assert config.services["lch-macflow"].model_dump() == {
        "application": {"type": "macos", "path": settings.home / "Applications/Macflow.app"},
    }


def test_load_config_accepts_reserved_linux_application(settings: LchSettings) -> None:
    # GIVEN
    config_file = settings.home / "config.toml"
    config_file.write_text(
        """
namespace = "com.example"

[services.example.application]
type = "linux"
path = "~/.local/share/applications/example.desktop"
""",
        encoding="utf-8",
    )

    # WHEN
    service = load_config(settings, path=config_file).services["example"]

    # THEN
    assert service.model_dump() == {
        "application": {"type": "linux", "path": settings.home / ".local/share/applications/example.desktop"},
    }


def test_load_config_reads_command_service_platform_scope(settings: LchSettings) -> None:
    # GIVEN
    config_file = settings.home / "config.toml"
    config_file.write_text(
        '[services.scoped]\ncommand = ["example"]\nos = ["linux", "macos"]\n'
        '[services.unscoped]\ncommand = ["example"]\n',
        encoding="utf-8",
    )

    # WHEN
    services = load_config(settings, path=config_file).services

    # THEN
    assert services["scoped"] == CommandService(command=("example",), os=("linux", "macos"))
    assert services["unscoped"] == CommandService(command=("example",))


@pytest.mark.parametrize(
    "service_body",
    [
        "",
        "command = []",
        'command = ["example", ""]',
        'command = ["example"]\nos = []',
        'command = ["example"]\nos = ["windows"]',
        'command = ["example"]\napplication = {type = "macos", path = "/Applications/Example.app"}',
        'application = {path = "/Applications/Example.app"}',
        'application = {type = "windows", path = "C:/Example.exe"}',
        'application = {type = "macos", path = ""}',
        'application = {type = "macos", path = "/Applications/Example.app", typo = true}',
    ],
)
def test_load_config_rejects_invalid_service_shapes(settings: LchSettings, service_body: str) -> None:
    # GIVEN
    config_file = settings.home / "config.toml"
    config_file.write_text(f'namespace = "com.example"\n\n[services.example]\n{service_body}\n', encoding="utf-8")

    # WHEN
    with pytest.raises(ValidationError) as error:
        load_config(settings, path=config_file)

    # THEN
    assert {item["loc"][0] for item in error.value.errors()} == {"services"}


@pytest.fixture
def settings(tmp_path: Path) -> LchSettings:
    return LchSettings(home=tmp_path, platform="linux", environ={})
