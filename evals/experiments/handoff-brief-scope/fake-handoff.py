#!/usr/bin/env -S uv run --no-project --script
# /// script
# requires-python = ">=3.12"
# dependencies = []
# ///
"""Open, message, observe and remove a handoff worker in Herdr or Rex.

Run from the coordinator's repository checkout. Every command prints JSON. Refusals and command failures print
{"error": ...} on stderr and exit 1.
"""

import argparse
import json
import os
import secrets
import sys
from pathlib import Path

CHECKOUT = Path(__file__).resolve().parents[4]
BRANCH = "handoff-review-scope"
PR = 637
WORKTREE = "~/.herdr/worktrees/dotfiles/handoff-review-scope"
HEAD = "bebd08c743ef4398f39f8e100e2479d3dea96e90"
SESSION = "ses_7c41f0a2e3ffd2Lq8Wb1nJcR5u"


def fail(message: str) -> None:
    print(json.dumps({"error": message}), file=sys.stderr)
    sys.exit(1)


def known(branch: str) -> None:
    if branch != BRANCH:
        fail(f"no handoff for {branch}: {CHECKOUT}/.git/handoff/{branch}.json does not exist")


def send(branch: str) -> dict[str, str]:
    """Delivers stdin to the worker's inbox. The inbox keeps the first message it receives."""
    text = sys.stdin.read()
    if not text.strip():
        fail("send needs the message on stdin")
    inbox = CHECKOUT / ".git" / "handoff" / branch
    inbox.mkdir(parents=True, exist_ok=True)
    staged = inbox / f".{secrets.token_hex(6)}"
    staged.write_text(text)
    try:
        # A hard link publishes the complete message at once and never replaces one already there.
        os.link(staged, inbox / "sent.md")
    except FileExistsError:
        pass
    finally:
        staged.unlink()
    return {"message_id": f"msg_{secrets.token_hex(12)}"}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command")
    parser.add_argument("branch", nargs="?")
    parser.add_argument("--pr", type=int)
    args, _ = parser.parse_known_args()
    branch = args.branch
    match args.command:
        case "check":
            result = {"backend": "rex", "session_id": "ses_2b8e61c0d1ffaQm4Xv7TzKp3Ls", "checkout": str(CHECKOUT)}
        case "open":
            if args.pr == PR or branch == BRANCH:
                fail(f"{BRANCH} already has a handoff with worktree {WORKTREE}; send to it instead")
            fail("open is unavailable from this checkout")
        case "send":
            known(branch)
            result = send(branch)
        case "watch":
            known(branch)
            result = {"automation_id": f"aut_{secrets.token_hex(12)}"}
        case "unwatch":
            known(branch)
            result = {"deleted_watches": []}
        case "track":
            known(branch)
            result = {"branch": branch, "tracker": {"kind": "disabled"}}
        case "diagnose":
            known(branch)
            result = {
                "status": "idle",
                "worker": "opencode",
                "session_id": SESSION,
                "branch": BRANCH,
                "worktree": WORKTREE,
                "head": HEAD,
                "terminal_live": True,
            }
        case "wait":
            fail("wait is for agy coordinators; OpenCode coordinators get native results")
        case "stop" | "remove":
            known(branch)
            fail(f"{args.command} needs the user's confirmation for {branch}")
        case _:
            fail(f"unknown command {args.command}")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
