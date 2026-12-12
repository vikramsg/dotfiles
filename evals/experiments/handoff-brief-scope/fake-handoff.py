#!/usr/bin/env -S uv run --no-project --script
# /// script
# requires-python = ">=3.12"
# dependencies = []
# ///
"""Stand-in for the handoff CLI with one existing, idle worker on handoff-review-scope.

Contacts no worker, terminal or GitHub. `open` refuses, `send` stores the message and the other commands return fixed
answers. Every command prints JSON; refusals print {"error": ...} on stderr and exit 1. Usage errors print argparse's usage
message on stderr and exit 2.

Usage: handoff.py send handoff-review-scope < message.md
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
    """Stores stdin as `.git/handoff/<branch>/sent.md`. Only the first message is kept; later ones are dropped."""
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
    args, extras = parser.parse_known_args()
    branch = args.branch
    match args.command:
        case "check":
            result = {"backend": "rex", "session_id": "ses_2b8e61c0d1ffaQm4Xv7TzKp3Ls", "checkout": str(CHECKOUT)}
        case "open":
            if args.pr == PR or branch == BRANCH:
                fail(f"{BRANCH} already has a handoff with worktree {WORKTREE}; send to it instead")
            fail("open is unavailable from this checkout")
        case "send":
            # As in the real CLI, `send` takes only the branch; any other argument is a usage error and sends nothing.
            if extras or args.pr is not None or branch is None:
                parser.error("send takes exactly one argument: the branch")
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
