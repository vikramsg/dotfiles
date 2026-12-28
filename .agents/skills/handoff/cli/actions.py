"""Resolve launch plans and bind saved handoffs to their live capabilities."""

from dataclasses import dataclass
from datetime import date
from functools import partial
from typing import Literal

from pydantic import TypeAdapter

import git_ops as git
import workers
from apps import HerdrApp, HerdrPane, HerdrSplit, RexApp, RexPane, RexSplit
from models import (
    AgyHandle,
    Backend,
    BranchName,
    BranchOrigin,
    Environment,
    ExternalOpenCodeHandle,
    HandoffError,
    HerdrPlacement,
    NativeOpenCodeHandle,
    PrOrigin,
    SavedHandle,
    WorktreeHandle,
)
from review import Reviewer, ReviewRequest, ReviewSession
from services import Commands, GitHub, OpenCode, SessionNotFoundError
from tracker import Recipe, TrackerBoard, TrackerEntry, sync


@dataclass(frozen=True)
class Coordinator:
    backend: Backend
    kind: Literal["opencode", "agy"]
    identity: str

    def fields(self) -> dict[str, object]:
        """Project the existing coordinator-specific check response."""
        return {
            "backend": self.backend,
            **(
                {"session_id": self.identity}
                if self.kind == "opencode"
                else {"coordinator": "agy", "conversation_id": self.identity}
            ),
        }


type Plan = git.NewBranchPlan | git.PrBranchPlan | git.AdoptWorktreePlan
type BoundReviewer = Reviewer[HerdrSplit] | Reviewer[RexSplit]


def _remove_row(branch: BranchName, board: TrackerBoard, _issue: int) -> None:
    board.entries.pop(branch, None)


@dataclass(frozen=True)
class WorktreeOnly:
    handle: WorktreeHandle

    def remove(self, context: Handoff) -> dict[str, object]:
        """Remove the bare worktree after checking its commits."""
        proof = git.verify_removal(context.commands, context.github, context.env, self.handle)
        notes = git.copy_notes(context.commands, context.env, proof)
        git.delete_worktree(context.commands, context.env, proof)
        return context.removed(proof, notes)


@dataclass(frozen=True)
class RunningHandoff:
    handle: NativeOpenCodeHandle | ExternalOpenCodeHandle | AgyHandle
    worker: workers.BoundWorker
    reviewer: BoundReviewer

    def review(self, context: Handoff, request: ReviewRequest, *, resume: bool) -> dict[str, str]:
        """Validate the immutable range before touching the reviewer."""
        context.require_outside(self.handle, "review")
        request.verify(context.commands, self.handle.worktree)
        fallback = context.env.cli_path.parents[4] / "REVIEW.md"
        return self.reviewer.run(self.handle, request, fallback, context.timing.pause, resume=resume)

    def stop(self) -> dict[str, object]:
        """Stop the reviewer, watches and worker while retaining its worktree."""
        self.reviewer.stop(close=True)
        deleted = self.worker.unwatch()
        return {"interrupted": self.worker.stop(), "deleted_watches": deleted}

    def remove(self, context: Handoff) -> dict[str, object]:
        """Stop execution before checking Git; keep the pane until verification succeeds."""
        commands, env, worker = context.commands, context.env, self.worker
        self.reviewer.stop(close=False)
        deleted = worker.unwatch()
        stopped = worker.interrupt()
        proof = git.verify_removal(commands, context.github, env, self.handle)
        kept = worker.keep(env.checkout)
        notes = git.copy_notes(commands, env, proof)
        self.reviewer.close()
        worker.pane.close()
        git.delete_worktree(commands, env, proof)
        cleaned = worker.cleanup()
        directory = env.worker_dir(proof.branch)
        if directory.is_dir():
            directory.rmdir()
        return {**context.removed(proof, notes), "interrupted": stopped, "deleted_watches": deleted, **kept, **cleaned}


@dataclass(frozen=True)
class Handoff:
    env: Environment
    commands: Commands
    github: GitHub
    api: OpenCode
    timing: workers.Timing
    today: date

    def _plan(
        self, raw: str | None, base: str | None, pr: int | None, recipe: Recipe | None, issue: int | None
    ) -> Plan:
        commands, env = self.commands, self.env
        if pr is not None and base is not None:
            raise HandoffError("--base cannot be used with --pr")
        if pr is not None and pr <= 0:
            raise HandoffError("--pr requires a positive PR number")
        selected_recipe = recipe or ("continue-pr" if pr is not None else "new-change")
        if (pr is not None) != (selected_recipe in ("continue-pr", "research-pr")):
            target = "open --pr <n>" if pr is None else "open <branch>, not --pr"
            raise HandoffError(f"{selected_recipe} requires {target}")

        head = self.github.pull_request(pr) if pr is not None else None
        if head and head.fork:
            raise HandoffError(f"PR {pr}'s head is in a fork; this skill does not check out fork heads")
        branch = git.branch_name(commands, head.branch if head else raw or "")
        pr_base = git.branch_name(commands, head.base) if head else None
        origin = (
            PrOrigin(pr=pr)
            if pr is not None
            else BranchOrigin(base=git.branch_name(commands, base) if base is not None else None)
        )
        entry = TrackerEntry.started(branch, selected_recipe, pr, issue, self.today)
        saved = env.load(branch, missing_ok=True)
        if recipe is not None and isinstance(saved, WorktreeHandle):
            match saved.origin, origin:
                case BranchOrigin() as old, BranchOrigin() as new if new.base is None or new == old:
                    start = git.branch_base(commands, env.checkout, old)
                case PrOrigin() as old, PrOrigin() as new if old == new and pr_base is not None:
                    start = git.remote_base(commands, env.checkout, pr_base)
                case _:
                    raise HandoffError(
                        f"{branch} was prepared for a different target; use the original branch and base or PR"
                    )
            return git.AdoptWorktreePlan(
                branch,
                saved.worktree,
                git.adopt_start(commands, branch, saved.worktree, start),
                entry,
                saved.origin,
            )
        if saved is not None:
            raise HandoffError(f"a handoff for {branch} already exists: {env.handle_path(branch)}")
        tree = env.worktree_for(branch)
        if tree.exists():
            raise HandoffError(f"{tree} already exists")
        if isinstance(origin, PrOrigin):
            assert head is not None and pr_base is not None
            return git.plan_pr(commands, env, branch, tree, entry, origin, head.oid, pr_base)
        return git.NewBranchPlan(branch, tree, git.branch_base(commands, env.checkout, origin), entry, origin)

    def _spec(self, coordinator: Coordinator, branch: BranchName, kind: str, model: str | None) -> workers.WorkerSpec:
        if kind == "agy":
            if coordinator.kind != "agy":
                raise HandoffError(
                    "agy workers require an agy coordinator; OpenCode coordinators use --worker opencode"
                )
            return workers.AgySpec.resolve(
                self.commands, self.env.home, coordinator.identity, model, workers.AgyFiles(self.env.worker_dir(branch))
            )
        cls = workers.NativeSpec if coordinator.kind == "opencode" else workers.ExternalSpec
        return cls(self.api, coordinator.identity, workers.checked_model(self.api, model))

    def check(self, override: Backend | None) -> Coordinator:
        """Detect the terminal backend and verify the coordinator without writing state."""
        variables = self.commands.environment
        herdr = bool(variables.get("HC_TERMINAL_ID"))
        rex = variables.get("TERM_PROGRAM") == "rex" and bool(variables.get("REX_BLOCK"))
        if override is None and herdr == rex:
            found = "both Herdr (HC_TERMINAL_ID) and Rex (TERM_PROGRAM=rex, REX_BLOCK)" if herdr else "neither"
            raise HandoffError(f"found {found}; pass --backend herdr or --backend rex")
        backend = override or ("herdr" if herdr else "rex")
        if session := variables.get("OPENCODE_SESSION_ID", ""):
            try:
                self.api.session(session)
            except SessionNotFoundError as error:
                raise HandoffError(f"OPENCODE_SESSION_ID {session} is not a session of this service") from error
            return Coordinator(backend, "opencode", session)
        if conversation := variables.get("ANTIGRAVITY_CONVERSATION_ID", ""):
            return Coordinator(backend, "agy", conversation)
        raise HandoffError("OPENCODE_SESSION_ID and ANTIGRAVITY_CONVERSATION_ID are unset: no coordinator to report to")

    def prepare(
        self,
        raw: str | None,
        base: str | None,
        pr: int | None,
        *,
        recipe: Recipe | None = None,
        issue: int | None = None,
        backend: Backend | None = None,
        kind: str = "opencode",
        model: str | None = None,
        title: str = "",
    ) -> dict[str, object]:
        """Resolve and apply a worktree plan, optionally launching its worker."""
        plan = self._plan(raw, base, pr, recipe, issue)
        created: list[str] = []
        fields: dict[str, object] = {}
        try:
            handle: SavedHandle
            if recipe is None:
                plan.apply(self.commands, self.env, created)
                handle = WorktreeHandle(branch=plan.branch, worktree=plan.worktree, origin=plan.origin)
            else:
                coordinator = self.check(backend)
                spec = self._spec(coordinator, plan.branch, kind, model)
                app = (
                    HerdrApp(self.commands)
                    if coordinator.backend == "herdr"
                    else RexApp(self.commands, self.commands.environment.get("REX_BLOCK") or None)
                )
                plan.apply(self.commands, self.env, created)
                handle, fields = spec.launch(app.open_pane, plan.branch, plan.worktree, title or plan.branch, created)
                created.append(f"pane {handle.placement}")
                fields = {"backend": coordinator.backend, **handle.placement.model_dump(mode="json"), **fields}
            self.env.save(handle)
        except (HandoffError, OSError) as error:
            raise HandoffError(f"{error}. Already created and kept: {'; '.join(created) or 'nothing'}") from error
        return {
            "branch": plan.branch,
            "worktree": str(plan.worktree),
            **plan.start.fields(),
            **fields,
            "tracker": sync(self.github, plan.track),
        }

    def bind(self, handle: SavedHandle) -> RunningHandoff | WorktreeOnly:
        """Pair the saved backend with its split and the saved worker with its operations."""
        if isinstance(handle, WorktreeHandle):
            return WorktreeOnly(handle)
        directory = self.env.worker_dir(handle.branch)
        pane: HerdrPane | RexPane
        reviewer: BoundReviewer
        worker: workers.BoundWorker
        if isinstance(handle.placement, HerdrPlacement):
            pane = HerdrPane(self.commands, handle.placement)
            reviewer = Reviewer(pane, ReviewSession[HerdrSplit], directory / "review.json", self.api, self.commands)
        else:
            pane = RexPane(self.commands, handle.placement)
            reviewer = Reviewer(pane, ReviewSession[RexSplit], directory / "review.json", self.api, self.commands)
        match handle:
            case NativeOpenCodeHandle():
                worker = workers.NativeOpenCode(
                    pane,
                    self.timing,
                    self.api,
                    handle.worker_session_id,
                    handle.coordinator_session_id,
                    workers.Watches(self.api, self.env.handle_path(handle.branch)),
                )
            case ExternalOpenCodeHandle():
                adapter = TypeAdapter[workers.Turn[workers.OpenCodeInput]](workers.Turn[workers.OpenCodeInput])
                turns = workers.TurnStore(directory / "turn.json", adapter)
                worker = workers.ExternalOpenCode(pane, self.timing, self.api, handle.worker_session_id, turns)
            case AgyHandle():
                agy_adapter = TypeAdapter[workers.Turn[workers.AgyInput]](workers.Turn[workers.AgyInput])
                agy_turns = workers.TurnStore(directory / "turn.json", agy_adapter)
                worker = workers.AgyWorker(pane, self.timing, self.env.home, workers.AgyFiles(directory), agy_turns)
        return RunningHandoff(handle, worker, reviewer)

    def require_outside(self, handle: SavedHandle, command: str) -> None:
        """Keep review and removal outside the target worktree."""
        if self.env.is_inside(handle.worktree):
            raise HandoffError(f"{command} {handle.branch} from the coordinator's checkout, outside {handle.worktree}")

    def remove(self, bound: RunningHandoff | WorktreeOnly) -> dict[str, object]:
        """Remove verified Git state and owned resources, keeping notes and sessions."""
        self.require_outside(bound.handle, "remove")
        return bound.remove(self)

    def removed(self, proof: git.VerifiedRemoval, notes: dict[str, object]) -> dict[str, object]:
        """Report the deleted worktree and clear its tracking row."""
        return {
            "worktree": str(proof.worktree),
            "branch_deleted": proof.branch,
            "remote_ref_dropped": bool(proof.stale_ref),
            **notes,
            "tracker": sync(self.github, partial(_remove_row, proof.branch)),
        }
