"""Configuration for the handoff CLI entry point."""

from pydantic import BaseModel, Field


class HandoffConfig(BaseModel, frozen=True, extra="forbid"):
    """Set which ignored note directories survive worktree removal."""

    note_dirs: tuple[str, ...] = Field(
        default=(".agents/plans", ".agents/implementation-notes", ".agents/research"),
        min_length=1,
    )
