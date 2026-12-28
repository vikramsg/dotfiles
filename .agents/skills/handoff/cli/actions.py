"""Order handoff effects and preserve resources when a later step fails."""

import shlex
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, Literal, TypedDict

import git_ops
import workers
from apps import AppRuntime
from models import (
    AgyCoordinator,
    AgyWorkerRef,
    Backend,
    BranchOrigin,
    BranchStart,
    BranchTarget,
    Coordinator,
    CopiedNotes,
    Environment,
    ExplicitBranchStart,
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
    Placement,
    PrHead,
    PullRequestTarget,
    RequestReply,
    ReviewRequest,
    ReviewSession,
    SavedHandle,
    SessionNotFoundError,
    SplitPane,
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
from services import OpenCode, Services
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
    launch = _worker_launch(env, services, coordinator, worker_kind, raw_model)
    entry = resolved.entry
    branch = entry.branch
    created: list[str] = []
    worktree, start, adopting = _prepare_worktree(env, services, resolved, created)
    handle, placement = _launch_worker_handle(
        env, services, coordinator, launch, branch, worktree, env.handle_path(branch), title, created
    )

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
        **placement.model_dump(mode="json"),
        "tracker": tracker.model_dump(mode="json"),
    }
    match handle.ownership:
        case NativeWorker(coordinator=parent, worker=ref):
            result.update(worker_session_id=ref.session_id, coordinator_session_id=parent.session_id)
        case ExternalWorker(coordinator=parent, worker=OpenCodeWorkerRef() as ref):
            result.update(
                coordinator="agy",
                coordinator_conversation_id=parent.conversation_id,
                worker=ref.kind,
                worker_session_id=ref.session_id,
            )
        case ExternalWorker(coordinator=parent, worker=AgyWorkerRef() as ref):
            result.update(coordinator="agy", coordinator_conversation_id=parent.conversation_id, worker=ref.kind)
            result.update(ref.to_json())
            result.pop("kind")
    return result


def _worker_launch(
    env: Environment,
    services: Services,
    coordinator: Coordinator,
    worker_kind: Literal["opencode", "agy"],
    raw_model: str | None,
) -> workers.WorkerLaunch:
    match worker_kind, coordinator:
        case "opencode", _:
            return workers.OpenCodeLaunch.validated(services.opencode, coordinator.opencode_target(), raw_model)
        case "agy", AgyCoordinator():
            return workers.AgyLaunch.validated(services.agy, env.home, raw_model)
        case "agy", OpenCodeCoordinator():
            raise HandoffError("agy workers require an agy coordinator; OpenCode coordinators use --worker opencode")


def _launch_worker_handle(
    env: Environment,
    services: Services,
    coordinator: Coordinator,
    launch: workers.WorkerLaunch,
    branch: str,
    worktree: Path,
    path: Path,
    title: str,
    created: list[str],
) -> tuple[Handle, Placement]:
    try:
        prepared = launch.prepare(worktree, title or branch, path, created)
        app = services.open_pane(coordinator.backend, worktree, branch, prepared.argv)
        placement = app.placement
        created.append(f"pane {placement}")
        match coordinator, prepared.ref:
            case OpenCodeCoordinator(), OpenCodeWorkerRef() as ref:
                ownership: NativeWorker | ExternalWorker = NativeWorker(coordinator=coordinator, worker=ref)
            case OpenCodeCoordinator(), _:
                raise HandoffError("native handoff requires an OpenCode worker")
            case AgyCoordinator(), ref:
                ownership = ExternalWorker(coordinator=coordinator, worker=ref)
        handle = Handle(branch=branch, worktree=worktree, ownership=ownership, placement=placement)
        git_ops.save_handle(env, handle)
    except (HandoffError, OSError) as error:
        raise HandoffError(f"{error}. Already created and kept: {'; '.join(created) or 'nothing'}") from error
    return handle, placement


def open_worktree(env: Environment, services: Services, target: HandoffTarget, today: date) -> dict[str, Any]:
    resolved = _resolve_target(env, services, target, today)
    handle = WorktreeHandle(branch=resolved.entry.branch, worktree=resolved.worktree, origin=resolved.origin)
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
    worktree: Path
    entry: TrackerEntry
    source: BranchOrigin | PrHead

    @property
    def origin(self) -> BranchOrigin | PullRequestTarget:
        return self.source.target if isinstance(self.source, PrHead) else self.source


def _resolve_target(
    env: Environment,
    services: Services,
    target: HandoffTarget,
    today: date,
    recipe: HandoffRecipe | None = None,
    issue: int | None = None,
) -> ResolvedTarget:
    commands = services.commands
    match target:
        case BranchTarget(branch=branch, origin=origin):
            recipe = recipe or "new-change"
            if TrackerEntry.works_on_pr(recipe):
                raise HandoffError(f"{recipe} opens an existing PR: use open --pr <n>")
            git_ops.validate_branch(commands, branch)
            if isinstance(origin, ExplicitBranchStart):
                git_ops.validate_branch(commands, origin.branch)
            source: BranchOrigin | PrHead = origin
            pr = None
        case PullRequestTarget(number=pr):
            recipe = recipe or "continue-pr"
            if not TrackerEntry.works_on_pr(recipe):
                raise HandoffError(f"{recipe} starts a new branch: use open <branch>, not --pr")
            source = git_ops.pr_head(services.github, target)
            branch = source.branch
            git_ops.validate_branch(commands, branch)
    return ResolvedTarget(
        worktree=env.worktree_for(branch),
        entry=TrackerEntry.started(branch, recipe, pr, issue, None, today),
        source=source,
    )


def _prepare_worktree(
    env: Environment, services: Services, resolved: ResolvedTarget, created: list[str]
) -> tuple[Path, BranchStart, bool]:
    branch = resolved.entry.branch
    path = env.handle_path(branch)
    if not path.exists():
        return resolved.worktree, _add_worktree(env, services, resolved, created), False

    saved = git_ops.load_saved_handle(env, branch)
    if isinstance(saved, Handle):
        raise HandoffError(f"a handoff for {branch} already exists: {path}")
    source = saved.adopt_source(resolved.source)
    start = git_ops.existing_worktree_start(services.commands, env.checkout, saved, source)
    return saved.worktree, start, True


def _add_worktree(env: Environment, services: Services, target: ResolvedTarget, created: list[str]) -> BranchStart:
    branch, worktree = target.entry.branch, target.worktree
    if worktree.exists():
        raise HandoffError(f"{worktree} already exists")
    match target.source:
        case PrHead() as head:
            start = git_ops.prepare_pr_branch(services.commands, env.checkout, head, created)
        case origin:
            start = git_ops.prepare_new_branch(services.commands, env.checkout, branch, origin, created)
    try:
        worktree.parent.mkdir(parents=True, exist_ok=True)
        services.commands.run(["git", "worktree", "add", "--quiet", str(worktree), branch], cwd=env.checkout)
    except (HandoffError, OSError) as error:
        raise HandoffError(f"{error}. Already created and kept: {'; '.join(created) or 'nothing'}") from error
    created.append(f"worktree {worktree}")
    return start


def review(
    env: Environment,
    services: Services,
    timing: WaitTiming,
    branch: str,
    request: ReviewRequest,
) -> dict[str, Any]:
    handle = _review_handle(env, services, branch, request)
    app = services.app(handle.placement)
    app.require_live_anchor()
    services.commands.executable("opencode-native")
    opencode = services.opencode
    path = HandoffFiles(handle_path=env.handle_path(branch)).review_path
    previous = git_ops.load_review(path)
    replacing = None
    if previous is not None:
        _interrupt_reviewer(opencode, previous.session_id)
        replacing = previous.split
    session_id = opencode.create_session({"title": f"Review {branch}", "location": {"directory": str(handle.worktree)}})
    _attach_reviewer(app, handle.worktree, path, session_id, replacing)
    return _review_report(opencode, timing, handle, session_id, request, env.fallback_review_file)


def continue_review(
    env: Environment,
    services: Services,
    timing: WaitTiming,
    branch: str,
    request: ReviewRequest,
) -> dict[str, Any]:
    handle = _review_handle(env, services, branch, request)
    path = HandoffFiles(handle_path=env.handle_path(branch)).review_path
    previous = git_ops.load_review(path)
    if previous is None:
        raise HandoffError(f"no saved reviewer for {branch}; run review without --continue")
    opencode = services.opencode
    session_id = previous.session_id
    opencode.session(session_id)
    app = services.app(handle.placement)
    if not app.split_is_live(previous.split):
        app.require_live_anchor()
        services.commands.executable("opencode-native")
        _attach_reviewer(app, handle.worktree, path, session_id, previous.split)
    return _review_report(opencode, timing, handle, session_id, request, env.fallback_review_file)


def _review_handle(env: Environment, services: Services, branch: str, request: ReviewRequest) -> Handle:
    handle = git_ops.load_handle(env, branch)
    if env.is_inside_worktree(handle.worktree):
        raise HandoffError(f"review {branch} from the coordinator's checkout, outside {handle.worktree}")
    git_ops.check_review_range(services.commands, handle.worktree, request.commits)
    return handle


def _attach_reviewer(app: AppRuntime, worktree: Path, path: Path, session_id: str, replacing: SplitPane | None) -> None:
    split = app.split_pane(worktree, ["opencode-native", "--session", session_id], replacing=replacing)
    try:
        git_ops.save_review(path, ReviewSession(session_id=session_id, split=split))
    except OSError:
        app.close_split(split)
        raise


def _review_report(
    opencode: OpenCode,
    timing: WaitTiming,
    handle: Handle,
    session_id: str,
    request: ReviewRequest,
    fallback_review_file: Path | None,
) -> dict[str, Any]:
    review_file = next(
        (path for path in (handle.worktree / "REVIEW.md", fallback_review_file) if path is not None and path.is_file()),
        None,
    )
    previous = opencode.latest_assistant_message(session_id)
    message_id = opencode.steer(session_id, request.prompt(handle.worktree, review_file))
    while True:
        opencode.wait_until_idle(session_id)
        if not any(item["id"] == message_id for item in opencode.inbox(session_id)):
            break
        # The wait endpoint returns immediately if the input is queued but execution hasn't started yet.
        timing.pause(timing.interval)

    outcome = opencode.session(session_id).get("outcome")
    if outcome != "succeeded":
        raise HandoffError(f"reviewer session {session_id} ended with outcome {outcome or 'unknown'}")
    message = opencode.latest_assistant_message(session_id)
    if (
        message is None
        or (previous is not None and message.id == previous.id)
        or not message.completed
        or message.finish != "stop"
        or not message.text.strip()
    ):
        raise HandoffError(f"reviewer session {session_id} ended without a final text reply")
    return {"branch": handle.branch, "range": str(request.commits), "report": message.text}


def _interrupt_reviewer(opencode: OpenCode, session_id: str) -> None:
    try:
        for item in opencode.inbox(session_id):
            opencode.cancel_input(session_id, item["id"])
        opencode.interrupt(session_id)
        opencode.wait_until_idle(session_id)
    except SessionNotFoundError:
        pass


def _stop_review(opencode: OpenCode, app: AppRuntime, path: Path) -> None:
    review_session = git_ops.load_review(path)
    if review_session is not None:
        _interrupt_reviewer(opencode, review_session.session_id)
        _close_review(app, path, review_session)


def _close_review(app: AppRuntime, path: Path, review_session: ReviewSession) -> None:
    app.close_split(review_session.split)
    path.unlink(missing_ok=True)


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
    files = HandoffFiles(handle_path=env.handle_path(branch))
    _stop_review(services.opencode, app, files.review_path)
    worker = workers.for_ref(handle.worker, services.opencode, env.home, app, timing)
    deleted = unwatch(env, services, branch)["deleted_watches"]
    receipt = files.receipt_path if isinstance(handle.ownership, ExternalWorker) else None
    return {**worker.stop(receipt), "deleted_watches": deleted}


def remove(env: Environment, services: Services, timing: WaitTiming, branch: str) -> dict[str, Any]:
    handle = git_ops.load_saved_handle(env, branch)
    if env.is_inside_worktree(handle.worktree):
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
    review_session = git_ops.load_review(files.review_path)
    if review_session is not None:
        _interrupt_reviewer(services.opencode, review_session.session_id)
    runtime = workers.for_ref(handle.worker, services.opencode, env.home, app, timing)
    receipt = files.receipt_path if isinstance(handle.ownership, ExternalWorker) else None
    deleted = delete_watches(services, path) if isinstance(handle.ownership, NativeWorker) else []
    interrupted = runtime.interrupt(receipt)
    on_origin = _check_remove(env, services, handle)
    if isinstance(runtime, workers.OpenCodeWorker):
        runtime.relocate(env.checkout)
    notes = git_ops.copy_notes(services.commands, handle.worktree, env.checkout, handle.branch)
    if review_session is not None:
        _close_review(app, files.review_path, review_session)
    app.close()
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
    on_origin, verified_refs = git_ops.check_nothing_lost(commands, services.github, env.checkout, handle.branch)
    git_ops.check_head_kept(commands, handle.worktree, verified_refs)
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
