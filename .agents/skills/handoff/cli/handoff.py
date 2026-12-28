#!/usr/bin/env -S uv run --no-project --script
# /// script
# requires-python = ">=3.14"
# dependencies = ["pydantic"]
# ///
"""Run an OpenCode worker in a Git worktree with Herdr or Rex. Requires uv, git, gh and OpenCode."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from errno import EEXIST, ENOTEMPTY
from functools import partial
from pathlib import Path
from time import sleep
from typing import TYPE_CHECKING

from pydantic import BaseModel, TypeAdapter, ValidationError

import apps
import git_ops as git
import models
import runtime
import workers
from models import Backend, HandoffError, Split
from runtime import Env, Runner, read_json, save_json

if TYPE_CHECKING:
    from collections.abc import Callable
    from typing import TextIO


class ReviewSession(BaseModel, frozen=True, extra="forbid"):
    """A reviewer session and its split beside the worker."""

    session_id: str
    split: Split


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__, epilog="Example: ./handoff.py open feature --base main")
    parser.add_argument("--repo", type=Path, default=Path(), help="target checkout")
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("check", help="detect the backend and coordinator")
    attach = commands.add_parser("open", help="attach a worker, creating or adopting a worktree")
    bare = commands.add_parser("worktree", help="create a worktree without a worker")
    for command in (check, attach):
        command.add_argument("--backend", choices=("herdr", "rex"))
    for command in (attach, bare):
        target = command.add_mutually_exclusive_group(required=True)
        target.add_argument("branch", nargs="?")
        target.add_argument("--pr", type=int)
        command.add_argument("--base", help="base branch (without --pr)")
    attach.add_argument("--model", type=workers.ModelId.parse, metavar="PROVIDER/MODEL[#VARIANT]")
    attach.add_argument("--title", help="session title (defaults to the branch)")
    review = commands.add_parser("review", help="review commits beside the worker")
    review.add_argument("branch")
    review.add_argument("--range", required=True, metavar="BASE..HEAD")
    review.add_argument("--continue", dest="resume", action="store_true")
    review.add_argument("--verification", nargs=2, action="append", default=[], metavar=("COMMAND", "RESULT"))
    for name in ("send", "wait", "diagnose", "stop", "remove"):
        commands.add_parser(name).add_argument("branch")
    answer = commands.add_parser("answer", help="answer an OpenCode permission or form")
    answer.add_argument("branch")
    answer.add_argument("request_id")
    answer.add_argument("reply", choices=("once", "reject", "submit", "cancel"))
    answer.add_argument("--message")
    return parser


def _coordinator(run: Runner, env: Env, backend: Backend | None) -> tuple[Backend, dict[str, str]]:
    herdr = bool(env.get("HC_TERMINAL_ID"))
    rex = env.get("TERM_PROGRAM") == "rex" and bool(env.get("REX_BLOCK"))
    if backend is None and herdr == rex:
        raise HandoffError("could not select a backend; pass --backend herdr or --backend rex")
    backend = backend or ("herdr" if herdr else "rex")
    if sid := env.get("OPENCODE_SESSION_ID", ""):
        workers.session(run, env, sid)
        return backend, {"session_id": sid}
    if conversation := env.get("ANTIGRAVITY_CONVERSATION_ID", ""):
        return backend, {"coordinator": "agy", "conversation_id": conversation}
    raise HandoffError("set OPENCODE_SESSION_ID or ANTIGRAVITY_CONVERSATION_ID")


def _open(run: Runner, env: Env, args: argparse.Namespace, primary: Path, common: Path) -> dict[str, object]:
    if args.pr is not None and args.base is not None:
        raise HandoffError("--base cannot be used with --pr")
    pr = git.read_pr(run, env, primary, args.pr) if args.pr is not None else None
    branch = git.branch_name(run, env, primary, pr.branch if pr else args.branch)
    origin = (
        models.PrOrigin(pr=args.pr)
        if pr
        else models.BranchOrigin(base=git.branch_name(run, env, primary, args.base) if args.base is not None else None)
    )
    path = common / "handoff" / f"{branch}.json"
    saved = read_json(path, TypeAdapter(models.Handle))
    attach = args.command == "open"
    if saved is not None and (not attach or not isinstance(saved, models.BareHandle) or saved.branch != branch):
        raise HandoffError(f"a handoff already exists at {path}")
    coordinator = _coordinator(run, env, args.backend) if attach else None
    slug = re.sub(r"[^\w.-]+", "-", branch).strip("-") or "branch"
    tree = saved.worktree if saved else Path(env["HOME"]) / ".herdr" / "worktrees" / primary.name / slug
    bare = models.BareHandle(branch=branch, worktree=tree, origin=origin)
    start = git.prepare_worktree(run, env, primary, bare, saved, pr)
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
    executable = apps.executable(env)
    parent = identity.get("session_id")
    native = parent is not None
    sid = workers.create_session(run, env, tree, args.title or branch, parent=parent)
    try:
        argv = [executable, *(["mini"] if native else []), "--session", sid]
        if native:
            workers.api(run, env, "post", f"/api/session/{sid}/move", {"directory": str(tree)})
        if model := args.model:
            payload = {"model": model.model_dump(by_alias=True, exclude_none=True)}
            workers.api(run, env, "post", f"/api/session/{sid}/model", payload)
            if native:
                variant = f"#{model.variant}" if model.variant else ""
                argv.extend(["--model", f"{model.provider_id}/{model.id}{variant}"])
        placement = apps.open_pane(run, env, backend, tree, branch, argv)
        worker = models.WorkerHandle(
            kind="native" if native else "external",
            branch=branch,
            worktree=tree,
            placement=placement,
            worker_session_id=sid,
        )
        try:
            save_json(path, worker)
        except OSError:
            apps.close_pane(run, env, placement)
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
    worker: models.WorkerHandle,
    path: Path,
    pause: Callable[[float], None],
) -> dict[str, object]:
    tree, scope = worker.worktree, args.range
    git.verify_range(run, env, tree, scope, args.verification)
    apps.executable(env)
    if not apps.pane_live(run, env, worker.placement):
        raise HandoffError("worker pane is not live in its saved space or window")
    saved = read_json(path, TypeAdapter(ReviewSession))
    if args.resume:
        if not saved:
            raise HandoffError("no saved reviewer; run review without --continue")
        sid = workers.session(run, env, saved.session_id).id
    else:
        if saved:
            workers.stop(run, env, saved.session_id)
        sid = workers.create_session(run, env, tree, f"Review {worker.branch}")
    if not args.resume or not saved or not apps.split_live(run, env, worker.placement, saved.split):
        split = apps.open_split(run, env, tree, worker.placement, sid, saved.split if saved else None)
        saved = ReviewSession(session_id=sid, split=split)
        try:
            save_json(path, saved)
        except OSError:
            apps.close_split(run, env, worker.placement, split)
            raise
    guidance = next(
        (p for p in (tree / "REVIEW.md", Path(__file__).resolve().parents[4] / "REVIEW.md") if p.is_file()), None
    )
    checks = "\n".join(f"- `{command}`: {result}" for command, result in args.verification) or "- None"
    prompt = f"Review `{scope}` in {tree} (run git there).\n\n"
    if guidance:
        prompt += f"Read `{guidance}` and base your review on it.\n\n"
    sent = workers.send(run, env, sid, prompt + f"Verifications already run (do not repeat):\n{checks}")
    result = workers.wait(run, env, sid, sent, pause, partial(runtime.json_matches, path, saved))
    if result["kind"] != "completed" or not result["report"]:
        raise HandoffError(f"reviewer {sid} did not produce a report: {result.get('error', result['kind'])}")
    return {"branch": worker.branch, "range": scope, "report": result["report"]}


def _close_review(run: Runner, env: Env, worker: models.WorkerHandle, path: Path, review: ReviewSession | None) -> None:
    if review:
        apps.close_split(run, env, worker.placement, review.split)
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


def _stop_or_remove(
    run: Runner, env: Env, primary: Path, handle: models.Handle, folder: Path, command: str
) -> dict[str, object]:
    review_path = folder / "review.json"
    stopped, review = False, None
    if isinstance(handle, models.WorkerHandle):
        review = read_json(review_path, TypeAdapter(ReviewSession))
        if review:
            workers.stop(run, env, review.session_id)
        stopped = workers.stop(run, env, handle.worker_session_id)
        (folder / "last-send.json").unlink(missing_ok=True)
        if command == "stop":
            _close_review(run, env, handle, review_path, review)
            return {"interrupted": stopped}
    stale = git.verify_removal(run, env, primary, handle)
    notes = git.copy_notes(run, env, primary, handle)
    kept: dict[str, object] = {}
    if isinstance(handle, models.WorkerHandle):
        workers.api(run, env, "post", f"/api/session/{handle.worker_session_id}/move", {"directory": str(primary)})
        _close_review(run, env, handle, review_path, review)
        apps.close_pane(run, env, handle.placement)
        kept = {"session_kept": handle.worker_session_id, "session_directory": str(primary), "interrupted": stopped}
    git.delete_worktree(run, env, primary, handle, stale)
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
    handle: models.WorkerHandle,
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
        sent = read_json(path, TypeAdapter(workers.LastSend))
        if sent is None:
            raise HandoffError("no saved send; use send before wait")
        current = partial(runtime.json_matches, path, sent)
        return {"branch": handle.branch, **workers.wait(run, env, sid, sent, pause, current)}
    placement = handle.placement
    info = workers.diagnose(run, env, sid)
    info["screen"] = apps.capture_screen(run, env, placement)
    if isinstance(placement, models.HerdrPlacement):
        info["terminal_live"] = apps.terminal_live(run, env, placement.terminal)
    return info


def _message_worker(
    run: Runner, env: Env, args: argparse.Namespace, handle: models.WorkerHandle, folder: Path, stdin: TextIO
) -> dict[str, object]:
    if args.command == "send":
        send_path = folder / "last-send.json" if handle.kind == "external" else None
        sent = workers.send(run, env, handle.worker_session_id, stdin.read(), send_path)
        return {"message_id": sent.message_id}
    text = stdin.read() if args.reply == "submit" else ""
    reply = workers.answer(run, env, handle.worker_session_id, args.request_id, args.reply, args.message, text)
    return {"branch": handle.branch, **reply}


def _dispatch(
    run: Runner, env: Env, args: argparse.Namespace, cwd: Path, stdin: TextIO, pause: Callable[[float], None]
) -> dict[str, object]:
    checkout, common, primary = git.resolve_checkout(run, env, cwd / args.repo)
    if args.command == "check":
        backend, coordinator = _coordinator(run, env, args.backend)
        return {"backend": backend, "checkout": str(checkout), **coordinator}
    if args.command in ("open", "worktree"):
        return _open(run, env, args, primary, common)
    branch = git.branch_name(run, env, checkout, args.branch)
    path = common / "handoff" / f"{branch}.json"
    handle = read_json(path, TypeAdapter(models.Handle))
    if not handle or handle.branch != branch:
        raise HandoffError(f"no matching handoff for {branch} at {path}")
    if args.command in ("review", "remove") and any(
        directory.resolve().is_relative_to(handle.worktree.resolve()) for directory in (cwd, checkout)
    ):
        raise HandoffError(f"run {args.command} outside {handle.worktree}")
    workers_dir = common / "handoff" / ".workers"
    folder = workers_dir / branch / ".state"
    if args.command == "remove":
        result = _stop_or_remove(run, env, primary, handle, folder, args.command)
        path.unlink()
        _prune_worker_dirs(folder, workers_dir)
        return result
    if not isinstance(handle, models.WorkerHandle):
        raise HandoffError(f"{branch} has no worker; use open to attach one")
    match args.command:
        case "stop":
            return _stop_or_remove(run, env, primary, handle, folder, args.command)
        case "send" | "answer":
            return _message_worker(run, env, args, handle, folder, stdin)
        case _:
            return _observe_worker(run, env, args, handle, folder, pause)


# Keep each stream and external effect independently injectable at the entry point.
def run_cli(  # noqa: PLR0913, PLR0917
    argv: list[str],
    run: Runner,
    env: Env,
    cwd: Path,
    stdin: TextIO,
    stdout: TextIO,
    stderr: TextIO,
    pause: Callable[[float], None],
) -> int:
    """Run a command using the caller's streams, environment and effects."""
    try:
        result = _dispatch(run, env, _parser().parse_args(argv), cwd, stdin, pause)
        print(json.dumps(result, indent=2), file=stdout)
    except (HandoffError, OSError, ValueError) as error:
        print(json.dumps({"error": str(error)}), file=stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(
        run_cli(sys.argv[1:], runtime.run_process, os.environ, Path.cwd(), sys.stdin, sys.stdout, sys.stderr, sleep)
    )
