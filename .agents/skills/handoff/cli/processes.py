"""Subprocess execution with the environment supplied by the CLI entrypoint."""

import subprocess
from collections.abc import Mapping
from pathlib import Path
from shutil import which

from models import FrozenModel, HandoffError


class Commands(FrozenModel):
    environment: Mapping[str, str]

    def capture(
        self, argv: list[str], *, cwd: Path | None = None, stdin: str | None = None
    ) -> subprocess.CompletedProcess[str]:
        try:
            return subprocess.run(
                argv, cwd=cwd, env=self.environment, input=stdin, capture_output=True, text=True, check=False
            )
        except FileNotFoundError as error:
            if cwd is not None and error.filename in (cwd, str(cwd)):
                raise HandoffError(f"working directory does not exist: {cwd}") from error
            raise HandoffError(f"{argv[0]} is not on PATH") from error

    def run(self, argv: list[str], *, cwd: Path | None = None, stdin: str | None = None) -> str:
        result = self.capture(argv, cwd=cwd, stdin=stdin)
        if result.returncode != 0:
            raise HandoffError(f"{' '.join(argv)}: {result.stderr.strip() or result.stdout.strip()}")
        return result.stdout.strip()

    def executable(self, name: str) -> str:
        executable = which(name, path=self.environment.get("PATH", ""))
        if executable is None:
            raise HandoffError(f"{name} is not on PATH")
        return executable
