"""The one way mux-split starts a process."""

import json
import queue
import subprocess
import threading
from collections.abc import Iterator
from contextlib import AbstractContextManager, contextmanager, suppress
from pathlib import Path
from typing import Any, Protocol


class LineChannel(Protocol):
    """A running program spoken to a line at a time, on its stdin and stdout."""

    def send(self, line: str) -> None: ...

    def receive(self, timeout: float) -> str:
        """The next line of output, without its newline. Raises TimeoutError when none
        comes within timeout seconds, and EOFError once the output has ended."""
        ...


class ShellClient(Protocol):
    """Runs a command; the script starts no process any other way."""

    def run(
        self, argv: list[str], *, input: str | None = None, timeout: float | None = None
    ) -> subprocess.CompletedProcess[str]: ...

    def open(
        self, argv: list[str], *, cwd: Path
    ) -> AbstractContextManager[LineChannel]: ...


class _ProcessChannel:
    def __init__(self, process: subprocess.Popen[str], lines: queue.Queue[str | None]):
        self._process = process
        self._lines = lines

    def send(self, line: str) -> None:
        assert self._process.stdin is not None
        self._process.stdin.write(line + "\n")
        self._process.stdin.flush()

    def receive(self, timeout: float) -> str:
        try:
            line = self._lines.get(timeout=timeout)
        except queue.Empty:
            raise TimeoutError(f"no output within {timeout:g} s") from None
        if line is None:
            # Kept for later calls, which also find the output ended.
            self._lines.put(None)
            raise EOFError
        return line


class SubprocessShell:
    def __init__(self, *, close_timeout: float = 2.0) -> None:
        # How long a program opened with open() gets to exit after its stdin closes,
        # before it is killed.
        self.close_timeout = close_timeout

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

    @contextmanager
    def open(self, argv: list[str], *, cwd: Path) -> Iterator[LineChannel]:
        """Starts argv in cwd. On leaving, after success, failure or Ctrl-C, its stdin
        is closed, it is killed if it hasn't exited within close_timeout, and its pipes
        and reader are released. Its error output is discarded, so it cannot fill an
        unread pipe."""
        process = subprocess.Popen(
            argv,
            cwd=cwd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
        )
        assert process.stdin is not None and process.stdout is not None
        stdout = process.stdout
        lines: queue.Queue[str | None] = queue.Queue()

        def read() -> None:
            with suppress(ValueError, OSError):
                for line in stdout:
                    lines.put(line.rstrip("\n"))
            lines.put(None)

        reader = threading.Thread(target=read, daemon=True)
        reader.start()
        try:
            yield _ProcessChannel(process, lines)
        finally:
            with suppress(BrokenPipeError):
                process.stdin.close()
            try:
                process.wait(timeout=self.close_timeout)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
            # The reader ends at EOF, which the exited process has given.
            reader.join()
            stdout.close()


def run_json(shell: ShellClient, argv: list[str]) -> Any:
    """A command's JSON output, or its error output as the exception."""
    result = shell.run(argv)
    if result.returncode:
        raise RuntimeError(
            result.stderr.strip() or result.stdout.strip() or f"{argv[0]} failed"
        )
    return json.loads(result.stdout)
