"""Order handoff effects and preserve resources when a later step fails."""

import shlex
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Literal

import git_ops
import workers
from apps import AppRuntime
from models import (
    AgyCoordinator,
    AgyWorkerRef,
    Backend,
    BranchStart,
    BranchTarget,
    Coordinator,
    DefaultBranchStart,
    Environment,
    ExternalWorker,
    Handle,
    HandoffError,
    HandoffFiles,
    HandoffRecipe,
    HandoffStage,
    HandoffTarget,
    NativeWorker,
    OpenCodeCoordinator,
    OpenCodeSnapshot,
    OpenCodeWorkerRef,
    PrHead,
    PullRequestTarget,
    RequestReply,
    ReviewRequest,
    SavedHandle,
    SessionNotFoundError,
    TrackerBoard,
    TrackerDisabled,
    TrackerEntry,
    TrackerFailed,
    TrackerInvalid,
    TrackerIssue,
    TrackerSync,
    TrackerSynced,
    TrackerUnset,
    WorktreeHandle,
)
from services import Services
from workers import WaitTiming


def check(env: Environment, services: Services, backend_flag: Backend | None) -> Coordinator:
    backend = env.backend(backend_flag)
    if env.opencode_session_id is not None:
        try:
            services.opencode.session(env.opencode_session_id)
        except SessionNotFoundError as error:
            raise HandoffError(
                f"OPENCODE_SESSION_ID {env.opencode_session_id} is not a session of this service"
            ) from error
        return OpenCodeCoordinator(backend=backend, session_id=env.opencode_session_id)
    if env.agy_conversation_id is not None:
        return AgyCoordinator(backend=backend, conversation_id=env.agy_conversation_id)
    raise HandoffError("OPENCODE_SESSION_ID and ANTIGRAVITY_CONVERSATION_ID are unset: no coordinator to report to")


def open_worker(
    env: Environment,
    services: Services,
    backend_flag: Backend | None,
    target: HandoffTarget,
    title: str,
    worker_kind: Literal["opencode", "agy"],
    raw_model: str | None,
    recipe: HandoffRecipe,
    issue: int | None,
    today: date,
) -> dict[str, Any]:
    # Before any gh or git call, so a mismatched recipe costs nothing.
    if isinstance(target, PullRequestTarget) != TrackerEntry.works_on_pr(recipe):
        if isinstance(target, PullRequestTarget):
            raise HandoffError(f"{recipe} starts a new branch: use open <branch>, not --pr")
        raise HandoffError(f"{recipe} opens an existing PR: use open --pr <n>")
    coordinator = check(env, services, backend_flag)
    match worker_kind:
        case "opencode":
            launch: workers.WorkerLaunch = workers.OpenCodeLaunch.validated(
                services.opencode, coordinator.opencode_target(), raw_model
            )
        case "agy":
            if not isinstance(coordinator, AgyCoordinator):
                raise HandoffError(
                    "agy workers require an agy coordinator; OpenCode coordinators use --worker opencode"
                )
            launch = workers.AgyLaunch.validated(services.agy, env.home, raw_model)
    resolved = _resolve_target(services, target)
    branch = resolved.branch
    entry = TrackerEntry.started(
        branch, recipe, target.number if isinstance(target, PullRequestTarget) else None, issue, None, today
    )
    path = env.handle_path(branch)
    with git_ops.claim_handoff(env, branch):
        created: list[str] = []
        adopting = path.exists()
        if adopting:
            saved = git_ops.load_saved_handle(env, branch)
            if isinstance(saved, Handle):
                raise HandoffError(f"a handoff for {branch} already exists: {path}")
            origin = target if isinstance(target, PullRequestTarget) else DefaultBranchStart()
            if saved.origin != origin:
                raise HandoffError(f"{branch} was prepared for a different target; use the original branch or PR")
            worktree = saved.worktree
            base = (
                resolved.base
                if isinstance(resolved, PrHead)
                else git_ops.default_branch(services.commands, env.checkout)
            )
            start = git_ops.existing_worktree_start(services.commands, env, saved, base)
        else:
            worktree = env.worktree_for(branch)
            start = _add_worktree(env, services, resolved, worktree, created)
        try:
            prepared = launch.prepare(worktree, title or branch, path, created)
            app = services.open_pane(coordinator.backend, worktree, branch, prepared.argv)
            created.append(f"pane {app.placement}")
            match coordinator:
                case OpenCodeCoordinator():
                    if not isinstance(prepared.ref, OpenCodeWorkerRef):
                        raise HandoffError("native handoff requires an OpenCode worker")
                    ownership: NativeWorker | ExternalWorker = NativeWorker(
                        coordinator=coordinator, worker=prepared.ref
                    )
                case AgyCoordinator():
                    ownership = ExternalWorker(coordinator=coordinator, worker=prepared.ref)
            handle = Handle(branch=branch, worktree=worktree, ownership=ownership, placement=app.placement)
            git_ops.save_handle(env, handle)
        except (HandoffError, OSError) as error:
            raise HandoffError(f"{error}. Already created and kept: {'; '.join(created) or 'nothing'}") from error

        # A tracking-issue failure is reported, not raised: the worker and its resources are already running.
        def update_tracker(board: TrackerBoard) -> TrackerBoard:
            current = board.entry_for(branch) if adopting else None
            updated = current.updated_with(recipe, entry.pr, issue, entry.stage, today) if current else entry
            return board.upsert(updated)

        tracker = sync_tracker(env, services, update_tracker)
    result: dict[str, Any] = {
        "backend": coordinator.backend,
        "branch": branch,
        **start.to_json(),
        "worktree": str(worktree),
        **app.placement.model_dump(mode="json"),
        "tracker": tracker.model_dump(mode="json"),
    }
    match ownership:
        case NativeWorker(coordinator=parent, worker=ref):
            result.update(worker_session_id=ref.session_id, coordinator_session_id=parent.session_id)
        case ExternalWorker(coordinator=parent, worker=ref):
            result.update(coordinator="agy", coordinator_conversation_id=parent.conversation_id, worker=ref.kind)
            result.update(ref.to_json())
            result.pop("kind")
            if isinstance(ref, OpenCodeWorkerRef):
                result["worker_session_id"] = result.pop("session_id")
    return result


def open_worktree(env: Environment, services: Services, target: HandoffTarget, today: date) -> dict[str, Any]:
    resolved = _resolve_target(services, target)
    branch = resolved.branch
    worktree = env.worktree_for(branch)
    if isinstance(target, PullRequestTarget):
        entry = TrackerEntry.started(branch, "continue-pr", target.number, None, None, today)
        origin = target
    else:
        entry = TrackerEntry.started(branch, "new-change", None, None, None, today)
        origin = DefaultBranchStart()
    path = env.handle_path(branch)
    with git_ops.claim_handoff(env, branch):
        if path.exists():
            raise HandoffError(f"a handoff for {branch} already exists: {path}")
        created: list[str] = []
        start = _add_worktree(env, services, resolved, worktree, created)
        try:
            git_ops.save_handle(env, WorktreeHandle(branch=branch, worktree=worktree, origin=origin))
        except OSError as error:
            raise HandoffError(f"{error}. Already created and kept: {'; '.join(created)}") from error
        tracker = sync_tracker(env, services, lambda board: board.upsert(entry))
    return {
        "branch": branch,
        "worktree": str(worktree),
        **start.to_json(),
        "tracker": tracker.model_dump(mode="json"),
    }


def _resolve_target(services: Services, target: HandoffTarget) -> BranchTarget | PrHead:
    resolved = git_ops.pr_head(services.github, target.number) if isinstance(target, PullRequestTarget) else target
    git_ops.validate_branch(services.commands, resolved.branch)
    return resolved


def _add_worktree(
    env: Environment, services: Services, target: BranchTarget | PrHead, worktree: Path, created: list[str]
) -> BranchStart:
    branch = target.branch
    if worktree.exists():
        raise HandoffError(f"{worktree} already exists")
    commands = services.commands
    if isinstance(target, PrHead):
        start = git_ops.prepare_pr_branch(commands, env.checkout, target, created)
    else:
        start = git_ops.prepare_new_branch(commands, env.checkout, branch)
        created.append(f"branch {branch}")
    try:
        worktree.parent.mkdir(parents=True, exist_ok=True)
        commands.run(["git", "worktree", "add", "--quiet", str(worktree), branch], cwd=env.checkout)
    except (HandoffError, OSError) as error:
        raise HandoffError(f"{error}. Already created and kept: {'; '.join(created) or 'nothing'}") from error
    created.append(f"worktree {worktree}")
    return start


def review(env: Environment, services: Services, branch: str, request: ReviewRequest) -> dict[str, Any]:
    handle = git_ops.load_handle(env, branch)
    if env.checkout.resolve().is_relative_to(handle.worktree.resolve()):
        raise HandoffError(f"review {branch} from the coordinator's checkout, outside {handle.worktree}")
    git_ops.check_review_range(services.commands, handle.worktree, request.commits)
    report = services.opencode.review(env.checkout, handle.worktree, request)
    return {"branch": branch, "range": str(request.commits), "report": report}


def send(env: Environment, services: Services, timing: WaitTiming, branch: str, text: str) -> dict[str, Any]:
    handle = git_ops.load_handle(env, branch)
    app = services.app(handle.placement)
    worker = workers.for_ref(handle.worker, services.opencode, env.home, app, timing)
    receipt_path = (
        HandoffFiles(handle_path=env.handle_path(branch)).receipt_path
        if isinstance(handle.ownership, ExternalWorker)
        else None
    )
    return worker.send(text, receipt_path)


def answer(
    env: Environment, services: Services, timing: WaitTiming, branch: str, request_id: str, reply: RequestReply
) -> dict[str, Any]:
    handle = git_ops.load_handle(env, branch)
    match handle.worker:
        case AgyWorkerRef():
            raise HandoffError("answer replies to OpenCode workers; answer an agy worker's prompts in its pane")
        case OpenCodeWorkerRef() as ref:
            worker = workers.OpenCodeWorker(opencode=services.opencode, ref=ref, timing=timing)
    return {"branch": branch, **worker.answer(request_id, reply)}


def watch(env: Environment, services: Services, branch: str) -> dict[str, Any]:
    handle = git_ops.load_handle(env, branch)
    match handle.ownership:
        case ExternalWorker():
            raise HandoffError("agy coordinators use `wait <branch>` as a background command, not `watch`")
        case NativeWorker(coordinator=coordinator):
            session_id = coordinator.session_id
    name = f"handoff watch {env.handle_path(branch)}"
    existing = watches(services, name)
    if existing:
        return {"automation_id": existing[0]}
    command = (
        f"cd {shlex.quote(str(env.checkout))} && uv run --no-project --script "
        f"{shlex.quote(str(env.cli_path))} notify {shlex.quote(branch)}"
    )
    automation_id = services.opencode.create_automation(
        {
            "sessionID": session_id,
            "name": name,
            "trigger": {"type": "every", "every": "5 minutes"},
            "action": {"type": "shell", "command": command},
        }
    )
    return {"automation_id": automation_id}


def unwatch(env: Environment, services: Services, branch: str) -> dict[str, Any]:
    path = env.handle_path(branch)
    if path.exists() and isinstance(git_ops.load_handle(env, branch).ownership, ExternalWorker):
        return {"deleted_watches": []}
    return {"deleted_watches": delete_watches(services, path)}


def notify(env: Environment, services: Services, timing: WaitTiming, branch: str) -> dict[str, Any]:
    path = env.handle_path(branch)
    if not path.exists():
        return {"deleted_watches": delete_watches(services, path)}
    handle = git_ops.load_handle(env, branch)
    match handle.ownership:
        case ExternalWorker():
            raise HandoffError("agy coordinators use background `wait`, not OpenCode watch notifications")
        case NativeWorker(coordinator=coordinator, worker=ref):
            snapshot: OpenCodeSnapshot = workers.OpenCodeWorker(
                opencode=services.opencode, ref=ref, timing=timing
            ).snapshot()
    status_path = path.with_suffix(".watch-status")
    previous = status_path.read_text() if status_path.exists() else None
    step = snapshot.watch_step(branch, previous)
    if step.message is not None:
        services.opencode.steer(coordinator.session_id, step.message)
    if step.keep != previous:
        status_path.write_text(step.keep)
    return {"status": snapshot.status(), "reported": step.message is not None}


def wait(env: Environment, services: Services, timing: WaitTiming, branch: str) -> dict[str, Any]:
    handle = git_ops.load_handle(env, branch)
    if not isinstance(handle.ownership, ExternalWorker):
        raise HandoffError("OpenCode coordinators receive native background results; `wait` is for agy coordinators")
    app = services.app(handle.placement)
    worker = workers.for_ref(handle.worker, services.opencode, env.home, app, timing)
    return {"branch": branch, **worker.wait(HandoffFiles(handle_path=env.handle_path(branch)).receipt_path).to_json()}


def diagnose(env: Environment, services: Services, timing: WaitTiming, branch: str) -> dict[str, Any]:
    handle = git_ops.load_handle(env, branch)
    app = services.app(handle.placement)
    worker = workers.for_ref(handle.worker, services.opencode, env.home, app, timing)
    result = worker.diagnose()
    return {
        **result,
        **app.diagnostic_fields(),
        "screen": [line for line in app.capture().splitlines() if line.strip()][-40:],
    }


def stop(env: Environment, services: Services, timing: WaitTiming, branch: str) -> dict[str, Any]:
    handle = git_ops.load_handle(env, branch)
    app = services.app(handle.placement)
    worker = workers.for_ref(handle.worker, services.opencode, env.home, app, timing)
    deleted = unwatch(env, services, branch)["deleted_watches"]
    receipt = (
        HandoffFiles(handle_path=env.handle_path(branch)).receipt_path
        if isinstance(handle.ownership, ExternalWorker)
        else None
    )
    return {**worker.stop(receipt), "deleted_watches": deleted}


@dataclass(frozen=True)
class RemovalWorker:
    app: AppRuntime
    runtime: workers.WorkerRuntime
    receipt: Path | None


def remove(env: Environment, services: Services, timing: WaitTiming, branch: str) -> dict[str, Any]:
    with git_ops.claim_handoff(env, branch):
        handle = git_ops.load_saved_handle(env, branch)
        if env.checkout.resolve().is_relative_to(handle.worktree.resolve()):
            raise HandoffError(f"remove {branch} from the coordinator's checkout, outside {handle.worktree}")
        return _remove_handoff(env, services, timing, handle)


def _remove_handoff(env: Environment, services: Services, timing: WaitTiming, handle: SavedHandle) -> dict[str, Any]:
    branch = handle.branch
    path = env.handle_path(branch)
    files = HandoffFiles(handle_path=path)
    worker_result: dict[str, Any] = {}
    worker = None
    if isinstance(handle, Handle):
        app = services.app(handle.placement)
        runtime = workers.for_ref(handle.worker, services.opencode, env.home, app, timing)
        receipt = files.receipt_path if isinstance(handle.ownership, ExternalWorker) else None
        worker = RemovalWorker(app=app, runtime=runtime, receipt=receipt)
        deleted = delete_watches(services, path) if isinstance(handle.ownership, NativeWorker) else []
        worker_result.update(interrupted=runtime.interrupt(receipt), deleted_watches=deleted)
    commands = services.commands
    on_origin = git_ops.check_nothing_lost(commands, services.github, env.checkout, branch)
    git_ops.check_head_kept(commands, handle.worktree, branch, on_origin)
    # Before any change to the checkout or the worktree, so a failed move leaves both as they were.
    if worker is not None:
        worker_result.update(worker.runtime.relocate(env.checkout))
    notes = git_ops.copy_notes(commands, handle.worktree, env.checkout, branch)
    if worker is not None:
        worker.app.close()
    # Committed work is safe after the check above; uncommitted changes and untracked files go.
    commands.run(["git", "-C", str(env.checkout), "worktree", "remove", "--force", str(handle.worktree)])
    commands.run(["git", "-C", str(env.checkout), "branch", "-D", branch])
    drop_remote = not on_origin and git_ops.ref_exists(commands, env.checkout, f"refs/remotes/origin/{branch}")
    if drop_remote:
        commands.run(["git", "-C", str(env.checkout), "branch", "-dr", f"origin/{branch}"])
    path.unlink()
    if worker is not None:
        if worker.receipt is not None:
            worker.receipt.unlink(missing_ok=True)
        worker_result.update(worker.runtime.cleanup(worker.receipt))
        if files.directory.is_dir():
            files.directory.rmdir()
    tracker = sync_tracker(env, services, lambda board: board.remove(branch))
    return {
        "worktree": str(handle.worktree),
        "copied_notes": [str(note) for note in notes.copied],
        "identical_notes": [str(note) for note in notes.identical],
        "renamed_notes": {str(source): str(target) for source, target in notes.renamed.items()},
        "branch_deleted": branch,
        "remote_ref_dropped": drop_remote,
        **worker_result,
        "tracker": tracker.model_dump(mode="json"),
    }


def track(
    env: Environment,
    services: Services,
    today: date,
    branch: str,
    recipe: HandoffRecipe | None,
    pr: int | None,
    issue: int | None,
    stage: HandoffStage | None,
) -> dict[str, Any]:
    """Update the branch's row in the tracking issue, adding it when `recipe` is given and the row is missing.

    Without a tracking issue it changes nothing and reports `disabled`; an invalid setting or a GitHub failure raises.
    """
    if recipe is None and pr is None and issue is None and stage is None:
        raise HandoffError("track changes nothing without --recipe, --pr, --issue or --stage")
    handle = git_ops.load_saved_handle(env, branch)
    match env.tracker:
        case TrackerUnset():
            return {"branch": branch, "tracker": TrackerDisabled().model_dump(mode="json")}
        case TrackerInvalid(error=error):
            raise HandoffError(error)
        case TrackerIssue(issue=number):
            board = TrackerBoard.from_issue_body(services.github.issue_body(number))
            current = board.entry_for(branch)
            if current is not None:
                entry = current.updated_with(recipe, pr, issue, stage, today)
            elif recipe is None:
                raise HandoffError(f"issue #{number} has no row for {branch}; pass --recipe to add it")
            else:
                if pr is None and isinstance(handle, WorktreeHandle) and isinstance(handle.origin, PullRequestTarget):
                    pr = handle.origin.number
                entry = TrackerEntry.started(branch, recipe, pr, issue, stage, today)
            services.github.set_issue_body(number, board.upsert(entry).render())
            return {
                "branch": branch,
                "tracker": TrackerSynced(issue=number).model_dump(mode="json"),
                "entry": entry.model_dump(mode="json"),
            }


def sync_tracker(env: Environment, services: Services, change: Callable[[TrackerBoard], TrackerBoard]) -> TrackerSync:
    """Apply `change` to the tracking issue, reporting an invalid setting or a GitHub failure instead of raising it.

    An unchanged board is not written back, so the issue is edited only when a row changes.
    """
    match env.tracker:
        case TrackerUnset():
            return TrackerDisabled()
        case TrackerInvalid(error=error):
            return TrackerFailed(error=error)
        case TrackerIssue(issue=number):
            try:
                board = TrackerBoard.from_issue_body(services.github.issue_body(number))
                changed = change(board)
                if changed != board:
                    services.github.set_issue_body(number, changed.render())
            except HandoffError as error:
                return TrackerFailed(error=str(error))
            return TrackerSynced(issue=number)


def watches(services: Services, name: str) -> list[str]:
    # An automation can belong to a different project; the shared handle path identifies this repository's watch.
    return [automation["id"] for automation in services.opencode.automations() if automation["name"] == name]


def delete_watches(services: Services, path: Path) -> list[str]:
    deleted = watches(services, f"handoff watch {path}")
    for automation_id in deleted:
        services.opencode.delete_automation(automation_id)
    path.with_suffix(".watch-status").unlink(missing_ok=True)
    return deleted
