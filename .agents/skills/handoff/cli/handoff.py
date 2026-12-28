#!/usr/bin/env -S uv run --no-project --script
# /// script
# requires-python = ">=3.14"
# dependencies = ["pydantic"]
# ///
"""Prepare a handoff worktree, run a worker in Herdr or Rex, or review its commits.

Commands can create or remove branches and worktrees, manage worker sessions and panes, and update a configured GitHub
tracking issue. Requires uv, git, gh, and for worker commands the selected worker CLI and hc or rex.

From the primary dotfiles checkout:
    .agents/skills/handoff/cli/handoff.py --repo ../evals open update-evals --recipe new-change
"""

import argparse
import json
import os
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import get_args

from pydantic import JsonValue, TypeAdapter, ValidationError

import git_ops
from actions import Handoff, WorktreeOnly
from models import Environment, HandoffError
from review import ReviewRequest
from services import Commands, GitHub, OpenCode
from tracker import Recipe, Stage, track
from workers import AgyWorker, NativeOpenCode, Reply, Timing, Watches


def _reply(args: argparse.Namespace) -> Reply:
    if args.reply in ("once", "submit") and args.message is not None:
        raise HandoffError(f"--message goes with reject or cancel; OpenCode passes on no message with {args.reply}")
    answer = {}
    if args.reply == "submit":
        try:
            answer = TypeAdapter[dict[str, JsonValue]](dict[str, JsonValue]).validate_json(sys.stdin.read())
        except ValidationError as error:
            raise HandoffError("form answer on stdin must be a JSON object of field values by key") from error
    return Reply(decision=args.reply, message=args.message, answer=answer)


def _dispatch(context: Handoff, args: argparse.Namespace) -> dict[str, object]:
    env = context.env
    match args.command:
        case "check":
            return {**context.check(args.backend).fields(), "checkout": str(env.checkout)}
        case "worktree":
            return context.open_worktree(args.branch, args.base, args.pr)
        case "open":
            return context.open_worker(
                args.branch,
                args.base,
                args.pr,
                recipe=args.recipe,
                issue=args.issue,
                backend=args.backend,
                kind=args.worker,
                model=args.model,
                title=args.title,
            )
    branch = git_ops.branch_name(context.commands, args.branch)
    if args.command == "track":
        return track(context.github, env.require(branch), context.today, args.recipe, args.pr, args.issue, args.stage)
    request = ReviewRequest.parse(args.range, args.verification) if args.command == "review" else None
    reply = _reply(args) if args.command == "answer" else None
    handle = env.load(branch, missing_ok=args.command in ("notify", "unwatch"))
    if handle is None:
        return {"deleted_watches": Watches(context.api, env.handle_path(branch)).delete()}
    runtime = context.bind(handle)
    if args.command == "remove":
        return context.remove(runtime)
    if isinstance(runtime, WorktreeOnly):
        raise HandoffError(f"{branch} has no worker; use open to attach one, or use track or remove")
    worker = runtime.worker
    match args.command:
        case "send":
            return worker.send(sys.stdin.read())
        case "diagnose":
            return worker.diagnostic()
        case "stop":
            return runtime.stop()
        case "unwatch":
            return {"deleted_watches": worker.unwatch()}
        case "review":
            assert request is not None
            return dict(runtime.review(context, request, resume=args.resume))
        case "watch" | "notify":
            if not isinstance(worker, NativeOpenCode):
                raise HandoffError("agy coordinators use `wait <branch>` as a background command")
            return (
                worker.watch(env.checkout, env.cli_path, branch) if args.command == "watch" else worker.notify(branch)
            )
        case "wait":
            if isinstance(worker, NativeOpenCode):
                raise HandoffError(
                    "OpenCode coordinators receive native background results; `wait` is for agy coordinators"
                )
            return {"branch": branch, **worker.wait()}
        case "answer":
            if isinstance(worker, AgyWorker):
                raise HandoffError("answer replies to OpenCode workers; answer an agy worker's prompts in its pane")
            assert reply is not None
            return {"branch": branch, **worker.answer(args.request_id, reply)}
        case _:
            raise HandoffError(f"unknown command {args.command}")


def main() -> None:
    """Parse input, execute a handoff, and print its public JSON result."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("--repo", type=Path, default=Path("."), metavar="PATH", help="target checkout (default: .)")
    commands_parser = parser.add_subparsers(dest="command", required=True)
    check_parser = commands_parser.add_parser("check", help="detect app and coordinator; changes nothing")
    open_parser = commands_parser.add_parser("open", help="prepare a branch and open its worker")
    worktree_parser = commands_parser.add_parser("worktree", help="prepare a worktree without a worker or pane")
    for command_parser in (check_parser, open_parser):
        command_parser.add_argument("--backend", choices=["herdr", "rex"], help="override app detection")
    for command_parser in (open_parser, worktree_parser):
        target = command_parser.add_mutually_exclusive_group(required=True)
        target.add_argument("branch", nargs="?", help="new branch (defaults to starting from origin's default branch)")
        target.add_argument("--pr", type=int, help="use this PR's head branch")
        command_parser.add_argument(
            "--base",
            metavar="BRANCH",
            help="start a new branch from local BRANCH or origin/BRANCH; cannot use with --pr",
        )
    open_parser.add_argument("--title", default="", help="worker session title (default: branch)")
    open_parser.add_argument("--worker", choices=["opencode", "agy"], default="opencode", help="worker CLI")
    open_parser.add_argument("--model", help="OpenCode: provider/model[#variant]; agy: exact ID from agy models")
    recipes = get_args(Recipe.__value__)
    open_parser.add_argument("--recipe", required=True, choices=recipes, help="the skill's recipe for this task")
    open_parser.add_argument("--issue", type=int, help="the GitHub issue the task works on")
    track_parser = commands_parser.add_parser("track", help="update the handoff's row in the tracking issue")
    track_parser.add_argument("branch")
    track_parser.add_argument("--recipe", choices=recipes, help="required when the issue has no row for the branch")
    track_parser.add_argument("--pr", type=int)
    track_parser.add_argument("--issue", type=int)
    track_parser.add_argument("--stage", choices=get_args(Stage.__value__))
    review_parser = commands_parser.add_parser(
        "review", help="run a reviewer beside the worker and wait for its report"
    )
    review_parser.add_argument("branch")
    review_parser.add_argument("--continue", dest="resume", action="store_true", help="reuse the last reviewer session")
    review_parser.add_argument(
        "--range",
        required=True,
        metavar="MERGE_BASE..HEAD",
        help="two full 40-character commit SHAs from git merge-base <base-ref> HEAD and git rev-parse HEAD",
    )
    review_parser.add_argument(
        "--verification",
        nargs=2,
        action="append",
        default=[],
        metavar=("COMMAND", "RESULT"),
        help="a check already run and its result; repeat for each",
    )
    for name, help_text in (
        ("send", "send the markdown message on stdin"),
        ("watch", "OpenCode: watch blocked or persistently queued workers every five minutes"),
        ("unwatch", "delete the watch"),
        ("notify", "run by an OpenCode watch"),
        ("wait", "agy: wait for a turn result, block, failure or exit; run as a background command"),
        ("diagnose", "read worker state, subagents and screen"),
        ("stop", "stop an OpenCode watch and interrupt work; leave the pane and worktree"),
        (
            "remove",
            "keep notes and remove the worktree and any worker; discards uncommitted changes and untracked files",
        ),
    ):
        commands_parser.add_parser(name, help=help_text).add_argument("branch")
    answer_parser = commands_parser.add_parser(
        "answer", help="OpenCode: reply to a pending permission request or form of the worker or a subagent"
    )
    answer_parser.add_argument("branch")
    answer_parser.add_argument("request_id", help="the request's id, as diagnose prints it")
    answer_parser.add_argument(
        "reply",
        choices=["once", "reject", "submit", "cancel"],
        help="once or reject a permission; submit a form with its JSON answer on stdin, or cancel it",
    )
    answer_parser.add_argument("--message", help="with reject or cancel: a note passed on to the asker")
    args = parser.parse_args()
    try:
        cwd = Path.cwd()
        variables = dict(os.environ)
        commands = Commands(environment=variables)
        checkout = Path(commands.run(["git", "-C", str(args.repo), "rev-parse", "--show-toplevel"]))
        common = Path(
            commands.run(["git", "-C", str(checkout), "rev-parse", "--path-format=absolute", "--git-common-dir"])
        )
        context = Handoff(
            Environment(checkout, cwd, common, Path.home(), Path(__file__).resolve()),
            commands,
            GitHub(commands, checkout),
            OpenCode(commands),
            Timing(time.sleep, time.monotonic),
            datetime.now(UTC).date(),
        )
        result = _dispatch(context, args)
    except (HandoffError, OSError) as error:
        print(json.dumps({"error": str(error)}), file=sys.stderr)
        sys.exit(1)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
