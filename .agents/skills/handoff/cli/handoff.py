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

Usage: uv run --no-project --script handoff.py open task [--worker opencode|agy] [--model <id>]

Every command prints JSON. Refusals and command failures print {"error": ...} on stderr and exit 1.
Requires git, gh, the selected worker CLI and hc or rex; starts no servers and changes no installed configuration.
"""

import argparse
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

import actions
from models import Environment, HandoffError
from processes import Commands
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
        env = Environment.from_values(checkout, common, Path.home(), Path(__file__).resolve(), variables)
        timing = WaitTiming(pause=time.sleep, now=time.monotonic)
        result: dict[str, Any]
        match args.command:
            case "check":
                result = {**actions.check(env, commands, args.backend).to_json(), "checkout": str(checkout)}
            case "open":
                result = actions.open_worker(
                    env,
                    commands,
                    args.backend,
                    args.pr if args.pr is not None else args.branch,
                    args.title,
                    args.worker,
                    args.model,
                )
            case "send":
                result = actions.send(env, commands, timing, args.branch, sys.stdin.read())
            case "watch":
                result = actions.watch(env, commands, args.branch)
            case "unwatch":
                result = actions.unwatch(env, commands, args.branch)
            case "notify":
                result = actions.notify(env, commands, timing, args.branch)
            case "wait":
                result = actions.wait(env, commands, timing, args.branch)
            case "diagnose":
                result = actions.diagnose(env, commands, timing, args.branch)
            case "stop":
                result = actions.stop(env, commands, timing, args.branch)
            case "remove":
                result = actions.remove(env, commands, timing, args.branch, args.force)
            case _:
                parser.error(f"unknown command {args.command}")
    except (HandoffError, OSError, argparse.ArgumentTypeError) as error:
        print(json.dumps({"error": str(error)}), file=sys.stderr)
        sys.exit(1)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
