"""Subprocess execution with the environment supplied by the CLI entrypoint."""

import json
import subprocess
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from shutil import which
from typing import Any

from models import HandoffError, SessionNotFoundError


@dataclass(frozen=True)
class Commands:
    environment: Mapping[str, str]

    def capture(
        self, argv: list[str], *, cwd: Path | None = None, stdin: str | None = None
    ) -> subprocess.CompletedProcess[str]:
        try:
            return subprocess.run(
                argv, cwd=cwd, env=self.environment, input=stdin, capture_output=True, text=True, check=False
            )
        except FileNotFoundError as error:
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

    def api(self, method: str, path: str, body: dict[str, Any] | None = None) -> Any:
        """Use service discovery/authentication from opencode api, preserving its error body."""
        argv = ["opencode", "api", method, path, *(["--data", json.dumps(body)] if body is not None else [])]
        result = self.capture(argv)
        if result.returncode != 0:
            message = f"{' '.join(argv)}: {result.stdout.strip()} {result.stderr.strip()}"
            if '"SessionNotFoundError"' in result.stdout:
                raise SessionNotFoundError(message)
            raise HandoffError(message)
        return json.loads(result.stdout) if result.stdout.strip() else None
