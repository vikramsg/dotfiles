"""Resolve launch plans and bind saved handoffs to their live capabilities."""

from dataclasses import dataclass
from datetime import date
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


type BoundReviewer = Reviewer[HerdrSplit] | Reviewer[RexSplit]


@dataclass(frozen=True)
class PrHead:
    origin: PrOrigin
    base: BranchName
    oid: str


@dataclass(frozen=True)
class Target:
    branch: BranchName
    source: BranchOrigin | PrHead

    @property
    def origin(self) -> BranchOrigin | PrOrigin:
        """Keep the target selection needed to adopt a bare worktree."""
        return self.source.origin if isinstance(self.source, PrHead) else self.source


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
        parents = context.env.cli_path.parents
        fallback = parents[4] / "REVIEW.md" if len(parents) > 4 else None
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

    def _target(self, raw: str | None, base: str | None, pr: int | None) -> Target:
        if pr is None:
            branch = git.branch_name(self.commands, raw or "")
            return Target(branch, BranchOrigin(base=git.branch_name(self.commands, base) if base is not None else None))
        if base is not None:
            raise HandoffError("--base cannot be used with --pr")
        if pr <= 0:
            raise HandoffError("--pr requires a positive PR number")
        head = self.github.pull_request(pr)
        if head.fork:
            raise HandoffError(f"PR {pr}'s head is in a fork; this skill does not check out fork heads")
        branch = git.branch_name(self.commands, head.branch)
        return Target(branch, PrHead(PrOrigin(pr=pr), git.branch_name(self.commands, head.base), head.oid))

    def _new_plan(self, target: Target) -> git.NewBranchPlan | git.PrBranchPlan:
        commands, env = self.commands, self.env
        branch, source = target.branch, target.source
        tree = env.worktree_for(branch)
        if tree.exists():
            raise HandoffError(f"{tree} already exists")
        if isinstance(source, PrHead):
            return git.plan_pr(commands, env, branch, tree, source.oid, source.base)
        return git.NewBranchPlan(branch, tree, git.branch_base(commands, env.checkout, source))

    def _adopt_plan(self, target: Target, saved: WorktreeHandle) -> git.AdoptWorktreePlan:
        commands, checkout = self.commands, self.env.checkout
        match saved.origin, target.source:
            case BranchOrigin() as old, BranchOrigin() as new if new.base is None or new == old:
                base = git.branch_base(commands, checkout, old)
            case PrOrigin() as old, PrHead() as head if old == head.origin:
                base = git.remote_base(commands, checkout, head.base)
            case _:
                raise HandoffError(
                    f"{saved.branch} was prepared for a different target; use the original branch and base or PR"
                )
        return git.AdoptWorktreePlan(
            saved.branch, saved.worktree, git.adopt_start(commands, saved.branch, saved.worktree, base)
        )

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

    def open_worktree(self, raw: str | None, base: str | None, pr: int | None) -> dict[str, object]:
        """Create and track a worktree without a coordinator or worker."""
        target = self._target(raw, base, pr)
        branch = target.branch
        entry = TrackerEntry.started(branch, "continue-pr" if pr is not None else "new-change", pr, None, self.today)
        if self.env.load(branch, missing_ok=True) is not None:
            raise HandoffError(f"a handoff for {branch} already exists: {self.env.handle_path(branch)}")
        plan = self._new_plan(target)
        created: list[str] = []
        try:
            plan.apply(self.commands, self.env, created)
            self.env.save(WorktreeHandle(branch=branch, worktree=plan.worktree, origin=target.origin))
        except (HandoffError, OSError) as error:
            raise HandoffError(f"{error}. Already created and kept: {'; '.join(created) or 'nothing'}") from error
        return {
            "branch": branch,
            "worktree": str(plan.worktree),
            **plan.start.fields(),
            "tracker": sync(self.github, lambda board: board.upsert(entry)),
        }

    def open_worker(
        self,
        raw: str | None,
        base: str | None,
        pr: int | None,
        *,
        recipe: Recipe,
        issue: int | None = None,
        backend: Backend | None = None,
        kind: str = "opencode",
        model: str | None = None,
        title: str = "",
    ) -> dict[str, object]:
        """Launch a worker in a new or previously prepared worktree."""
        if (pr is not None) != (recipe in ("continue-pr", "research-pr")):
            usage = "open --pr <n>" if pr is None else "open <branch>, not --pr"
            raise HandoffError(f"{recipe} requires {usage}")
        target = self._target(raw, base, pr)
        branch = target.branch
        entry = TrackerEntry.started(branch, recipe, pr, issue, self.today)
        saved = self.env.load(branch, missing_ok=True)
        plan: git.NewBranchPlan | git.PrBranchPlan | git.AdoptWorktreePlan
        if saved is None:
            plan = self._new_plan(target)
            update_board = TrackerBoard.upsert
        elif isinstance(saved, WorktreeHandle):
            plan = self._adopt_plan(target, saved)
            update_board = TrackerBoard.adopt
        else:
            raise HandoffError(f"a handoff for {branch} already exists: {self.env.handle_path(branch)}")
        coordinator = self.check(backend)
        spec = self._spec(coordinator, branch, kind, model)
        app = (
            HerdrApp(self.commands)
            if coordinator.backend == "herdr"
            else RexApp(self.commands, self.commands.environment.get("REX_BLOCK") or None)
        )
        created: list[str] = []
        try:
            plan.apply(self.commands, self.env, created)
            handle, fields = spec.launch(app.open_pane, branch, plan.worktree, title or branch, created)
            created.append(f"pane {handle.placement}")
            self.env.save(handle)
        except (HandoffError, OSError) as error:
            raise HandoffError(f"{error}. Already created and kept: {'; '.join(created) or 'nothing'}") from error
        return {
            "branch": branch,
            "worktree": str(plan.worktree),
            **plan.start.fields(),
            "backend": coordinator.backend,
            **handle.placement.model_dump(mode="json"),
            **fields,
            "tracker": sync(self.github, lambda board: update_board(board, entry)),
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
            "tracker": sync(self.github, lambda board: board.remove(proof.branch)),
        }
