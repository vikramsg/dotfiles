#!/usr/bin/env -S uv run --no-project --script
# /// script
# requires-python = ">=3.14"
# dependencies = ["pydantic"]
# ///
"""Open, message, observe and remove a handoff worker in Herdr or Rex.

Run from the coordinator's repository checkout. Open creates a branch, worktree, worker and pane; remove interrupts
it, preserves notes and refuses loss of commits/dirty files unless authorized. Handles live in the git common dir.
OpenCode coordinators use child sessions, native replies and a five-minute watch. Agy coordinators use top-level
OpenCode or interactive agy workers and run wait as a background command.

Open, track and remove keep one row per handoff in the tracking issue, when one is configured. Review-scope needs
no handoff: it prints the commit range to review for any local branch.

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
from models import Environment, HandoffError, HandoffRecipe, HandoffStage
from processes import Commands
from services import Services
from workers import WaitTiming


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    commands_parser = parser.add_subparsers(dest="command", required=True)
    check_parser = commands_parser.add_parser("check", help="detect app and coordinator; changes nothing")
    open_parser = commands_parser.add_parser("open", help="prepare a branch and open its worker")
    for command_parser in (check_parser, open_parser):
        command_parser.add_argument("--backend", choices=["herdr", "rex"], help="override app detection")
    target = open_parser.add_mutually_exclusive_group(required=True)
    target.add_argument("branch", nargs="?", help="new branch from origin's default branch")
    target.add_argument("--pr", type=int, help="open this PR's head branch")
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
    for name, help_text in (
        ("send", "send the markdown message on stdin"),
        ("watch", "OpenCode: watch blocked or persistently queued workers every five minutes"),
        ("unwatch", "delete the watch"),
        ("notify", "run by an OpenCode watch"),
        ("wait", "agy: wait for a turn result, block, failure or exit; run as a background command"),
        ("diagnose", "read worker state, subagents and screen"),
        ("stop", "stop an OpenCode watch and interrupt work; leave the pane and worktree"),
        ("remove", "interrupt work, copy notes and remove worker resources"),
    ):
        commands_parser.add_parser(name, help=help_text).add_argument("branch")
    commands_parser.add_parser(
        "review-scope", help="print the review range <merge base>..<tip> of a local branch against its PR's base"
    ).add_argument("branch")
    commands_parser.choices["remove"].add_argument(
        "--force", action="store_true", help="discard changes and untracked files after commit-safety checks"
    )
    args = parser.parse_args()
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
        result: dict[str, Any]
        match args.command:
            case "check":
                result = {**actions.check(env, services, args.backend).to_json(), "checkout": str(checkout)}
            case "open":
                result = actions.open_worker(
                    env,
                    services,
                    args.backend,
                    args.pr if args.pr is not None else args.branch,
                    args.title,
                    args.worker,
                    args.model,
                    args.recipe,
                    args.issue,
                    today,
                )
            case "track":
                result = actions.track(env, services, today, args.branch, args.recipe, args.pr, args.issue, args.stage)
            case "send":
                result = actions.send(env, services, timing, args.branch, sys.stdin.read())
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
                result = actions.remove(env, services, timing, args.branch, args.force)
            case "review-scope":
                result = actions.review_scope(services, checkout, args.branch)
            case _:
                parser.error(f"unknown command {args.command}")
    except (HandoffError, OSError, argparse.ArgumentTypeError) as error:
        print(json.dumps({"error": str(error)}), file=sys.stderr)
        sys.exit(1)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
