"""Resolve runtime paths and load configured services from TOML."""

import os
import shutil
import tomllib
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, Field, ValidationInfo, field_validator

DEFAULT_NAMESPACE = "com.vikramsg.dotfiles"
SERVICE_RESTART_SECONDS = 10
NonEmptyString = Annotated[str, Field(min_length=1)]
ServiceOS = Literal["macos", "linux"]


class LchSettings(BaseModel, frozen=True):
    """Home, platform and process environment from the command boundary."""

    home: Path
    platform: str
    environ: dict[str, str]

    @property
    def service_os(self) -> ServiceOS | None:
        """Identify platforms that can be named in a service's OS filter."""
        if self.platform == "darwin":
            return "macos"
        if self.platform.startswith("linux"):
            return "linux"
        return None

    @property
    def config_file(self) -> Path:
        """Locate the config, honoring LCH_CONFIG_FILE when set."""
        default = self.home / ".config/lch/config.toml"
        return self.expand_path(self.environ.get("LCH_CONFIG_FILE", default))

    def expand_path(self, path: str | Path) -> Path:
        """Expand the current user's tilde against the supplied home."""
        value = Path(path)
        parts = value.parts
        return self.home.joinpath(*parts[1:]) if parts and parts[0] == "~" else value.expanduser()

    def tool_path(self, name: str) -> Path:
        """Resolve a tool's override or its usual installation under the user's home."""
        setting = f"{name.upper().replace('-', '_')}_BIN_PATH"
        return self.expand_path(self.environ.get(setting, self.home / ".local/bin" / name))

    def find_executable(self, name: str) -> Path:
        """Find the executable using the supplied PATH and pass an absolute path to the OS."""
        if "/" in name:
            return Path(name).absolute()
        command = shutil.which(name, path=self.environ.get("PATH", os.defpath))
        if command is None:
            raise FileNotFoundError(name)
        return Path(command).absolute()


class CommandService(BaseModel, extra="forbid", frozen=True):
    """A foreground command that may be restricted to specific operating systems."""

    command: tuple[NonEmptyString, ...] = Field(min_length=1)
    os: tuple[ServiceOS, ...] | None = Field(default=None, min_length=1)


class ApplicationDefinition(BaseModel, extra="forbid", frozen=True):
    """A desktop application at a configured path."""

    path: Path

    @field_validator("path", mode="before")
    @staticmethod
    def _expand_application_path(value: object, info: ValidationInfo) -> Path:
        if not isinstance(value, (str, Path)) or not str(value):
            raise ValueError("application path must not be empty")
        settings = info.context
        return settings.expand_path(value) if isinstance(settings, LchSettings) else Path(value).expanduser()


class MacOSApplication(ApplicationDefinition):
    """A bundle launched through macOS LaunchServices."""

    type: Literal["macos"]


class LinuxApplication(ApplicationDefinition):
    """Reserved configuration shape; Linux application launch is not implemented."""

    type: Literal["linux"]


Application = Annotated[
    MacOSApplication | LinuxApplication,
    Field(discriminator="type"),
]


class ApplicationService(BaseModel, extra="forbid", frozen=True):
    """A service for a platform-specific desktop application."""

    application: Application


Service = CommandService | ApplicationService


class LchConfig(BaseModel, extra="forbid", frozen=True):
    """The namespace for installed labels and the services keyed by job ID."""

    namespace: NonEmptyString = DEFAULT_NAMESPACE
    services: dict[str, Service] = Field(default_factory=dict)


def load_config(settings: LchSettings, *, path: Path | None = None) -> LchConfig:
    """Read and validate a config; an absent file leaves only the default namespace."""
    config_file = settings.config_file if path is None else settings.expand_path(path)
    if not config_file.exists():
        return LchConfig()
    with config_file.open("rb") as stream:
        return LchConfig.model_validate(tomllib.load(stream), context=settings)
