"""Parse the TOML configuration for the browser opener tunnel."""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Self

from pydantic import BaseModel, BeforeValidator, Field, StringConstraints, ValidationError

if TYPE_CHECKING:
    from collections.abc import Mapping


def _required_text(value: object) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("must be a non-empty string")
    return value


def _expand_home(path: Path, home: Path) -> Path:
    if path.parts[:1] == ("~",):
        return home.joinpath(*path.parts[1:])
    return path.expanduser()


def _config_error(error: ValidationError) -> ConfigError:
    errors = error.errors(include_url=False, include_context=False, include_input=False)
    # Report a bad local socket path or missing table before looking inside the tables.
    issue = next((entry for entry in errors if len(entry["loc"]) == 1), errors[0])
    loc = issue["loc"]
    field = ".".join(map(str, loc[:2]))
    if field in {"browser", "ssh", "vm"}:
        return ConfigError(f"{field} must be a TOML table")
    if field in {"browser.command", "ssh.args"}:
        if loc[2:]:
            return ConfigError(f"{field} must contain only non-empty strings")
        qualifier = "a non-empty array" if field == "browser.command" else "an array"
        return ConfigError(f"{field} must be {qualifier} of strings")
    return ConfigError(f"{field} must be a non-empty string")


_NonBlankText = Annotated[str, BeforeValidator(_required_text)]
_Argument = Annotated[str, StringConstraints(strict=True, min_length=1)]


class ConfigError(ValueError):
    """Raised when opener-tunnel configuration is missing or invalid."""


class BrowserConfig(BaseModel, frozen=True):
    """Browser command and arguments, before appending the requested URL."""

    command: Annotated[tuple[_Argument, ...], Field(min_length=1)]


class SshConfig(BaseModel, frozen=True):
    """SSH command and any extra arguments, before adding the reverse forward."""

    command: _NonBlankText
    args: tuple[_Argument, ...]


class VmConfig(BaseModel, frozen=True):
    """SSH destination and the Unix socket path as seen on that host."""

    host: _NonBlankText
    socket_path: _NonBlankText


class OpenerTunnelConfig(BaseModel, frozen=True):
    """Local browser and socket paired with an SSH destination."""

    socket_path: Annotated[Path, BeforeValidator(_required_text)]
    browser: BrowserConfig
    ssh: SshConfig
    vm: VmConfig

    @classmethod
    def from_file(cls, path: Path, home: Path) -> Self:
        """Validate the TOML file and resolve its local socket against `home`."""
        if not path.is_file():
            raise ConfigError(f"configuration file not found: {path}")
        try:
            data = tomllib.loads(path.read_text())
        except tomllib.TOMLDecodeError as exc:
            raise ConfigError(f"invalid TOML in {path}: {exc}") from exc
        try:
            config = cls.model_validate(data)
        except ValidationError as exc:
            raise _config_error(exc) from exc
        return config.model_copy(update={"socket_path": _expand_home(config.socket_path, home)})

    def ssh_argv(self) -> list[str]:
        """Forward connections from the VM socket to the local listener."""
        return [
            self.ssh.command,
            *self.ssh.args,
            "-R",
            f"{self.vm.socket_path}:{self.socket_path}",
            self.vm.host,
        ]


def load_config(config_file: Path | None = None, *, home: Path, env: Mapping[str, str]) -> OpenerTunnelConfig:
    """Read a TOML file, defaulting to the environment override or the user's config directory."""
    if config_file is None:
        config_file = Path(env.get("OPENER_TUNNEL_CONFIG_FILE", "~/.config/opener-tunnel/config.toml"))
    return OpenerTunnelConfig.from_file(_expand_home(config_file, home), home)
