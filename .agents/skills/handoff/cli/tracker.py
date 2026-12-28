"""Read and edit the marked handoff table in a GitHub issue."""

import re
from collections.abc import Callable, Mapping
from datetime import date
from pathlib import Path
from typing import ClassVar, Literal

from pydantic import Field, PositiveInt, ValidationError, model_validator

from models import FrozenModel, HandoffError, PrOrigin, SavedHandle, WorktreeHandle
from services import GitHub

type Recipe = Literal["new-change", "continue-pr", "research-issue", "research-pr"]
type Stage = Literal["design", "implementing", "in-review", "blocked", "research"]


class TrackerEntry(FrozenModel):
    branch: str = Field(pattern=r"^[^\s|`<>\x00-\x1f\x7f-\x9f]+$")
    recipe: Recipe
    pr: PositiveInt | None
    issue: PositiveInt | None
    stage: Stage
    updated: date

    @model_validator(mode="after")
    def _check_recipe(self) -> TrackerEntry:
        if self.recipe in ("continue-pr", "research-pr") and self.pr is None:
            raise ValueError(f"{self.recipe} needs a PR")
        if self.recipe == "research-issue" and self.pr is not None:
            raise ValueError("research-issue has no PR")
        return self

    @classmethod
    def checked(cls, **fields: object) -> TrackerEntry:
        """Validate data before planning effects or replacing a row."""
        try:
            return cls.model_validate(fields)
        except ValidationError as error:
            raise HandoffError.from_validation(f"tracker row for {fields['branch']}", error) from error

    @classmethod
    def started(
        cls, branch: str, recipe: Recipe, pr: int | None, issue: int | None, today: date, stage: Stage | None = None
    ) -> TrackerEntry:
        """Start research in `research` and changes in `design` unless overridden."""
        return cls.checked(
            branch=branch,
            recipe=recipe,
            pr=pr,
            issue=issue,
            updated=today,
            stage=stage or ("research" if recipe.startswith("research-") else "design"),
        )

    @classmethod
    def from_row(cls, row: str) -> TrackerEntry:
        """Parse only the table's own row syntax."""
        match = re.fullmatch(
            r"\|\s*`([^`]+)`\s*\|\s*([^|]+?)\s*\|\s*(#\d+)?\s*\|\s*(#\d+)?\s*\|"
            r"\s*([^|]+?)\s*\|\s*([^|]+?)\s*\|",
            row,
        )
        if match is None:
            raise HandoffError(f"unreadable tracker row: {row}")
        branch, recipe, pr, issue, stage, updated = match.groups()
        return cls.checked(
            branch=branch,
            recipe=recipe,
            pr=pr[1:] if pr else None,
            issue=issue[1:] if issue else None,
            stage=stage,
            updated=updated,
        )

    def updated_with(self, today: date, **changes: object) -> TrackerEntry:
        """Keep omitted fields and validate the combined row."""
        return self.checked(
            **(
                self.model_dump()
                | {key: value for key, value in changes.items() if value is not None}
                | {"updated": today}
            )
        )

    def row(self) -> str:
        """Render a row between the board markers."""
        pr = f"#{self.pr}" if self.pr is not None else ""
        issue = f"#{self.issue}" if self.issue is not None else ""
        return f"| `{self.branch}` | {self.recipe} | {pr} | {issue} | {self.stage} | {self.updated} |"


class TrackerBoard(FrozenModel):
    START: ClassVar[str] = "<!-- handoff-tracker:start -->"
    END: ClassVar[str] = "<!-- handoff-tracker:end -->"
    HEADER: ClassVar[str] = "| Branch | Recipe | PR | Issue | Stage | Updated |"
    SEPARATOR: ClassVar[str] = "| --- | --- | --- | --- | --- | --- |"

    before: str
    entries: tuple[TrackerEntry, ...]
    after: str

    @classmethod
    def parse(cls, body: str) -> TrackerBoard:
        """Preserve text around the table and refuse ambiguous markers or rows."""
        if cls.START not in body and cls.END not in body:
            return cls(before=body.rstrip() + "\n\n" if body.strip() else "", entries=(), after="\n")
        before, _, rest = body.partition(cls.START)
        table, end, after = rest.partition(cls.END)
        if not end or body.count(cls.START) != 1 or body.count(cls.END) != 1:
            raise HandoffError(f"the tracking issue needs one {cls.START} before one {cls.END}")
        lines = [line.strip() for line in table.splitlines() if line.strip()]
        if lines and lines[:2] != [cls.HEADER, cls.SEPARATOR]:
            raise HandoffError(f"the tracking issue's table does not start with {cls.HEADER}")
        entries = tuple(TrackerEntry.from_row(line) for line in lines[2:])
        if len({row.branch for row in entries}) != len(entries):
            raise HandoffError("a branch has more than one row")
        return cls(before=before, entries=entries, after=after)

    def entry_for(self, branch: str) -> TrackerEntry | None:
        """Find the row for a branch, if it is tracked."""
        return next((row for row in self.entries if row.branch == branch), None)

    def upsert(self, entry: TrackerEntry) -> TrackerBoard:
        """Replace the branch's row in place or append a new row."""
        if self.entry_for(entry.branch) is None:
            return self.model_copy(update={"entries": (*self.entries, entry)})
        return self.model_copy(
            update={"entries": tuple(entry if row.branch == entry.branch else row for row in self.entries)}
        )

    def adopt(self, entry: TrackerEntry) -> TrackerBoard:
        """Update the adopted row while preserving metadata omitted by open."""
        if current := self.entry_for(entry.branch):
            entry = current.updated_with(
                entry.updated, recipe=entry.recipe, pr=entry.pr, issue=entry.issue, stage=entry.stage
            )
        return self.upsert(entry)

    def remove(self, branch: str) -> TrackerBoard:
        """Drop only the named branch's row."""
        return self.model_copy(update={"entries": tuple(row for row in self.entries if row.branch != branch)})

    def render(self) -> str:
        """Render the table in row order without changing surrounding text."""
        rows = "\n".join([self.HEADER, self.SEPARATOR, *(row.row() for row in self.entries)])
        return f"{self.before}{self.START}\n{rows}\n{self.END}{self.after}"


class TrackerConfig(FrozenModel):
    issue: PositiveInt


def _issue(checkout: Path, variables: Mapping[str, str]) -> int | None:
    path = checkout / ".agents/skills/handoff/tracker.json"
    override = variables.get("HANDOFF_TRACKER_ISSUE", "")
    try:
        if override:
            return TrackerConfig.model_validate({"issue": override}).issue
        if path.exists():
            return TrackerConfig.model_validate_json(path.read_bytes()).issue
    except ValidationError as error:
        raise HandoffError.from_validation("HANDOFF_TRACKER_ISSUE" if override else str(path), error) from error
    except OSError as error:
        raise HandoffError(f"cannot read {path}: {error}") from error
    return None


def sync(github: GitHub, change: Callable[[TrackerBoard], TrackerBoard]) -> dict[str, object]:
    """Edit only changed boards; automatic tracking reports errors after local effects."""
    try:
        number = _issue(github.checkout, github.commands.environment)
        if number is None:
            return {"kind": "disabled"}
        board = TrackerBoard.parse(github.issue_body(number))
        updated = change(board)
        if updated != board:
            github.set_issue_body(number, updated.render())
    except HandoffError as error:
        return {"kind": "failed", "error": str(error)}
    return {"kind": "synced", "issue": number}


def track(
    github: GitHub,
    handle: SavedHandle,
    today: date,
    recipe: Recipe | None,
    pr: int | None,
    issue: int | None,
    stage: Stage | None,
) -> dict[str, object]:
    """Edit an existing row, or require a recipe to start one."""
    if all(value is None for value in (recipe, pr, issue, stage)):
        raise HandoffError("track changes nothing without --recipe, --pr, --issue or --stage")
    branch = handle.branch
    number = _issue(github.checkout, github.commands.environment)
    if number is None:
        return {"branch": branch, "tracker": {"kind": "disabled"}}
    board = TrackerBoard.parse(github.issue_body(number))
    if current := board.entry_for(branch):
        entry = current.updated_with(today, recipe=recipe, pr=pr, issue=issue, stage=stage)
    elif recipe is None:
        raise HandoffError(f"issue #{number} has no row for {branch}; pass --recipe to add it")
    else:
        if pr is None and isinstance(handle, WorktreeHandle) and isinstance(handle.origin, PrOrigin):
            pr = handle.origin.pr
        entry = TrackerEntry.started(branch, recipe, pr, issue, today, stage)
    updated = board.upsert(entry)
    if updated != board:
        github.set_issue_body(number, updated.render())
    return {"branch": branch, "tracker": {"kind": "synced", "issue": number}, "entry": entry.model_dump(mode="json")}
