#!/usr/bin/env -S uv run --no-project --script
# /// script
# requires-python = ">=3.14"
# dependencies = ["pydantic"]
# ///
"""Prepare a handoff worktree, run a worker in Herdr or Rex, or review its commits.

Run from the coordinator's repository checkout. Worktree creates a branch and worktree; open starts a worker and a
pane, adopting a worktree already prepared for that target. Remove preserves notes, refuses loss of commits and
discards uncommitted changes and untracked files. Handles live in the git common dir.
OpenCode coordinators use child sessions, native replies and a five-minute watch. Agy coordinators use top-level
OpenCode or interactive agy workers and run wait as a background command.

Worktree, open, track and remove keep one row per handoff in the tracking issue, when one is configured.
Split runs a command beside the worker. Review opens a Leaf diff on two exact commit SHAs and prints the headless
reviewer's report.

Usage: uv run --no-project --script handoff.py open task --recipe new-change [--worker opencode|agy] [--model <id>]

Every command prints JSON. Refusals and command failures print {"error": ...} on stderr and exit 1.
Requires git, gh, the selected worker CLI and hc or rex; starts no servers and changes no installed configuration.
"""

import argparse
import json
import os
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, get_args

import actions
import git_ops
from models import (
    BranchTarget,
    Environment,
    FormCancel,
    FormSubmit,
    HandoffError,
    HandoffRecipe,
    HandoffStage,
    HandoffTarget,
    PermissionOnce,
    PermissionReject,
    PullRequestTarget,
    RequestReply,
    ReviewRequest,
    SplitDirection,
)
from processes import Commands
from services import Services
from workers import WaitTiming


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    commands_parser = parser.add_subparsers(dest="command", required=True)
    check_parser = commands_parser.add_parser("check", help="detect app and coordinator; changes nothing")
    open_parser = commands_parser.add_parser("open", help="prepare a branch and open its worker")
    worktree_parser = commands_parser.add_parser("worktree", help="prepare a worktree without a worker or pane")
    for command_parser in (check_parser, open_parser):
        command_parser.add_argument("--backend", choices=["herdr", "rex"], help="override app detection")
    for command_parser in (open_parser, worktree_parser):
        target = command_parser.add_mutually_exclusive_group(required=True)
        target.add_argument("branch", nargs="?", help="new branch from origin's default branch")
        target.add_argument("--pr", type=int, help="use this PR's head branch")
    open_parser.add_argument("--title", default="", help="worker session title (default: branch)")
    open_parser.add_argument("--worker", choices=["opencode", "agy"], default="opencode", help="worker CLI")
    open_parser.add_argument("--model", help="OpenCode: provider/model[#variant]; agy: exact ID from agy models")
    recipes = get_args(HandoffRecipe.__value__)
    open_parser.add_argument("--recipe", required=True, choices=recipes, help="the skill's recipe for this task")
    open_parser.add_argument("--issue", type=int, help="the GitHub issue the task works on")
    track_parser = commands_parser.add_parser("track", help="update the handoff's row in the tracking issue")
    track_parser.add_argument("branch")
    track_parser.add_argument("--recipe", choices=recipes, help="required when the issue has no row for the branch")
    track_parser.add_argument("--pr", type=int)
    track_parser.add_argument("--issue", type=int)
    track_parser.add_argument("--stage", choices=get_args(HandoffStage.__value__))
    split_parser = commands_parser.add_parser(
        "split",
        help="run a command beside the worker without moving focus",
        usage="%(prog)s <branch> [--direction right|down] -- <cmd...>",
    )
    split_parser.add_argument("branch")
    split_parser.add_argument("--direction", choices=get_args(SplitDirection.__value__), default="right")
    review_parser = commands_parser.add_parser("review", help="run a fresh reviewer; run as a background command")
    review_parser.add_argument("branch")
    review_parser.add_argument(
        "--range",
        required=True,
        metavar="MERGE_BASE..HEAD",
        help="two full 40-character commit SHAs from git merge-base origin/<base> HEAD and git rev-parse HEAD",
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
    cli_args = sys.argv[1:]
    split_argv: list[str] = []
    if cli_args[:1] == ["split"] and "--" in cli_args:
        separator = cli_args.index("--")
        cli_args, split_argv = cli_args[:separator], cli_args[separator + 1 :]
    args = parser.parse_args(cli_args)
    try:
        variables = dict(os.environ)
        commands = Commands(environment=variables)
        checkout = Path(commands.run(["git", "rev-parse", "--show-toplevel"]))
        common = Path(
            commands.run(["git", "-C", str(checkout), "rev-parse", "--path-format=absolute", "--git-common-dir"])
        )
        tracker_file = checkout / ".agents" / "skills" / "handoff" / "tracker.json"
        env = Environment.from_values(checkout, common, Path.home(), Path(__file__).resolve(), variables, tracker_file)
        services = Services.from_environment(commands, env)
        today = datetime.now(UTC).date()
        timing = WaitTiming(pause=time.sleep, now=time.monotonic)
        if args.command not in ("check", "open", "worktree"):
            git_ops.validate_branch(commands, args.branch)
        result: dict[str, Any]
        match args.command:
            case "check":
                result = {**actions.check(env, services, args.backend).to_json(), "checkout": str(checkout)}
            case "open":
                result = actions.open_worker(
                    env,
                    services,
                    args.backend,
                    handoff_target(args.branch, args.pr),
                    args.title,
                    args.worker,
                    args.model,
                    args.recipe,
                    args.issue,
                    today,
                )
            case "worktree":
                result = actions.open_worktree(env, services, handoff_target(args.branch, args.pr), today)
            case "track":
                result = actions.track(env, services, today, args.branch, args.recipe, args.pr, args.issue, args.stage)
            case "split":
                result = actions.split(env, services, args.branch, split_argv, direction=args.direction)
            case "review":
                result = actions.review(
                    env, services, args.branch, ReviewRequest.from_cli(args.range, args.verification)
                )
            case "send":
                result = actions.send(env, services, timing, args.branch, sys.stdin.read())
            case "answer":
                result = actions.answer(
                    env, services, timing, args.branch, args.request_id, request_reply(args.reply, args.message)
                )
            case "watch":
                result = actions.watch(env, services, args.branch)
            case "unwatch":
                result = actions.unwatch(env, services, args.branch)
            case "notify":
                result = actions.notify(env, services, timing, args.branch)
            case "wait":
                result = actions.wait(env, services, timing, args.branch)
            case "diagnose":
                result = actions.diagnose(env, services, timing, args.branch)
            case "stop":
                result = actions.stop(env, services, timing, args.branch)
            case "remove":
                result = actions.remove(env, services, timing, args.branch)
            case _:
                parser.error(f"unknown command {args.command}")
    except (HandoffError, OSError, argparse.ArgumentTypeError) as error:
        print(json.dumps({"error": str(error)}), file=sys.stderr)
        sys.exit(1)
    print(json.dumps(result, indent=2))


def handoff_target(branch: str, pr: int | None) -> HandoffTarget:
    if pr is None:
        return BranchTarget(branch=branch)
    if pr <= 0:
        raise HandoffError("--pr requires a positive PR number")
    return PullRequestTarget(number=pr)


def request_reply(reply: str, message: str | None) -> RequestReply:
    match reply:
        case "reject":
            return PermissionReject(message=message)
        case "cancel":
            return FormCancel(message=message)
        case "once" | "submit" if message is not None:
            raise HandoffError(f"--message goes with reject or cancel; OpenCode passes on no message with {reply}")
        case "once":
            return PermissionOnce()
        case "submit":
            return FormSubmit.from_text(sys.stdin.read())
        case _:
            raise argparse.ArgumentTypeError(f"unknown reply {reply}")


if __name__ == "__main__":
    main()
