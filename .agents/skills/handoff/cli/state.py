"""Handoff records and process boundaries."""

import subprocess
from collections.abc import Callable, Mapping
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Annotated, Literal

from pydantic import BaseModel, Field, TypeAdapter

type Env = Mapping[str, str]
type Runner = Callable[[list[str], Env, Path | None, str | None], subprocess.CompletedProcess[str]]
type Backend = Literal["herdr", "rex"]


class HandoffError(Exception):
    """A refused or failed handoff operation."""


class HerdrPlacement(BaseModel, frozen=True, extra="forbid"):
    terminal: str
    space_id: str


class RexPlacement(BaseModel, frozen=True, extra="forbid"):
    window_id: str
    block_id: str


class HerdrSplit(BaseModel, frozen=True, extra="forbid"):
    terminal: str


class RexSplit(BaseModel, frozen=True, extra="forbid"):
    block_id: str


type Placement = HerdrPlacement | RexPlacement
type Split = HerdrSplit | RexSplit


class BranchOrigin(BaseModel, frozen=True, extra="forbid"):
    base: str | None = None


class PrOrigin(BaseModel, frozen=True, extra="forbid"):
    pr: int


class BareHandle(BaseModel, frozen=True, extra="forbid"):
    kind: Literal["worktree"] = "worktree"
    branch: str
    worktree: Path
    origin: BranchOrigin | PrOrigin


class WorkerHandle(BaseModel, frozen=True, extra="forbid"):
    kind: Literal["native", "external"]
    branch: str
    worktree: Path
    placement: Placement
    worker_session_id: str


type Handle = Annotated[BareHandle | WorkerHandle, Field(discriminator="kind")]


class ReviewSession(BaseModel, frozen=True, extra="forbid"):
    session_id: str
    split: Split


class LastSend(BaseModel, frozen=True, extra="forbid"):
    message_id: str
    since_idle: float


def run_process(argv: list[str], env: Env, cwd: Path | None, stdin: str | None) -> subprocess.CompletedProcess[str]:
    """Capture text and leave exit status interpretation to the caller."""
    return subprocess.run(argv, env=env, cwd=cwd, input=stdin, capture_output=True, text=True)


def output(result: subprocess.CompletedProcess[str]) -> str:
    """Read stdout or raise with the command's failure."""
    if result.returncode:
        raise HandoffError(f"{' '.join(result.args)}: {result.stderr.strip() or result.stdout.strip()}")
    return result.stdout.strip()


def read_state[T](path: Path, schema: TypeAdapter[T]) -> T | None:
    """Return absence only for a missing file."""
    try:
        return schema.validate_json(path.read_bytes())
    except FileNotFoundError:
        return None


def state_matches[T: BaseModel](path: Path, expected: T) -> bool:
    """Check that another command has not stopped or replaced this operation."""
    return read_state(path, TypeAdapter(type(expected))) == expected


def save_state(path: Path, state: BaseModel) -> None:
    """Publish a complete record or leave the previous record in place."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete_on_close=False) as stream:
        stream.write(state.model_dump_json().encode() + b"\n")
        stream.close()
        Path(stream.name).replace(path)
