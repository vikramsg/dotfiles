"""Shared identities and persisted handoff handles."""

import re
from dataclasses import dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Annotated, Literal, NewType

from pydantic import BaseModel, ConfigDict, Field, PositiveInt, TypeAdapter, ValidationError

type Backend = Literal["herdr", "rex"]
BranchName = NewType("BranchName", str)


class HandoffError(Exception):
    """A refusal or failed operation."""

    @classmethod
    def from_validation(cls, subject: str, error: ValidationError) -> HandoffError:
        """Identify the input and the first invalid field."""
        problem = error.errors()[0]
        field = ".".join(map(str, problem["loc"]))
        return cls(f"invalid {subject}: {field or 'value'}: {problem['msg']}")


class FrozenModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class HerdrPlacement(FrozenModel):
    terminal: str
    space_id: str


class RexPlacement(FrozenModel):
    window_id: str
    block_id: str


type Placement = HerdrPlacement | RexPlacement


class BranchOrigin(FrozenModel):
    base: BranchName | None = None


class PrOrigin(FrozenModel):
    pr: PositiveInt


class WorktreeHandle(FrozenModel):
    kind: Literal["worktree"] = "worktree"
    branch: BranchName
    worktree: Path
    origin: BranchOrigin | PrOrigin


class WorkerHandle(FrozenModel):
    branch: BranchName
    worktree: Path
    placement: Placement


class NativeOpenCodeHandle(WorkerHandle):
    kind: Literal["native"] = "native"
    worker_session_id: str
    coordinator_session_id: str


class ExternalOpenCodeHandle(WorkerHandle):
    kind: Literal["external"] = "external"
    worker_session_id: str
    coordinator_conversation_id: str


class AgyHandle(WorkerHandle):
    kind: Literal["agy"] = "agy"
    coordinator_conversation_id: str


type SavedHandle = Annotated[
    WorktreeHandle | NativeOpenCodeHandle | ExternalOpenCodeHandle | AgyHandle, Field(discriminator="kind")
]


@dataclass(frozen=True)
class Environment:
    checkout: Path
    cwd: Path
    common_dir: Path
    home: Path
    cli_path: Path

    def worktree_for(self, branch: BranchName) -> Path:
        """Use the same branch slug and repository folder as Herdr."""
        main = self.common_dir.parent if self.common_dir.name == ".git" else self.common_dir
        slug = re.sub(r"[^\w.-]+", "-", branch).strip("-") or "branch"
        return self.home / ".herdr" / "worktrees" / main.name / slug

    def handle_path(self, branch: BranchName) -> Path:
        """Store handles in the common Git directory across checkouts."""
        return self.common_dir / "handoff" / f"{branch}.json"

    def worker_dir(self, branch: BranchName) -> Path:
        """Give even a nested branch its own state directory."""
        return self.common_dir / "handoff" / ".workers" / branch / ".state"

    def is_inside(self, worktree: Path) -> bool:
        """Check both the caller's directory and its selected checkout."""
        return any(path.resolve().is_relative_to(worktree.resolve()) for path in (self.cwd, self.checkout))

    def load(self, branch: BranchName, *, missing_ok: bool = False) -> SavedHandle | None:
        """Read a handle and validate its branch identity against the lookup."""
        path = self.handle_path(branch)
        try:
            handle = TypeAdapter[SavedHandle](SavedHandle).validate_json(path.read_bytes())
        except FileNotFoundError:
            if missing_ok:
                return None
            raise HandoffError(f"no handoff for {branch}: {path} does not exist") from None
        except ValidationError as error:
            raise HandoffError.from_validation(f"handoff handle {path}", error) from error
        if handle.branch != branch:
            raise HandoffError(f"invalid handoff handle {path}: saved branch is {handle.branch}, expected {branch}")
        return handle

    def require(self, branch: BranchName) -> SavedHandle:
        """Load an existing handle."""
        handle = self.load(branch)
        assert handle is not None
        return handle

    def save(self, handle: SavedHandle) -> None:
        """Publish a handle without exposing a partial write."""
        path = self.handle_path(handle.branch)
        path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write(path, handle.model_dump_json())


def atomic_write(path: Path, text: str) -> None:
    """Replace a file within its existing directory and clean up on failure."""
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(text + "\n")
            stream.close()
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)
