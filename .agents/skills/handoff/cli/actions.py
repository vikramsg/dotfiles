"""Order handoff effects and preserve resources when a later step fails."""

import json
import shlex
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from functools import partial
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any, Literal, TypedDict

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
    CopiedNotes,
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
    PullRequestTarget,
    RequestReply,
    ReviewRequest,
    SavedHandle,
    SessionNotFoundError,
    SplitDirection,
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
    resolved = _resolve_target(env, services, target, today, recipe, issue)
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
    branch = resolved.handle.branch
    entry = resolved.entry
    path = env.handle_path(branch)
    created: list[str] = []
    adopting = path.exists()
    if adopting:
        saved = git_ops.load_saved_handle(env, branch)
        if isinstance(saved, Handle):
            raise HandoffError(f"a handoff for {branch} already exists: {path}")
        if saved.origin != resolved.handle.origin:
            raise HandoffError(f"{branch} was prepared for a different target; use the original branch or PR")
        worktree = saved.worktree
        start = git_ops.existing_worktree_start(services.commands, env.checkout, saved, resolved.base)
    else:
        worktree = resolved.handle.worktree
        start = _add_worktree(env, services, resolved, created)
    try:
        prepared = launch.prepare(worktree, title or branch, path, created)
        app = services.open_pane(coordinator.backend, worktree, branch, prepared.argv)
        created.append(f"pane {app.placement}")
        match coordinator:
            case OpenCodeCoordinator():
                if not isinstance(prepared.ref, OpenCodeWorkerRef):
                    raise HandoffError("native handoff requires an OpenCode worker")
                ownership: NativeWorker | ExternalWorker = NativeWorker(coordinator=coordinator, worker=prepared.ref)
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
    resolved = _resolve_target(env, services, target, today)
    handle = resolved.handle
    path = env.handle_path(handle.branch)
    if path.exists():
        raise HandoffError(f"a handoff for {handle.branch} already exists: {path}")
    created: list[str] = []
    start = _add_worktree(env, services, resolved, created)
    try:
        git_ops.save_handle(env, handle)
    except OSError as error:
        raise HandoffError(f"{error}. Already created and kept: {'; '.join(created)}") from error
    tracker = sync_tracker(env, services, lambda board: board.upsert(resolved.entry))
    return {
        "branch": handle.branch,
        "worktree": str(handle.worktree),
        **start.to_json(),
        "tracker": tracker.model_dump(mode="json"),
    }


@dataclass(frozen=True)
class ResolvedTarget:
    handle: WorktreeHandle
    entry: TrackerEntry
    base: str
    prepare_branch: Callable[[list[str]], BranchStart]


def _resolve_target(
    env: Environment,
    services: Services,
    target: HandoffTarget,
    today: date,
    recipe: HandoffRecipe | None = None,
    issue: int | None = None,
) -> ResolvedTarget:
    commands, checkout = services.commands, env.checkout
    match target:
        case BranchTarget(branch=branch):
            recipe = recipe or "new-change"
            if TrackerEntry.works_on_pr(recipe):
                raise HandoffError(f"{recipe} opens an existing PR: use open --pr <n>")
            git_ops.validate_branch(commands, branch)
            base = git_ops.default_branch(commands, checkout)
            prepare_branch = partial(git_ops.prepare_new_branch, commands, checkout, branch, base)
            origin = DefaultBranchStart()
            pr = None
        case PullRequestTarget(number=pr):
            recipe = recipe or "continue-pr"
            if not TrackerEntry.works_on_pr(recipe):
                raise HandoffError(f"{recipe} starts a new branch: use open <branch>, not --pr")
            head = git_ops.pr_head(services.github, pr)
            branch, base = head.branch, head.base
            git_ops.validate_branch(commands, branch)
            prepare_branch = partial(git_ops.prepare_pr_branch, commands, checkout, head)
            origin = target
    return ResolvedTarget(
        handle=WorktreeHandle(branch=branch, worktree=env.worktree_for(branch), origin=origin),
        entry=TrackerEntry.started(branch, recipe, pr, issue, None, today),
        base=base,
        prepare_branch=prepare_branch,
    )


def _add_worktree(env: Environment, services: Services, target: ResolvedTarget, created: list[str]) -> BranchStart:
    branch, worktree = target.handle.branch, target.handle.worktree
    if worktree.exists():
        raise HandoffError(f"{worktree} already exists")
    start = target.prepare_branch(created)
    try:
        worktree.parent.mkdir(parents=True, exist_ok=True)
        services.commands.run(["git", "worktree", "add", "--quiet", str(worktree), branch], cwd=env.checkout)
    except (HandoffError, OSError) as error:
        raise HandoffError(f"{error}. Already created and kept: {'; '.join(created) or 'nothing'}") from error
    created.append(f"worktree {worktree}")
    return start


def split(
    env: Environment, services: Services, branch: str, argv: list[str], *, direction: SplitDirection = "right"
) -> dict[str, str]:
    if not argv:
        raise HandoffError("split requires a command after --")
    handle = git_ops.load_handle(env, branch)
    app = services.app(handle.placement)
    split_id = app.split_pane(handle.worktree, argv, direction=direction)
    return {"branch": branch, "split_id": split_id}


def review(env: Environment, services: Services, branch: str, request: ReviewRequest) -> dict[str, Any]:
    handle = git_ops.load_handle(env, branch)
    if env.checkout.resolve().is_relative_to(handle.worktree.resolve()):
        raise HandoffError(f"review {branch} from the coordinator's checkout, outside {handle.worktree}")
    git_ops.check_review_range(services.commands, handle.worktree, request.commits)
    leaf = services.commands.executable("leaf")
    app = services.app(handle.placement)
    path = HandoffFiles(handle_path=env.handle_path(branch)).review_split_path
    _replace_review_split(app, path, handle.worktree, [leaf, "diff", "--range", str(request.commits)])
    report = services.opencode.review(env.checkout, handle.worktree, request)
    return {"branch": branch, "range": str(request.commits), "report": report}


def _replace_review_split(app: AppRuntime, path: Path, worktree: Path, argv: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        previous = path.read_text()
    except FileNotFoundError:
        pass
    else:
        try:
            split_id = json.loads(previous)["split_id"]
            if not isinstance(split_id, str) or not split_id:
                raise ValueError("split_id must be a nonempty string")
        except (KeyError, TypeError, ValueError) as error:
            raise HandoffError(f"invalid review split record {path}: {error}") from error
        app.close_split(split_id)

    split_id = app.split_pane(worktree, argv)
    try:
        with NamedTemporaryFile(mode="w", dir=path.parent, prefix=path.name + ".", delete_on_close=False) as stream:
            stream.write(json.dumps({"split_id": split_id}) + "\n")
            stream.flush()
            Path(stream.name).replace(path)
    except OSError as error:
        try:
            app.close_split(split_id)
        except (HandoffError, OSError) as cleanup:
            raise HandoffError(f"{error}; failed to clean up review split {split_id}: {cleanup}") from cleanup
        raise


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


def remove(env: Environment, services: Services, timing: WaitTiming, branch: str) -> dict[str, Any]:
    handle = git_ops.load_saved_handle(env, branch)
    if env.checkout.resolve().is_relative_to(handle.worktree.resolve()):
        raise HandoffError(f"remove {branch} from the coordinator's checkout, outside {handle.worktree}")
    match handle:
        case Handle():
            return _remove_worker(env, services, timing, handle)
        case WorktreeHandle():
            on_origin = _check_remove(env, services, handle)
            notes = git_ops.copy_notes(services.commands, handle.worktree, env.checkout, branch)
            dropped = _delete_worktree(env, services, handle, on_origin)
            return dict(_report_removal(env, services, handle, notes, dropped))


def _remove_worker(env: Environment, services: Services, timing: WaitTiming, handle: Handle) -> dict[str, Any]:
    path = env.handle_path(handle.branch)
    files = HandoffFiles(handle_path=path)
    app = services.app(handle.placement)
    runtime = workers.for_ref(handle.worker, services.opencode, env.home, app, timing)
    receipt = files.receipt_path if isinstance(handle.ownership, ExternalWorker) else None
    deleted = delete_watches(services, path) if isinstance(handle.ownership, NativeWorker) else []
    interrupted = runtime.interrupt(receipt)
    on_origin = _check_remove(env, services, handle)
    if isinstance(runtime, workers.OpenCodeWorker):
        runtime.relocate(env.checkout)
    notes = git_ops.copy_notes(services.commands, handle.worktree, env.checkout, handle.branch)
    app.close()
    files.review_split_path.unlink(missing_ok=True)
    dropped = _delete_worktree(env, services, handle, on_origin)
    if receipt is not None:
        receipt.unlink(missing_ok=True)
    match runtime:
        case workers.OpenCodeWorker(ref=ref):
            runtime.cleanup(receipt)
            worker_fields = {"session_kept": ref.session_id, "session_directory": str(env.checkout)}
        case workers.AgyWorker():
            worker_fields = {"deleted_worker_files": runtime.cleanup()}
    if files.directory.is_dir():
        files.directory.rmdir()
    return {
        **_report_removal(env, services, handle, notes, dropped),
        "interrupted": interrupted,
        "deleted_watches": deleted,
        **worker_fields,
    }


def _check_remove(env: Environment, services: Services, handle: SavedHandle) -> bool:
    commands = services.commands
    on_origin = git_ops.check_nothing_lost(commands, services.github, env.checkout, handle.branch)
    git_ops.check_head_kept(commands, handle.worktree, handle.branch, on_origin)
    return on_origin


def _delete_worktree(env: Environment, services: Services, handle: SavedHandle, on_origin: bool) -> bool:
    branch = handle.branch
    commands = services.commands
    # Committed work is safe after the check above; uncommitted changes and untracked files go.
    commands.run(["git", "-C", str(env.checkout), "worktree", "remove", "--force", str(handle.worktree)])
    commands.run(["git", "-C", str(env.checkout), "branch", "-D", branch])
    drop_remote = not on_origin and git_ops.ref_exists(commands, env.checkout, f"refs/remotes/origin/{branch}")
    if drop_remote:
        commands.run(["git", "-C", str(env.checkout), "branch", "-dr", f"origin/{branch}"])
    env.handle_path(branch).unlink()
    return drop_remote


class RemovedWorktree(TypedDict):
    worktree: str
    copied_notes: list[str]
    identical_notes: list[str]
    renamed_notes: dict[str, str]
    branch_deleted: str
    remote_ref_dropped: bool
    tracker: dict[str, object]


def _report_removal(
    env: Environment, services: Services, handle: SavedHandle, notes: CopiedNotes, drop_remote: bool
) -> RemovedWorktree:
    tracker = sync_tracker(env, services, lambda board: board.remove(handle.branch))
    return {
        "worktree": str(handle.worktree),
        "copied_notes": [str(note) for note in notes.copied],
        "identical_notes": [str(note) for note in notes.identical],
        "renamed_notes": {str(source): str(target) for source, target in notes.renamed.items()},
        "branch_deleted": handle.branch,
        "remote_ref_dropped": drop_remote,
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
