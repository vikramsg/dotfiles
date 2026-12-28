"""Shared handoff records and errors."""

from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, Field

type Backend = Literal["herdr", "rex"]


class HandoffError(Exception):
    """A refused or failed handoff operation."""


class HerdrPlacement(BaseModel, frozen=True, extra="forbid"):
    """A worker terminal and the Herdr space that owns it."""

    terminal: str
    space_id: str


class RexPlacement(BaseModel, frozen=True, extra="forbid"):
    """A worker block and the Rex window that owns it."""

    window_id: str
    block_id: str


class HerdrSplit(BaseModel, frozen=True, extra="forbid"):
    """A reviewer terminal within the worker's Herdr space."""

    terminal: str


class RexSplit(BaseModel, frozen=True, extra="forbid"):
    """A reviewer block within the worker's Rex window."""

    block_id: str


type Placement = HerdrPlacement | RexPlacement
type Split = HerdrSplit | RexSplit


class BranchOrigin(BaseModel, frozen=True, extra="forbid"):
    """A branch request with an optional explicit starting branch."""

    base: str | None = None


class PrOrigin(BaseModel, frozen=True, extra="forbid"):
    """A request to start from an existing pull request."""

    pr: int


class BareHandle(BaseModel, frozen=True, extra="forbid"):
    """A prepared worktree that can still be adopted by a worker."""

    kind: Literal["worktree"] = "worktree"
    branch: str
    worktree: Path
    origin: BranchOrigin | PrOrigin


class WorkerHandle(BaseModel, frozen=True, extra="forbid"):
    """A worktree with a worker session and its terminal placement."""

    kind: Literal["native", "external"]
    branch: str
    worktree: Path
    placement: Placement
    worker_session_id: str


type Handle = Annotated[BareHandle | WorkerHandle, Field(discriminator="kind")]
