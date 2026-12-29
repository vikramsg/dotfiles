"""Run an OpenCode worker in a Git worktree with Herdr or Rex. Requires uv, git, gh and OpenCode."""

import argparse
import json
import os
import re
import sys
from errno import EEXIST, ENOTEMPTY
from functools import partial
from pathlib import Path
from time import sleep
from typing import TYPE_CHECKING, Literal, NamedTuple

from pydantic import BaseModel, Field, JsonValue, TypeAdapter, ValidationError

from handoff.apps import (
    capture_screen,
    close_pane,
    close_split,
    executable,
    open_pane,
    open_split,
    pane_live,
    split_live,
    terminal_live,
)
from handoff.config import HandoffConfig
from handoff.git_ops import (
    branch_name,
    copy_notes,
    delete_worktree,
    prepare_worktree,
    read_pr,
    resolve_checkout,
    verify_range,
    verify_removal,
)
from handoff.models import (
    Backend,
    BareHandle,
    BranchOrigin,
    Handle,
    HandoffError,
    HerdrPlacement,
    PrOrigin,
    Split,
    WorkerHandle,
)
from handoff.runtime import Env, Runner, json_matches, read_json, run_process, save_json
from handoff.workers import (
    AllowPermission,
    CancelForm,
    LastSend,
    ModelId,
    RejectPermission,
    SubmitForm,
    answer,
    create_session,
    diagnose,
    move_session,
    send,
    session,
    set_session_model,
    stop,
    wait,
)

if TYPE_CHECKING:
    from collections.abc import Callable
    from typing import TextIO

    from handoff.workers import RequestReply

type _ReplyAction = Literal["once", "reject", "submit", "cancel"]


class ReviewSession(BaseModel, frozen=True, extra="forbid"):
    """A reviewer session and its split beside the worker."""

    session_id: str
    split: Split


class Invocation(BaseModel, frozen=True):
    """Arguments, working directory and settings for a CLI invocation."""

    argv: list[str]
    cwd: Path
    config: HandoffConfig = Field(default_factory=HandoffConfig)


class StandardStreams(NamedTuple):
    """The input, output and error streams for a CLI invocation."""

    stdin: TextIO
    stdout: TextIO
    stderr: TextIO


def _parser(config: HandoffConfig) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__, epilog="Example: handoff open feature --base main")
    parser.add_argument("--repo", type=Path, default=Path(), help="target checkout (defaults to the current directory)")
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("check", help="detect the backend and coordinator")
    attach = commands.add_parser("open", help="attach a worker, creating or adopting a worktree")
    bare = commands.add_parser("worktree", help="create a worktree without a worker")
    for command in (check, attach):
        command.add_argument("--backend", choices=("herdr", "rex"), help="override backend detection")
    for command in (attach, bare):
        target = command.add_mutually_exclusive_group(required=True)
        target.add_argument("branch", nargs="?", help="branch name for the handoff")
        target.add_argument("--pr", type=int, help="same-repository pull request number; use its head branch")
        command.add_argument(
            "--base",
            help="base branch for a new branch (local first, then origin; defaults to origin's default branch); "
            "cannot be used with --pr",
        )
    attach.add_argument(
        "--model", type=ModelId.parse, metavar="PROVIDER/MODEL[#VARIANT]", help="worker's OpenCode model"
    )
    attach.add_argument("--title", help="session title (defaults to the branch)")
    review = commands.add_parser(
        "review",
        help="review commits beside the worker",
        description="Run in the background from outside the worker's worktree.",
    )
    review.add_argument("branch", help="worker branch")
    review.add_argument(
        "--range",
        required=True,
        metavar="BASE..HEAD",
        help="two distinct full commit SHAs where BASE is an ancestor of HEAD "
        "(e.g. merge base with the target base branch..HEAD)",
    )
    review.add_argument("--continue", dest="resume", action="store_true", help="reuse the previous reviewer session")
    review.add_argument(
        "--verification",
        nargs=2,
        action="append",
        default=[],
        metavar=("COMMAND", "RESULT"),
        help="report a check already run; repeat for each check",
    )
    send_command = commands.add_parser(
        "send",
        help="send a brief to the worker from stdin",
        description="Send a brief from stdin.",
        epilog="Example: handoff send task < brief.md",
    )
    wait_command = commands.add_parser(
        "wait",
        help="wait for the latest send from an agy coordinator",
        description="From agy, run in the background immediately after every send to wait for it to finish or block. "
        "OpenCode coordinators receive native child results.",
    )
    diagnose_command = commands.add_parser(
        "diagnose",
        help="inspect worker activity and pending requests",
        description="Show worker and subagent activity, pending requests, and the worker's terminal snapshot.",
    )
    stop_command = commands.add_parser(
        "stop",
        help="interrupt the worker and close the review split",
        description="Interrupt the worker and reviewer and close the review split. Keep the worker and worktree.",
    )
    default_note_dirs = ", ".join(f"{directory}/" for directory in config.note_dirs)
    remove = commands.add_parser(
        "remove",
        help="remove the worktree and local branch",
        description="Run from outside the target worktree after finishing or aborting any rebase. "
        f"Copies Git-ignored files from the configured note directories (default: {default_note_dirs}) "
        "to the primary checkout and keeps the worker's OpenCode session there. "
        "Discards uncommitted changes and remaining untracked files, and refuses to lose commits.",
    )
    for command in (send_command, wait_command, diagnose_command, stop_command):
        command.add_argument("branch", help="worker branch")
    remove.add_argument("branch", help="handoff branch")
    answer = commands.add_parser("answer", help="answer an OpenCode permission or form")
    answer.add_argument("branch", help="worker branch")
    answer.add_argument("request_id", help="pending request ID from diagnose")
    answer.add_argument(
        "reply",
        choices=("once", "reject", "submit", "cancel"),
        help="once or reject for permissions; submit or cancel for forms. "
        "Submit reads a JSON object of field values from stdin.",
    )
    answer.add_argument("--message", help="optional message for reject or cancel")
    return parser


def _coordinator(run: Runner, env: Env, backend: Backend | None) -> tuple[Backend, dict[str, str]]:
    herdr = bool(env.get("HC_TERMINAL_ID"))
    rex = env.get("TERM_PROGRAM") == "rex" and bool(env.get("REX_BLOCK"))
    if backend is None and herdr == rex:
        raise HandoffError("could not select a backend; pass --backend herdr or --backend rex")
    backend = backend or ("herdr" if herdr else "rex")
    if sid := env.get("OPENCODE_SESSION_ID", ""):
        session(run, env, sid)
        return backend, {"session_id": sid}
    if conversation := env.get("ANTIGRAVITY_CONVERSATION_ID", ""):
        return backend, {"coordinator": "agy", "conversation_id": conversation}
    raise HandoffError("set OPENCODE_SESSION_ID or ANTIGRAVITY_CONVERSATION_ID")


def _open(run: Runner, env: Env, args: argparse.Namespace, primary: Path, common: Path) -> dict[str, object]:
    if args.pr is not None and args.base is not None:
        raise HandoffError("--base cannot be used with --pr")
    pr = read_pr(run, env, primary, args.pr) if args.pr is not None else None
    branch = branch_name(run, env, primary, pr.branch if pr else args.branch)
    origin = (
        PrOrigin(pr=args.pr)
        if pr
        else BranchOrigin(base=branch_name(run, env, primary, args.base) if args.base is not None else None)
    )
    path = common / "handoff" / f"{branch}.json"
    saved = read_json(path, TypeAdapter(Handle))
    attach = args.command == "open"
    if saved is not None and (not attach or not isinstance(saved, BareHandle) or saved.branch != branch):
        raise HandoffError(f"a handoff already exists at {path}")
    coordinator = _coordinator(run, env, args.backend) if attach else None
    slug = re.sub(r"[^\w.-]+", "-", branch).strip("-") or "branch"
    tree = saved.worktree if saved else Path(env["HOME"]) / ".herdr" / "worktrees" / primary.name / slug
    bare = BareHandle(branch=branch, worktree=tree, origin=origin)
    start = prepare_worktree(run, env, primary, bare, saved, pr)
    if saved is None:
        save_json(path, bare)
    result: dict[str, object] = {
        "branch": branch,
        "worktree": str(tree),
        "from": f"{start.source} {start.head}",
        "start_sha": start.head,
        "base": {"branch": start.base, "sha": start.base_sha},
        "review": {"merge_base": start.merge_base},
    }
    if coordinator is None:
        return result
    backend, identity = coordinator
    opencode = executable(env)
    parent = identity.get("session_id")
    native = parent is not None
    sid = create_session(run, env, tree, args.title or branch, parent=parent)
    try:
        argv = [opencode, *(["mini"] if native else []), "--session", sid]
        if native:
            move_session(run, env, sid, tree)
        if model := args.model:
            set_session_model(run, env, sid, model)
            if native:
                variant = f"#{model.variant}" if model.variant else ""
                argv.extend(["--model", f"{model.provider_id}/{model.id}{variant}"])
        placement = open_pane(run, env, backend, tree, branch, argv)
        worker = WorkerHandle(
            kind="native" if native else "external",
            branch=branch,
            worktree=tree,
            placement=placement,
            worker_session_id=sid,
        )
        try:
            save_json(path, worker)
        except OSError:
            close_pane(run, env, placement)
            raise
    except (HandoffError, OSError, ValidationError) as error:
        raise HandoffError(f"{error}; kept worktree {tree} and OpenCode session {sid}") from error
    owner = (
        {"coordinator_session_id": parent}
        if native
        else {"coordinator": "agy", "coordinator_conversation_id": identity["conversation_id"], "worker": "opencode"}
    )
    return {**result, **owner, "backend": backend, "worker_session_id": sid, **placement.model_dump(mode="json")}


def _review(
    run: Runner,
    env: Env,
    args: argparse.Namespace,
    worker: WorkerHandle,
    path: Path,
    pause: Callable[[float], None],
) -> dict[str, object]:
    tree, scope = worker.worktree, args.range
    verify_range(run, env, tree, scope, args.verification)
    executable(env)
    if not pane_live(run, env, worker.placement):
        raise HandoffError("worker pane is not live in its saved space or window")
    saved = read_json(path, TypeAdapter(ReviewSession))
    if args.resume:
        if not saved:
            raise HandoffError("no saved reviewer; run review without --continue")
        sid = session(run, env, saved.session_id).id
    else:
        if saved:
            stop(run, env, saved.session_id)
        sid = create_session(run, env, tree, f"Review {worker.branch}")
    if not args.resume or not saved or not split_live(run, env, worker.placement, saved.split):
        split = open_split(run, env, tree, worker.placement, sid, saved.split if saved else None)
        saved = ReviewSession(session_id=sid, split=split)
        try:
            save_json(path, saved)
        except OSError:
            close_split(run, env, worker.placement, split)
            raise
    guidance = next(
        (p for p in (tree / "REVIEW.md", Path(__file__).resolve().parents[6] / "REVIEW.md") if p.is_file()), None
    )
    checks = "\n".join(f"- `{command}`: {result}" for command, result in args.verification) or "- None"
    prompt = f"Review `{scope}` in {tree} (run git there).\n\n"
    if guidance:
        prompt += f"Read `{guidance}` and base your review on it.\n\n"
    sent = send(run, env, sid, prompt + f"Verifications already run (do not repeat):\n{checks}")
    result = wait(run, env, sid, sent, pause, partial(json_matches, path, saved))
    if result["kind"] != "completed" or not result["report"]:
        raise HandoffError(f"reviewer {sid} did not produce a report: {result.get('error', result['kind'])}")
    reminder = (
        "This reviewer report and green CI do not replace your own cold review. "
        f"Before reporting ready, read the full diff and changed files for {scope} in {tree}"
    )
    if guidance is not None:
        reminder += f" against {guidance}"
    return {"branch": worker.branch, "range": scope, "report": result["report"], "reminder": f"{reminder}."}


def _close_review(run: Runner, env: Env, worker: WorkerHandle, path: Path, review: ReviewSession | None) -> None:
    if review:
        close_split(run, env, worker.placement, review.split)
        path.unlink()


def _prune_worker_dirs(folder: Path, workers_dir: Path) -> None:
    while folder != workers_dir:
        try:
            folder.rmdir()
        except FileNotFoundError:
            pass
        except OSError as error:
            if error.errno in (ENOTEMPTY, EEXIST):
                return
            raise
        folder = folder.parent


def _interrupt_worker(run: Runner, env: Env, worker: WorkerHandle, folder: Path) -> tuple[bool, ReviewSession | None]:
    review = read_json(folder / "review.json", TypeAdapter(ReviewSession))
    if review:
        stop(run, env, review.session_id)
    stopped = stop(run, env, worker.worker_session_id)
    (folder / "last-send.json").unlink(missing_ok=True)
    return stopped, review


def _remove(
    run: Runner, env: Env, primary: Path, handle: Handle, folder: Path, note_dirs: tuple[str, ...]
) -> dict[str, object]:
    stopped, review = False, None
    if isinstance(handle, WorkerHandle):
        stopped, review = _interrupt_worker(run, env, handle, folder)
    stale = verify_removal(run, env, primary, handle)
    first_dir, *other_dirs = note_dirs
    notes = copy_notes(run, env, primary, handle, first_dir, *other_dirs)
    kept: dict[str, object] = {}
    if isinstance(handle, WorkerHandle):
        move_session(run, env, handle.worker_session_id, primary)
        _close_review(run, env, handle, folder / "review.json", review)
        close_pane(run, env, handle.placement)
        kept = {"session_kept": handle.worker_session_id, "session_directory": str(primary), "interrupted": stopped}
    delete_worktree(run, env, primary, handle, stale)
    return {
        "worktree": str(handle.worktree),
        "branch_deleted": handle.branch,
        "remote_ref_dropped": bool(stale),
        **notes,
        **kept,
    }


def _observe_worker(
    run: Runner,
    env: Env,
    args: argparse.Namespace,
    handle: WorkerHandle,
    folder: Path,
    pause: Callable[[float], None],
) -> dict[str, object]:
    sid = handle.worker_session_id
    if args.command == "review":
        return _review(run, env, args, handle, folder / "review.json", pause)
    if args.command == "wait":
        if handle.kind == "native":
            raise HandoffError("OpenCode coordinators receive native child results")
        path = folder / "last-send.json"
        sent = read_json(path, TypeAdapter(LastSend))
        if sent is None:
            raise HandoffError("no saved send; use send before wait")
        current = partial(json_matches, path, sent)
        return {"branch": handle.branch, **wait(run, env, sid, sent, pause, current)}
    placement = handle.placement
    info = diagnose(run, env, sid)
    info["screen"] = capture_screen(run, env, placement)
    if isinstance(placement, HerdrPlacement):
        info["terminal_live"] = terminal_live(run, env, placement.terminal)
    return info


def _request_reply(request_id: str, action: _ReplyAction, message: str | None, stdin: TextIO) -> RequestReply:
    if message is not None and action in ("once", "submit"):
        raise HandoffError("--message goes with reject or cancel")
    match action:
        case "once":
            return AllowPermission(request_id=request_id)
        case "reject":
            return RejectPermission(request_id=request_id, message=message)
        case "submit":
            values = TypeAdapter(dict[str, JsonValue]).validate_json(stdin.read())
            return SubmitForm(request_id=request_id, answer=values)
        case "cancel":
            return CancelForm(request_id=request_id, message=message)


def _message_worker(
    run: Runner, env: Env, args: argparse.Namespace, handle: WorkerHandle, folder: Path, stdin: TextIO
) -> dict[str, object]:
    if args.command == "send":
        send_path = folder / "last-send.json" if handle.kind == "external" else None
        sent = send(run, env, handle.worker_session_id, stdin.read(), send_path)
        return {"message_id": sent.message_id}
    response = _request_reply(args.request_id, args.reply, args.message, stdin)
    reply = answer(run, env, handle.worker_session_id, response)
    return {"branch": handle.branch, **reply}


def _dispatch(
    run: Runner,
    env: Env,
    args: argparse.Namespace,
    stdin: TextIO,
    pause: Callable[[float], None],
    config: HandoffConfig,
) -> dict[str, object]:
    checkout, common, primary = resolve_checkout(run, env, args.cwd / args.repo)
    if args.command == "check":
        backend, coordinator = _coordinator(run, env, args.backend)
        return {"backend": backend, "checkout": str(checkout), **coordinator}
    if args.command in ("open", "worktree"):
        return _open(run, env, args, primary, common)
    branch = branch_name(run, env, checkout, args.branch)
    path = common / "handoff" / f"{branch}.json"
    handle = read_json(path, TypeAdapter(Handle))
    if not handle or handle.branch != branch:
        raise HandoffError(f"no matching handoff for {branch} at {path}")
    if args.command in ("review", "remove") and any(
        directory.resolve().is_relative_to(handle.worktree.resolve()) for directory in (args.cwd, checkout)
    ):
        raise HandoffError(f"run {args.command} outside {handle.worktree}")
    workers_dir = common / "handoff" / ".workers"
    folder = workers_dir / branch / ".state"
    if args.command == "remove":
        result = _remove(run, env, primary, handle, folder, config.note_dirs)
        path.unlink()
        _prune_worker_dirs(folder, workers_dir)
        return result
    if not isinstance(handle, WorkerHandle):
        raise HandoffError(f"{branch} has no worker; use open to attach one")
    match args.command:
        case "stop":
            stopped, review = _interrupt_worker(run, env, handle, folder)
            _close_review(run, env, handle, folder / "review.json", review)
            return {"interrupted": stopped}
        case "send" | "answer":
            return _message_worker(run, env, args, handle, folder, stdin)
        case _:
            return _observe_worker(run, env, args, handle, folder, pause)


def run_cli(
    invocation: Invocation,
    run: Runner,
    env: Env,
    streams: StandardStreams,
    pause: Callable[[float], None],
) -> int:
    """Run a command using the caller's streams, environment and effects."""
    try:
        args = _parser(invocation.config).parse_args(invocation.argv, namespace=argparse.Namespace(cwd=invocation.cwd))
        result = _dispatch(run, env, args, streams.stdin, pause, invocation.config)
        print(json.dumps(result, indent=2), file=streams.stdout)
    except (HandoffError, OSError, ValueError) as error:
        print(json.dumps({"error": str(error)}), file=streams.stderr)
        return 1
    return 0


def main() -> None:
    """Run the console command with the caller's environment and streams."""
    sys.exit(
        run_cli(
            Invocation(argv=sys.argv[1:], cwd=Path.cwd()),
            run_process,
            os.environ,
            StandardStreams(sys.stdin, sys.stdout, sys.stderr),
            sleep,
        )
    )
