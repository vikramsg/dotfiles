"""Subprocess execution and atomic JSON persistence."""

import subprocess
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import TYPE_CHECKING

from pydantic import TypeAdapter

from handoff.models import HandoffError

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

    from pydantic import BaseModel

type Env = Mapping[str, str]
type Runner = Callable[[list[str], Env, Path | None, str | None], subprocess.CompletedProcess[str]]


def run_process(argv: list[str], env: Env, cwd: Path | None, stdin: str | None) -> subprocess.CompletedProcess[str]:
    """Capture text and leave exit status interpretation to the caller."""
    return subprocess.run(argv, env=env, cwd=cwd, input=stdin, capture_output=True, text=True, check=False)


def output(result: subprocess.CompletedProcess[str]) -> str:
    """Read stdout or raise with the command's failure."""
    if result.returncode:
        raise HandoffError(f"{' '.join(result.args)}: {result.stderr.strip() or result.stdout.strip()}")
    return result.stdout.strip()


def read_json[T](path: Path, schema: TypeAdapter[T]) -> T | None:
    """Return absence only for a missing file."""
    try:
        return schema.validate_json(path.read_bytes())
    except FileNotFoundError:
        return None


def save_json(path: Path, state: BaseModel) -> None:
    """Publish a complete record or leave the previous record in place."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete_on_close=False) as stream:
        stream.write(state.model_dump_json().encode() + b"\n")
        stream.close()
        Path(stream.name).replace(path)


def json_matches[T: BaseModel](path: Path, expected: T) -> bool:
    """Check that another command has not stopped or replaced this operation."""
    return read_json(path, TypeAdapter(type(expected))) == expected
