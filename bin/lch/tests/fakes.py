"""Temporary native executables that record their arguments and report job status."""

from typing import TYPE_CHECKING

from pydantic import TypeAdapter

from lch.config import LchSettings

if TYPE_CHECKING:
    from pathlib import Path


class NativeCommands:
    def __init__(self, home: Path, directory: Path) -> None:
        self.home = home
        self.directory = directory

    def settings(self, platform: str) -> LchSettings:
        return LchSettings(home=self.home, platform=platform, environ={"PATH": str(self.directory)})

    def mark_loaded(self, label: str) -> None:
        (self.directory / "active" / label).touch()

    def calls(self, executable: str) -> list[list[str]]:
        log = self.directory / f"{executable}.calls"
        parser = TypeAdapter(list[str])
        return [parser.validate_json(line) for line in log.read_text(encoding="utf-8").splitlines()]
