"""The one way mux-split starts a process."""

import json
import subprocess
from typing import Any, Protocol


class ShellClient(Protocol):
    """Runs a command; the script starts no process any other way."""

    def run(
        self, argv: list[str], *, input: str | None = None, timeout: float | None = None
    ) -> subprocess.CompletedProcess[str]: ...


class SubprocessShell:
    def run(
        self, argv: list[str], *, input: str | None = None, timeout: float | None = None
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            argv,
            input=input,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )


def run_json(shell: ShellClient, argv: list[str]) -> Any:
    """A command's JSON output, or its error output as the exception."""
    result = shell.run(argv)
    if result.returncode:
        raise RuntimeError(
            result.stderr.strip() or result.stdout.strip() or f"{argv[0]} failed"
        )
    return json.loads(result.stdout)
