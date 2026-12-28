"""Immutable handoff identities, external-data parsing and snapshot decisions."""

import argparse
import json
import re
from collections.abc import Mapping
from datetime import date
from pathlib import Path
from typing import Annotated, Any, ClassVar, Literal, final, override
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, PositiveInt, ValidationError, field_validator, model_validator

type Backend = Literal["herdr", "rex"]
type HandoffRecipe = Literal["new-change", "continue-pr", "research-issue", "research-pr"]
type HandoffStage = Literal["design", "implementing", "in-review", "blocked", "research"]
type Outcome = Literal["succeeded", "failed", "interrupted"]
type WorkerStatus = Literal["idle", "running", "queued", "failed", "interrupted", "blocked", "booting", "exited"]
type AgyState = Literal["idle", "working", "tool_use", "reviewing", "error", "initializing", "authenticating"]
type AgyEditorMode = Literal["default", "NORMAL", "INSERT", "VISUAL", "VISUAL LINE"]


class HandoffError(Exception):
    """A refusal or failed command; the message identifies its cause and partial effects."""

    @classmethod
    def from_validation(cls, subject: str, error: ValidationError) -> HandoffError:
        problems = "; ".join(
            f"{'.'.join(str(part) for part in problem['loc']) or 'value'}: {problem['msg']}"
            for problem in error.errors()
        )
        return cls(f"invalid {subject}: {problems}")


class SessionNotFoundError(HandoffError):
    """The OpenCode API has no session with the requested identity."""


class FrozenModel(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class AssistantMessage(FrozenModel):
    id: str
    finish: str | None
    completed: bool
    text: str

    @classmethod
    def from_opencode(cls, raw: dict[str, Any]) -> AssistantMessage:
        match raw:
            case {"id": str(message_id), "time": dict(time), "content": list(content)}:
                pass
            case _:
                raise HandoffError("invalid OpenCode assistant message: expected id, time, and content")
        finish = raw.get("finish")
        if finish is not None and not isinstance(finish, str):
            raise HandoffError("invalid OpenCode assistant message: finish is not a string")
        parts: list[str] = []
        for part in content:
            match part:
                case {"type": "text", "text": str(text)}:
                    parts.append(text)
                case {"type": "text"}:
                    raise HandoffError("OpenCode assistant text is not a string")
                case {"type": str()}:
                    pass
                case _:
                    raise HandoffError("invalid OpenCode assistant message content")
        return cls(id=message_id, finish=finish, completed=time.get("completed") is not None, text="\n".join(parts))


class LivePane(FrozenModel):
    evidence: dict[str, Any]
    kind: Literal["live"] = "live"


class ExitedPane(FrozenModel):
    evidence: dict[str, Any]
    kind: Literal["exited"] = "exited"


type PaneState = Annotated[LivePane | ExitedPane, Field(discriminator="kind")]


class TrackerIssue(FrozenModel):
    """The configured tracking issue; also the schema of `tracker.json`: `{"issue": <n>}`."""

    issue: PositiveInt
    kind: Literal["issue"] = "issue"


class TrackerUnset(FrozenModel):
    kind: Literal["unset"] = "unset"


class TrackerInvalid(FrozenModel):
    """A tracking-issue setting that does not parse; only commands that write the issue report it."""

    error: str
    kind: Literal["invalid"] = "invalid"


type TrackerSetting = Annotated[TrackerIssue | TrackerUnset | TrackerInvalid, Field(discriminator="kind")]


class Environment(FrozenModel):
    checkout: Path
    cwd: Path
    common_dir: Path
    home: Path
    cli_path: Path
    hc_terminal_id: str | None
    term_program: str | None
    rex_block: str | None
    opencode_session_id: str | None
    agy_conversation_id: str | None
    tracker: TrackerSetting = TrackerUnset()

    @classmethod
    def from_values(
        cls,
        checkout: Path,
        common_dir: Path,
        home: Path,
        cli_path: Path,
        variables: Mapping[str, str],
        tracker_file: Path | None = None,
        *,
        cwd: Path | None = None,
    ) -> Environment:
        """`HANDOFF_TRACKER_ISSUE` overrides `tracker_file`, which is read only then; with neither, tracking is unset.

        A setting that cannot be read or parsed becomes `TrackerInvalid` instead of raising, so only the commands that
        write the tracking issue see it.
        """
        override = variables.get("HANDOFF_TRACKER_ISSUE") or None
        try:
            if override is not None:
                tracker: TrackerSetting = TrackerIssue.model_validate({"issue": override})
            elif tracker_file is not None and tracker_file.exists():
                tracker = TrackerIssue.model_validate_json(tracker_file.read_bytes())
            else:
                tracker = TrackerUnset()
        except ValidationError as error:
            source = "HANDOFF_TRACKER_ISSUE" if override is not None else str(tracker_file)
            tracker = TrackerInvalid(error=str(HandoffError.from_validation(source, error)))
        except OSError as error:
            tracker = TrackerInvalid(error=f"cannot read {tracker_file}: {error}")
        return cls(
            tracker=tracker,
            checkout=checkout,
            cwd=checkout if cwd is None else cwd,
            common_dir=common_dir,
            home=home,
            cli_path=cli_path,
            hc_terminal_id=variables.get("HC_TERMINAL_ID") or None,
            term_program=variables.get("TERM_PROGRAM") or None,
            rex_block=variables.get("REX_BLOCK") or None,
            opencode_session_id=variables.get("OPENCODE_SESSION_ID") or None,
            agy_conversation_id=variables.get("ANTIGRAVITY_CONVERSATION_ID") or None,
        )

    def backend(self, flag: Backend | None) -> Backend:
        if flag is not None:
            return flag
        herdr = self.hc_terminal_id is not None
        rex = self.term_program == "rex" and self.rex_block is not None
        if herdr == rex:
            found = "both Herdr (HC_TERMINAL_ID) and Rex (TERM_PROGRAM=rex, REX_BLOCK)" if herdr else "neither"
            raise HandoffError(f"found {found}; pass --backend herdr or --backend rex")
        return "herdr" if herdr else "rex"

    def worktree_for(self, branch: str) -> Path:
        main = self.common_dir.parent if self.common_dir.name == ".git" else self.common_dir
        slug = re.sub(r"[^\w.-]+", "-", branch).strip("-") or "branch"
        return self.home / ".herdr" / "worktrees" / main.name / slug

    def handle_path(self, branch: str) -> Path:
        return self.common_dir / "handoff" / f"{branch}.json"

    def is_inside_worktree(self, worktree: Path) -> bool:
        worktree = worktree.resolve()
        return self.cwd.resolve().is_relative_to(worktree) or self.checkout.resolve().is_relative_to(worktree)

    @property
    def fallback_review_file(self) -> Path | None:
        # The CLI lives at .agents/skills/handoff/cli/handoff.py in its owning checkout.
        parents = self.cli_path.parents
        return parents[4] / "REVIEW.md" if len(parents) > 4 else None


class ChildSession(FrozenModel):
    parent_id: str
    kind: Literal["child"] = "child"

    def creation_payload(self, title: str) -> dict[str, object]:
        return {"title": title, "parentID": self.parent_id}

    def attach_argv(self, session_id: str, model: OpenCodeModel | None) -> list[str]:
        argv = ["opencode-native", "mini", "--session", session_id]
        if model is not None:
            argv.extend(["--model", str(model)])
        return argv


class MainSession(FrozenModel):
    kind: Literal["main"] = "main"

    def creation_payload(self, title: str) -> dict[str, object]:
        return {"title": title}

    def attach_argv(self, session_id: str, model: OpenCodeModel | None) -> list[str]:
        # Full opencode-native has no --model flag; the session model is selected through the API before attachment.
        return ["opencode-native", "--session", session_id]


type OpenCodeSessionTarget = Annotated[ChildSession | MainSession, Field(discriminator="kind")]


class OpenCodeCoordinator(FrozenModel):
    backend: Backend
    session_id: str
    kind: Literal["opencode"] = "opencode"

    def opencode_target(self) -> ChildSession:
        return ChildSession(parent_id=self.session_id)

    def to_json(self) -> dict[str, Any]:
        return {"backend": self.backend, "session_id": self.session_id}


class AgyCoordinator(FrozenModel):
    backend: Backend
    conversation_id: str
    kind: Literal["agy"] = "agy"

    def opencode_target(self) -> MainSession:
        return MainSession()

    def to_json(self) -> dict[str, Any]:
        return {"backend": self.backend, "coordinator": "agy", "conversation_id": self.conversation_id}


type Coordinator = Annotated[OpenCodeCoordinator | AgyCoordinator, Field(discriminator="kind")]


class HerdrPlacement(FrozenModel):
    terminal: str
    space_id: str

    @property
    def backend(self) -> Literal["herdr"]:
        return "herdr"


class RexPlacement(FrozenModel):
    window_id: str
    block_id: str

    @property
    def backend(self) -> Literal["rex"]:
        return "rex"


type Placement = HerdrPlacement | RexPlacement


class HerdrSplit(FrozenModel):
    kind: Literal["herdr"] = "herdr"
    pane_id: str
    terminal: str


class RexSplit(FrozenModel):
    kind: Literal["rex"] = "rex"
    block_id: str


type SplitPane = Annotated[HerdrSplit | RexSplit, Field(discriminator="kind")]


class ReviewSession(FrozenModel):
    session_id: str
    split: SplitPane


class OpenCodeWorkerRef(FrozenModel):
    session_id: str
    kind: Literal["opencode"] = "opencode"

    def to_json(self) -> dict[str, Any]:
        return {"kind": self.kind, "session_id": self.session_id}


class HandoffFiles(FrozenModel):
    handle_path: Path

    @property
    def directory(self) -> Path:
        # Git refs cannot have a dot-prefixed component, so no branch handle can occupy this namespace.
        return self.handle_path.parent / ".workers" / self.handle_path.stem

    @property
    def receipt_path(self) -> Path:
        return self.directory / f"{self.handle_path.stem}.wait.json"

    @property
    def review_path(self) -> Path:
        return self.directory / f"{self.handle_path.stem}.review.json"


class AgyWorkerRef(FrozenModel):
    settings_path: Path
    state_path: Path
    statusline_path: Path
    messages_path: Path
    kind: Literal["agy"] = "agy"

    @classmethod
    def for_handle(cls, path: Path) -> AgyWorkerRef:
        path = HandoffFiles(handle_path=path).directory / path.name
        return cls(
            settings_path=path.with_suffix(".agy-settings.json"),
            state_path=path.with_suffix(".agy-state.json"),
            statusline_path=path.with_suffix(".agy-statusline.sh"),
            messages_path=path.with_name(f"{path.stem}-messages"),
        )

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> AgyWorkerRef:
        if data["kind"] != "agy":
            raise HandoffError("agy worker reference has a different worker kind")
        return cls(
            settings_path=Path(data["settings_path"]),
            state_path=Path(data["state_path"]),
            statusline_path=Path(data["statusline_path"]),
            messages_path=Path(data["messages_path"]),
        )

    def to_json(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "settings_path": str(self.settings_path),
            "state_path": str(self.state_path),
            "statusline_path": str(self.statusline_path),
            "messages_path": str(self.messages_path),
        }


type WorkerRef = Annotated[OpenCodeWorkerRef | AgyWorkerRef, Field(discriminator="kind")]


class NativeWorker(FrozenModel):
    coordinator: OpenCodeCoordinator
    worker: OpenCodeWorkerRef


class ExternalWorker(FrozenModel):
    coordinator: AgyCoordinator
    worker: WorkerRef


class Handle(FrozenModel):
    branch: str
    worktree: Path
    ownership: NativeWorker | ExternalWorker
    placement: Placement

    @property
    def worker(self) -> WorkerRef:
        return self.ownership.worker

    def to_json(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            "branch": self.branch,
            "worktree": str(self.worktree),
            self.placement.backend: self.placement.model_dump(mode="json"),
        }
        match self.ownership:
            case NativeWorker(coordinator=coordinator, worker=worker):
                result.update(worker_session_id=worker.session_id, coordinator_session_id=coordinator.session_id)
            case ExternalWorker(coordinator=coordinator, worker=worker):
                result.update(
                    coordinator={"kind": "agy", "conversation_id": coordinator.conversation_id},
                    worker=worker.to_json(),
                )
        return result

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> Handle:
        placement: Placement = HerdrPlacement(**data["herdr"]) if "herdr" in data else RexPlacement(**data["rex"])
        if "worker_session_id" in data:
            ownership: NativeWorker | ExternalWorker = NativeWorker(
                coordinator=OpenCodeCoordinator(backend=placement.backend, session_id=data["coordinator_session_id"]),
                worker=OpenCodeWorkerRef(session_id=data["worker_session_id"]),
            )
        else:
            coordinator = data["coordinator"]
            if coordinator["kind"] != "agy":
                raise HandoffError(f"unknown coordinator kind {coordinator['kind']!r}")
            ref = data["worker"]
            match ref["kind"]:
                case "opencode":
                    worker: WorkerRef = OpenCodeWorkerRef(session_id=ref["session_id"])
                case "agy":
                    worker = AgyWorkerRef.from_json(ref)
                case _:
                    raise HandoffError(f"unknown worker kind {ref['kind']!r}")
            ownership = ExternalWorker(
                coordinator=AgyCoordinator(backend=placement.backend, conversation_id=coordinator["conversation_id"]),
                worker=worker,
            )
        return cls(branch=data["branch"], worktree=Path(data["worktree"]), ownership=ownership, placement=placement)


class PullRequestTarget(FrozenModel):
    number: PositiveInt
    kind: Literal["pr"] = "pr"


class DefaultBranchStart(FrozenModel):
    kind: Literal["default-branch"] = "default-branch"


class ExplicitBranchStart(FrozenModel):
    branch: str
    kind: Literal["explicit-branch"] = "explicit-branch"


type BranchOrigin = DefaultBranchStart | ExplicitBranchStart


class BranchTarget(FrozenModel):
    branch: str
    origin: BranchOrigin = DefaultBranchStart()


type HandoffTarget = BranchTarget | PullRequestTarget


class PrHead(FrozenModel):
    target: PullRequestTarget
    branch: str
    oid: str
    base: str


class WorktreeHandle(FrozenModel):
    branch: str
    worktree: Path
    origin: Annotated[DefaultBranchStart | ExplicitBranchStart | PullRequestTarget, Field(discriminator="kind")]
    kind: Literal["worktree"] = "worktree"

    def adopt_source(self, requested: BranchOrigin | PrHead) -> BranchOrigin | PrHead:
        match self.origin, requested:
            case ((DefaultBranchStart() | ExplicitBranchStart()) as saved, DefaultBranchStart()):
                return saved
            case (ExplicitBranchStart() as saved, ExplicitBranchStart() as explicit) if saved == explicit:
                return explicit
            case (PullRequestTarget() as saved, PrHead(target=target) as head) if saved == target:
                return head
            case _:
                raise HandoffError(
                    f"{self.branch} was prepared for a different target; use the original branch and base or PR"
                )

    def to_json(self) -> dict[str, Any]:
        return self.model_dump(mode="json")


type SavedHandle = WorktreeHandle | Handle


class BranchStart(FrozenModel):
    """Where a handoff's branch starts, and the base its review is measured against.

    `start_sha` is the commit the worker starts from; `merge_base` is its common ancestor with the base tip.
    On a new branch, both are the base tip.
    """

    source: str
    start_sha: str
    base_branch: str
    base_sha: str
    merge_base: str

    def to_json(self) -> dict[str, Any]:
        return {
            "from": f"{self.source} {self.start_sha}",
            "start_sha": self.start_sha,
            "base": {"branch": self.base_branch, "sha": self.base_sha},
            "review": {"merge_base": self.merge_base},
        }


class ReviewRange(FrozenModel):
    merge_base: str = Field(pattern=r"^[0-9a-f]{40}$")
    head: str = Field(pattern=r"^[0-9a-f]{40}$")

    @classmethod
    def from_cli(cls, value: str) -> ReviewRange:
        base, _, head = value.partition("..")
        try:
            return cls(merge_base=base, head=head)
        except ValidationError:
            raise HandoffError(
                "--range requires two full 40-character commit SHAs: "
                "<git merge-base <base-ref> HEAD>..<git rev-parse HEAD>"
            ) from None

    @model_validator(mode="after")
    def _nonempty(self) -> ReviewRange:
        if self.merge_base == self.head:
            raise ValueError("the two commits must differ")
        return self

    @override
    def __str__(self) -> str:
        return f"{self.merge_base}..{self.head}"


class Verification(FrozenModel):
    command: str = Field(pattern=r"\S")
    result: str = Field(pattern=r"\S")


class ReviewRequest(FrozenModel):
    commits: ReviewRange
    verifications: tuple[Verification, ...]

    @classmethod
    def from_cli(cls, raw_range: str, verifications: list[list[str]]) -> ReviewRequest:
        commits = ReviewRange.from_cli(raw_range)
        try:
            return cls(
                commits=commits,
                verifications=tuple(Verification(command=command, result=result) for command, result in verifications),
            )
        except ValidationError:
            raise HandoffError("--verification requires a non-blank command and result") from None

    def prompt(self, worktree: Path, review_file: Path | None) -> str:
        checks = "\n".join(f"- `{check.command}` → {check.result}" for check in self.verifications) or "- None"
        guidance = f"Read `{review_file}` and base your review on it.\n\n" if review_file is not None else ""
        return (
            f"Review `{self.commits}` in {worktree} (run git there).\n\n"
            f"{guidance}"
            f"Verifications already run (do not repeat):\n{checks}"
        )


class TrackerEntry(FrozenModel):
    """One active handoff's row in the tracking issue; it holds only public repository metadata."""

    branch: str
    recipe: HandoffRecipe
    pr: PositiveInt | None
    issue: PositiveInt | None
    stage: HandoffStage
    updated: date

    @field_validator("branch")
    @classmethod
    def _renders_as_code(cls, branch: str) -> str:
        # Git allows these characters in branch names, but they would end the code span, the table cell or the row.
        if not re.fullmatch(r"[^\s|`<>\x00-\x1f\x7f-\x9f]+", branch):
            raise ValueError("must not be empty or contain whitespace, control characters, |, `, < or >")
        return branch

    @staticmethod
    def works_on_pr(recipe: HandoffRecipe) -> bool:
        """Whether the recipe opens an existing PR's head rather than a new branch."""
        return recipe in ("continue-pr", "research-pr")

    @model_validator(mode="after")
    def _pr_matches_recipe(self) -> TrackerEntry:
        if self.works_on_pr(self.recipe) and self.pr is None:
            raise ValueError(f"{self.recipe} needs a PR")
        if self.recipe == "research-issue" and self.pr is not None:
            raise ValueError("research-issue has no PR")
        return self

    @classmethod
    def started(
        cls,
        branch: str,
        recipe: HandoffRecipe,
        pr: int | None,
        issue: int | None,
        stage: HandoffStage | None,
        today: date,
    ) -> TrackerEntry:
        """A new row; without a stage, research recipes start in `research` and change recipes in `design`."""
        initial: HandoffStage = "research" if recipe in ("research-issue", "research-pr") else "design"
        return cls._validated(
            {"branch": branch, "recipe": recipe, "pr": pr, "issue": issue, "stage": stage or initial, "updated": today}
        )

    @classmethod
    def from_row(cls, line: str) -> TrackerEntry:
        cells = [cell.strip() for cell in line.strip().split("|")]
        if len(cells) != 8 or cells[0] or cells[-1]:
            raise HandoffError(f"unreadable tracker row: {line.strip()}")
        branch, recipe, pr, issue, stage, updated = cells[1:-1]
        if not re.fullmatch(r"`[^`]+`", branch) or any(ref and not re.fullmatch(r"#\d+", ref) for ref in (pr, issue)):
            raise HandoffError(f"unreadable tracker row: {line.strip()}")
        return cls._validated(
            {
                "branch": branch[1:-1],
                "recipe": recipe,
                "pr": pr[1:] or None,
                "issue": issue[1:] or None,
                "stage": stage,
                "updated": updated,
            }
        )

    @classmethod
    def _validated(cls, fields: dict[str, object]) -> TrackerEntry:
        try:
            return cls.model_validate(fields)
        except ValidationError as error:
            raise HandoffError.from_validation(f"tracker row for {fields['branch']}", error) from None

    def updated_with(
        self,
        recipe: HandoffRecipe | None,
        pr: int | None,
        issue: int | None,
        stage: HandoffStage | None,
        today: date,
    ) -> TrackerEntry:
        """This row with each given field replaced, the others kept, and `updated` set to `today`."""
        return self._validated(
            {
                "branch": self.branch,
                "recipe": recipe if recipe is not None else self.recipe,
                "pr": pr if pr is not None else self.pr,
                "issue": issue if issue is not None else self.issue,
                "stage": stage if stage is not None else self.stage,
                "updated": today,
            }
        )

    def to_row(self) -> str:
        pr = f"#{self.pr}" if self.pr is not None else ""
        issue = f"#{self.issue}" if self.issue is not None else ""
        cells = [f"`{self.branch}`", self.recipe, pr, issue, self.stage, self.updated.isoformat()]
        return f"| {' | '.join(cells)} |"


class TrackerBoard(FrozenModel):
    """The tracking issue's body: the active-handoff table between the markers and the text around it, verbatim."""

    START: ClassVar[str] = "<!-- handoff-tracker:start -->"
    END: ClassVar[str] = "<!-- handoff-tracker:end -->"
    HEADER: ClassVar[str] = "| Branch | Recipe | PR | Issue | Stage | Updated |"
    SEPARATOR: ClassVar[str] = "| --- | --- | --- | --- | --- | --- |"

    before: str
    entries: tuple[TrackerEntry, ...]
    after: str

    @model_validator(mode="after")
    def _one_row_per_branch(self) -> TrackerBoard:
        branches = [entry.branch for entry in self.entries]
        if len(branches) != len(set(branches)):
            raise ValueError("a branch has more than one row")
        return self

    @classmethod
    def from_issue_body(cls, body: str) -> TrackerBoard:
        """Parse the table; a body without markers gets the table appended. Refuse anything else unchanged."""
        starts, ends = body.count(cls.START), body.count(cls.END)
        if starts == ends == 0:
            text = body.rstrip()
            return cls(before=f"{text}\n\n" if text else "", entries=(), after="\n")
        start, end = body.find(cls.START), body.find(cls.END)
        if starts != 1 or ends != 1 or end < start:
            raise HandoffError(f"the tracking issue needs one {cls.START} before one {cls.END}; fix its body by hand")
        lines = [line.strip() for line in body[start + len(cls.START) : end].splitlines() if line.strip()]
        if lines and lines[:2] != [cls.HEADER, cls.SEPARATOR]:
            raise HandoffError(f"the tracking issue's table does not start with {cls.HEADER}; fix its body by hand")
        entries = tuple(TrackerEntry.from_row(line) for line in lines[2:])
        try:
            return cls(before=body[:start], entries=entries, after=body[end + len(cls.END) :])
        except ValidationError as error:
            raise HandoffError.from_validation("tracking issue table", error) from None

    def entry_for(self, branch: str) -> TrackerEntry | None:
        return next((entry for entry in self.entries if entry.branch == branch), None)

    def upsert(self, entry: TrackerEntry) -> TrackerBoard:
        """Replace the branch's row in place, or append it."""
        if self.entry_for(entry.branch) is None:
            entries = (*self.entries, entry)
        else:
            entries = tuple(entry if row.branch == entry.branch else row for row in self.entries)
        return self.model_copy(update={"entries": entries})

    def remove(self, branch: str) -> TrackerBoard:
        return self.model_copy(update={"entries": tuple(row for row in self.entries if row.branch != branch)})

    def render(self) -> str:
        rows = "\n".join([self.HEADER, self.SEPARATOR, *(entry.to_row() for entry in self.entries)])
        return f"{self.before}{self.START}\n{rows}\n{self.END}{self.after}"


class TrackerSynced(FrozenModel):
    issue: int
    kind: Literal["synced"] = "synced"


class TrackerDisabled(FrozenModel):
    """No tracking issue is configured."""

    kind: Literal["disabled"] = "disabled"


class TrackerFailed(FrozenModel):
    """The tracking-issue setting is invalid, or reading or writing the issue failed; other effects stand."""

    error: str
    kind: Literal["failed"] = "failed"


type TrackerSync = Annotated[TrackerSynced | TrackerDisabled | TrackerFailed, Field(discriminator="kind")]


class OpenCodeModel(FrozenModel):
    provider_id: str
    model_id: str
    variant: str | None
    kind: Literal["opencode"] = "opencode"

    @classmethod
    def from_cli(cls, value: str) -> OpenCodeModel:
        match = re.fullmatch(r"([^/#]+)/([^#]+)(?:#([^#]+))?", value)
        if match is None:
            raise argparse.ArgumentTypeError("expected provider/model[#variant]")
        return cls(provider_id=match[1], model_id=match[2], variant=match[3])

    def missing_from(self, models: list[dict[str, Any]]) -> str | None:
        found = [m for m in models if m["providerID"] == self.provider_id and m["id"] == self.model_id]
        if not found:
            return f"OpenCode offers no model {self.provider_id}/{self.model_id}"
        variants = [variant["id"] for variant in found[0].get("variants") or []]
        if self.variant is not None and self.variant not in variants:
            return f"{self.provider_id}/{self.model_id} has no variant {self.variant}; it has {variants}"
        return None

    def to_ref(self) -> dict[str, str]:
        result = {"providerID": self.provider_id, "id": self.model_id}
        if self.variant is not None:
            result["variant"] = self.variant
        return result

    @override
    def __str__(self) -> str:
        variant = f"#{self.variant}" if self.variant is not None else ""
        return f"{self.provider_id}/{self.model_id}{variant}"


class AgyModel(FrozenModel):
    id: str
    kind: Literal["agy"] = "agy"

    @classmethod
    def from_inventory(cls, requested: str, output: str) -> AgyModel:
        ids = [line.split()[0] for line in output.splitlines() if line.strip()]
        if requested not in ids:
            raise HandoffError(f"agy offers no model {requested}; use an exact ID from `agy models`")
        return cls(id=requested)


type WorkerModel = Annotated[OpenCodeModel | AgyModel, Field(discriminator="kind")]


class SessionState(FrozenModel):
    session_id: str
    title: str
    running: bool
    outcome: Outcome | None
    time: dict[str, Any]
    permissions: list[dict[str, Any]]
    forms: list[dict[str, Any]]
    inbox: list[str]

    @classmethod
    def from_api(
        cls,
        session: dict[str, Any],
        active: dict[str, Any],
        permissions: list[dict[str, Any]],
        forms: list[dict[str, Any]],
        inbox: list[dict[str, Any]],
    ) -> SessionState:
        outcome = session.get("outcome")
        if outcome not in (None, "succeeded", "failed", "interrupted"):
            raise HandoffError(f"OpenCode reported an unknown session outcome {outcome!r}")
        return cls(
            session_id=session["id"],
            title=session.get("title", ""),
            running=session["id"] in active,
            outcome=outcome,
            time=session["time"],
            permissions=permissions,
            forms=forms,
            inbox=[message["id"] for message in inbox],
        )

    def request_ids(self) -> list[str]:
        return sorted(request["id"] for request in self.permissions + self.forms)

    def status(self) -> WorkerStatus:
        if self.permissions or self.forms:
            return "blocked"
        if self.running:
            return "running"
        if self.inbox:
            return "queued"
        match self.outcome:
            case "failed" | "interrupted":
                return self.outcome
        return "idle"

    def completed_outcome_since(self, idle: int | float) -> Outcome | None:
        completed = self.time.get("idle", 0)
        if completed > idle and completed >= self.time.get("busy", 0):
            return self.outcome
        return None

    def pending_json(self) -> dict[str, Any]:
        return {
            "session_id": self.session_id,
            "title": self.title,
            "status": self.status(),
            "permissions": self.permissions,
            "forms": self.forms,
        }


class PermissionOnce(FrozenModel):
    """Allow a pending permission request this time.

    OpenCode's `always` is left out: it saves a rule that outlives the handoff. OpenCode passes a message on only with a
    rejection, so this reply has none.
    """

    decision: Literal["once"] = "once"


class PermissionReject(FrozenModel):
    message: str | None
    decision: Literal["reject"] = "reject"


type PermissionReply = PermissionOnce | PermissionReject


class FormSubmit(FrozenModel):
    """Field values by key for a pending form; OpenCode validates them against the form's fields."""

    answer: dict[str, Any]

    @classmethod
    def from_text(cls, text: str) -> FormSubmit:
        try:
            answer = json.loads(text)
        except ValueError as error:
            raise HandoffError(f"form answer on stdin is not JSON: {error}") from error
        if not isinstance(answer, dict):
            raise HandoffError("form answer on stdin must be a JSON object of field values by key")
        return cls(answer=answer)


class FormCancel(FrozenModel):
    message: str | None


type RequestReply = PermissionReply | FormSubmit | FormCancel


class WatchStep(FrozenModel):
    keep: str
    message: str | None


class OpenCodeSnapshot(FrozenModel):
    worker: SessionState
    subagents: list[SessionState]
    kind: Literal["opencode"] = "opencode"

    def status(self) -> WorkerStatus:
        if any(subagent.request_ids() for subagent in self.subagents):
            return "blocked"
        return self.worker.status()

    def quiescent(self) -> bool:
        if self.status() in ("running", "queued", "blocked"):
            return False
        idle = self.worker.time.get("idle", 0)
        return all(
            not child.running
            and not child.inbox
            and child.time.get("idle", 0) >= child.time.get("busy", 0)
            and idle >= child.time.get("idle", 0)
            for child in self.subagents
        )

    def watch_step(self, branch: str, previous: str | None) -> WatchStep:
        waiting = [session for session in (self.worker, *self.subagents) if session.request_ids()]
        if waiting:
            names = ", ".join(
                "the worker" if session is self.worker else f"its subagent {session.session_id} ({session.title})"
                for session in waiting
            )
            blocked = " ".join(["blocked", *(i for session in waiting for i in session.request_ids())])
            text = f"HANDOFF {branch} watch: {names} waits for an answer. `diagnose {branch}` shows what it asks."
            return WatchStep(keep=blocked, message=text if previous != blocked else None)
        if self.worker.inbox and not self.worker.running:
            seen = " ".join(["queued", *self.worker.inbox])
            reported = " ".join(["queued-reported", *self.worker.inbox])
            if previous == seen:
                text = (
                    f"HANDOFF {branch} watch: the worker is queued: messages have waited in its inbox since the last "
                    "check and it is not running."
                )
                return WatchStep(keep=reported, message=text)
            return WatchStep(keep=reported if previous == reported else seen, message=None)
        return WatchStep(keep="clear", message=None)

    def to_json(self) -> dict[str, Any]:
        state = self.worker
        return {
            "status": self.status(),
            "outcome": state.outcome,
            "time": state.time,
            "permissions": state.permissions,
            "forms": state.forms,
            "inbox": len(state.inbox),
            "subagents": [child.pending_json() for child in self.subagents],
            "export_command": f"opencode session export {state.session_id} --sanitize",
        }


class AgySubagent(FrozenModel):
    data: dict[str, Any]
    confirmation_pending: bool
    lifecycle: Literal["running", "completed", "unknown"]

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> AgySubagent:
        status = data.get("status")
        if status is None:
            lifecycle: Literal["running", "completed", "unknown"] = "unknown"
        elif status in ("running", "completed"):
            lifecycle = status
        else:
            raise HandoffError(f"agy subagent has an unknown status {status!r}")
        return cls(
            data=data,
            confirmation_pending=data.get("tool_confirmation_pending") is True
            or data.get("agent_state") == "reviewing",
            lifecycle=lifecycle,
        )


class AgyStatusSnapshot(FrozenModel):
    agent_state: AgyState
    tool_confirmation_pending: bool
    pending_input_count: int
    task_count: int
    editor_mode: AgyEditorMode
    subagents: list[AgySubagent]

    @classmethod
    def from_json(cls, data: dict[str, Any], home: Path) -> AgyLiveSnapshot | AgyStartupSnapshot:
        state = data["agent_state"]
        if state not in ("idle", "working", "tool_use", "reviewing", "error", "initializing", "authenticating"):
            raise HandoffError(f"agy reported an unknown agent_state {state!r}")
        conversation_id = data["conversation_id"]
        if not isinstance(conversation_id, str) or "/" in conversation_id:
            raise HandoffError("agy state has an invalid conversation_id")
        raw_path = data.get("transcript_path")
        if raw_path is not None and not isinstance(raw_path, str):
            raise HandoffError("agy state transcript_path must be a string or null")
        if raw_path is None or raw_path == "":
            path = None
        elif raw_path.startswith("~/"):
            path = home / raw_path[2:]
        else:
            path = Path(raw_path)
        pending = data.get("tool_confirmation_pending", False)
        if not isinstance(pending, bool):
            raise HandoffError("agy state tool_confirmation_pending must be a boolean")
        pending_input_count = data.get("pending_input_count", 0)
        if not isinstance(pending_input_count, int) or isinstance(pending_input_count, bool) or pending_input_count < 0:
            raise HandoffError("agy state pending_input_count must be a nonnegative integer")
        task_count = data.get("task_count", 0)
        if not isinstance(task_count, int) or isinstance(task_count, bool) or task_count < 0:
            raise HandoffError("agy state task_count must be a nonnegative integer")
        if "vim" not in data:
            editor_mode: AgyEditorMode = "default"
        else:
            vim = data["vim"]
            if not isinstance(vim, dict) or vim.get("mode") not in ("NORMAL", "INSERT", "VISUAL", "VISUAL LINE"):
                raise HandoffError("agy state vim must contain a supported editor mode")
            editor_mode = vim["mode"]
        subagents = data.get("subagents", [])
        if not isinstance(subagents, list) or not all(isinstance(child, dict) for child in subagents):
            raise HandoffError("agy state subagents must be an array of objects")
        children = [AgySubagent.from_json(child) for child in subagents]
        if conversation_id == "":
            return AgyStartupSnapshot(
                agent_state=state,
                tool_confirmation_pending=pending,
                pending_input_count=pending_input_count,
                task_count=task_count,
                editor_mode=editor_mode,
                subagents=children,
            )
        return AgyLiveSnapshot(
            agent_state=state,
            tool_confirmation_pending=pending,
            pending_input_count=pending_input_count,
            task_count=task_count,
            editor_mode=editor_mode,
            subagents=children,
            conversation_id=conversation_id,
            transcript_path=path,
        )

    def background_pending(self) -> bool:
        return self.task_count > 0 or any(child.lifecycle != "completed" for child in self.subagents)

    def status(self) -> WorkerStatus:
        if (
            self.tool_confirmation_pending
            or self.agent_state == "reviewing"
            or any(child.confirmation_pending for child in self.subagents)
        ):
            return "blocked"
        match self.agent_state:
            case "idle":
                if self.background_pending():
                    return "running"
                return "queued" if self.pending_input_count else "idle"
            case "initializing" | "authenticating":
                return "booting"
            case "error":
                return "failed"
            case _:
                return "running"

    def to_json(self) -> dict[str, Any]:
        return {
            "status": self.status(),
            "agent_state": self.agent_state,
            "tool_confirmation_pending": self.tool_confirmation_pending,
            "pending_input_count": self.pending_input_count,
            "task_count": self.task_count,
            "editor_mode": self.editor_mode,
            "subagents": [child.data for child in self.subagents],
        }


@final
class AgyLiveSnapshot(AgyStatusSnapshot):
    conversation_id: str
    transcript_path: Path | None
    kind: Literal["agy-live"] = "agy-live"

    @override
    def to_json(self) -> dict[str, Any]:
        return {**super().to_json(), "conversation_id": self.conversation_id}


@final
class AgyStartupSnapshot(AgyStatusSnapshot):
    kind: Literal["agy-startup"] = "agy-startup"


@final
class AgyBootingSnapshot(FrozenModel):
    kind: Literal["agy-booting"] = "agy-booting"

    def status(self) -> WorkerStatus:
        return "booting"

    def to_json(self) -> dict[str, Any]:
        return {"status": self.status()}


@final
class AgyExitedSnapshot(FrozenModel):
    exit_evidence: dict[str, Any]
    kind: Literal["agy-exited"] = "agy-exited"

    def status(self) -> WorkerStatus:
        return "exited"

    def to_json(self) -> dict[str, Any]:
        return {"status": self.status(), "exit": self.exit_evidence}


class OpenCodeReceipt(FrozenModel):
    message_id: str
    idle: int | float
    result_path: Path
    kind: Literal["opencode"] = "opencode"

    def to_json(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "message_id": self.message_id,
            "idle": self.idle,
            "result_path": str(self.result_path),
        }

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> OpenCodeReceipt:
        return cls(message_id=data["message_id"], idle=data["idle"], result_path=Path(data["result_path"]))


class AgyMessage(FrozenModel):
    path: Path
    id: UUID

    @property
    def stopping_path(self) -> Path:
        return self.path.with_name(f"{self.path.stem}.{self.id}.stopping.json")

    @property
    def activity_path(self) -> Path:
        return self.path.with_name(f"{self.path.stem}.{self.id}.active.json")

    @property
    def binding_path(self) -> Path:
        return self.path.with_name(f"{self.path.stem}.{self.id}.binding.json")

    @property
    def result_path(self) -> Path:
        return self.path.with_name(f"{self.path.stem}.{self.id}.result.json")

    def to_json(self) -> dict[str, Any]:
        return {"message_path": str(self.path), "handoff_message_id": str(self.id)}

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> AgyMessage:
        raw_id = data["handoff_message_id"]
        if not isinstance(raw_id, str):
            raise HandoffError("handoff message ID must be a UUID string")
        return cls(path=Path(data["message_path"]), id=UUID(raw_id))


class AgyReceipt(FrozenModel):
    conversation_id: str
    step_index: int
    message: AgyMessage
    kind: Literal["agy"] = "agy"

    def matches_snapshot(self, snapshot: AgyStatusSnapshot) -> bool:
        return isinstance(snapshot, AgyLiveSnapshot) and self.conversation_id == snapshot.conversation_id

    def to_json(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "conversation_id": self.conversation_id,
            "step_index": self.step_index,
            **self.message.to_json(),
        }


class AgyInitialReceipt(FrozenModel):
    """The first submitted input starts the conversation; its identity is not known yet."""

    message: AgyMessage
    kind: Literal["agy-initial"] = "agy-initial"

    def to_json(self) -> dict[str, Any]:
        return {"kind": self.kind, **self.message.to_json()}


class AgyActiveReceipt(FrozenModel):
    message: AgyMessage
    evidence: dict[str, Any]
    kind: Literal["agy-active"] = "agy-active"

    def to_json(self) -> dict[str, Any]:
        return {"kind": self.kind, **self.message.to_json(), "evidence": self.evidence}

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> AgyActiveReceipt:
        return cls(message=AgyMessage.from_json(data), evidence=data["evidence"])


class AgyStoppingReceipt(FrozenModel):
    message: AgyMessage
    evidence: dict[str, Any]
    kind: Literal["agy-stopping"] = "agy-stopping"

    def to_json(self) -> dict[str, Any]:
        return {"kind": self.kind, **self.message.to_json(), "evidence": self.evidence}

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> AgyStoppingReceipt:
        return cls(message=AgyMessage.from_json(data), evidence=data["evidence"])


type WaitReceipt = Annotated[
    OpenCodeReceipt
    | OpenCodeResolvedReceipt
    | AgyReceipt
    | AgyInitialReceipt
    | AgyActiveReceipt
    | AgyStoppingReceipt
    | AgyResolvedReceipt,
    Field(discriminator="kind"),
]


class AgyTranscript(FrozenModel):
    path: Path
    watermark: int
    reports: list[tuple[int, str]]

    @classmethod
    def from_text(cls, path: Path, text: str) -> AgyTranscript:
        watermark = -1
        reports = []
        for line in text.splitlines():
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                # agy can still be appending the final JSONL row.
                if line == text.splitlines()[-1] and not text.endswith("\n"):
                    break
                raise HandoffError(f"invalid transcript JSON in {path}") from None
            if not isinstance(row, dict):
                raise HandoffError(f"transcript row is not an object in {path}")
            step = row.get("step_index")
            if not isinstance(step, int) or isinstance(step, bool):
                raise HandoffError(f"invalid step_index in {path}")
            watermark = max(watermark, step)
            if (
                row.get("source") == "MODEL"
                and row.get("type") == "PLANNER_RESPONSE"
                and row.get("status") == "DONE"
                and row.get("content")
                and not row.get("tool_calls")
            ):
                content = row["content"]
                if not isinstance(content, str):
                    raise HandoffError(f"invalid planner content in {path}")
                reports.append((step, content))
        return cls(path=path, watermark=watermark, reports=reports)

    def report_after(self, watermark: int) -> str | None:
        return next((content for step, content in reversed(self.reports) if step > watermark), None)


class CompletedWait[R: WorkerRef](FrozenModel):
    worker: R
    report: str | None
    evidence: dict[str, Any]
    kind: Literal["completed"] = "completed"

    def to_json(self) -> dict[str, Any]:
        return {"kind": self.kind, "worker": self.worker.to_json(), "report": self.report, **self.evidence}


class BlockedWait[R: WorkerRef](FrozenModel):
    worker: R
    evidence: dict[str, Any]
    kind: Literal["blocked"] = "blocked"

    def to_json(self) -> dict[str, Any]:
        return {"kind": self.kind, "worker": self.worker.to_json(), **self.evidence}


class FailedWait[R: WorkerRef](FrozenModel):
    worker: R
    error: str
    evidence: dict[str, Any]
    kind: Literal["failed"] = "failed"

    def to_json(self) -> dict[str, Any]:
        return {"kind": self.kind, "worker": self.worker.to_json(), "error": self.error, **self.evidence}


class ExitedWait[R: WorkerRef](FrozenModel):
    worker: R
    evidence: dict[str, Any]
    kind: Literal["exited"] = "exited"

    def to_json(self) -> dict[str, Any]:
        return {"kind": self.kind, "worker": self.worker.to_json(), **self.evidence}


type WaitResult[R: WorkerRef] = Annotated[
    CompletedWait[R] | BlockedWait[R] | FailedWait[R] | ExitedWait[R], Field(discriminator="kind")
]
type OpenCodeTerminalResult = Annotated[
    CompletedWait[OpenCodeWorkerRef] | FailedWait[OpenCodeWorkerRef] | ExitedWait[OpenCodeWorkerRef],
    Field(discriminator="kind"),
]
type AgyTerminalResult = Annotated[
    CompletedWait[AgyWorkerRef] | FailedWait[AgyWorkerRef] | ExitedWait[AgyWorkerRef], Field(discriminator="kind")
]


class OpenCodeResolvedReceipt(FrozenModel):
    turn: OpenCodeReceipt
    result: OpenCodeTerminalResult
    kind: Literal["opencode-resolved"] = "opencode-resolved"

    def to_json(self) -> dict[str, Any]:
        return {"kind": self.kind, "turn": self.turn.to_json(), "result": self.result.to_json()}

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> OpenCodeResolvedReceipt:
        turn = OpenCodeReceipt.from_json(data["turn"])
        result = data["result"]
        if result["worker"]["kind"] != "opencode":
            raise HandoffError("resolved OpenCode receipt has a different worker kind")
        worker = OpenCodeWorkerRef(session_id=result["worker"]["session_id"])
        evidence = {key: value for key, value in result.items() if key not in ("kind", "worker", "report", "error")}
        match result["kind"]:
            case "completed":
                terminal: OpenCodeTerminalResult = CompletedWait(
                    worker=worker, report=result["report"], evidence=evidence
                )
            case "failed":
                terminal = FailedWait(worker=worker, error=result["error"], evidence=evidence)
            case "exited":
                terminal = ExitedWait(worker=worker, evidence=evidence)
            case _:
                raise HandoffError("an unresolved OpenCode result cannot settle a receipt")
        return cls(turn=turn, result=terminal)


class AgyResolvedReceipt(FrozenModel):
    turn: AgyReceipt | AgyInitialReceipt
    result: AgyTerminalResult
    kind: Literal["agy-resolved"] = "agy-resolved"

    def to_json(self) -> dict[str, Any]:
        return {"kind": self.kind, "turn": self.turn.to_json(), "result": self.result.to_json()}

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> AgyResolvedReceipt:
        turn = data["turn"]
        match turn["kind"]:
            case "agy":
                pending: AgyReceipt | AgyInitialReceipt = AgyReceipt(
                    conversation_id=turn["conversation_id"],
                    step_index=turn["step_index"],
                    message=AgyMessage.from_json(turn),
                )
            case "agy-initial":
                pending = AgyInitialReceipt(message=AgyMessage.from_json(turn))
            case _:
                raise HandoffError("resolved agy receipt has an invalid pending turn")
        result = data["result"]
        worker = AgyWorkerRef.from_json(result["worker"])
        evidence = {key: value for key, value in result.items() if key not in ("kind", "worker", "report", "error")}
        match result["kind"]:
            case "completed":
                terminal: AgyTerminalResult = CompletedWait(worker=worker, report=result["report"], evidence=evidence)
            case "failed":
                terminal = FailedWait(worker=worker, error=result["error"], evidence=evidence)
            case "exited":
                terminal = ExitedWait(worker=worker, evidence=evidence)
            case _:
                raise HandoffError("an unresolved agy result cannot settle a receipt")
        return cls(turn=pending, result=terminal)


class CopiedNotes(FrozenModel):
    copied: list[Path]
    identical: list[Path]
    renamed: dict[Path, Path]
