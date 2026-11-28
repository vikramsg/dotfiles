#!/usr/bin/env -S uv run --no-project --script
# /// script
# requires-python = ">=3.10"
# dependencies = []
# ///

import argparse
import json
import os
import re
import secrets
import subprocess
import sys
import urllib.parse
from pathlib import Path

# The Herdr app's layout document in herdr-core. It is the app's own format,
# not a public API, so the script stops when its shape is not the one known.
DOC = "herdr-app"

# The /split command, whose body OpenCode puts in the session as the user's message.
COMMAND = Path(__file__).resolve().parents[2] / "opencode/commands/split.md"

# A run of this script is a shell command of the one shape /split asks for: the script on
# its own, by name or by path, optionally after `command`. Anything else that names it,
# such as `opencode-split --help`, a heredoc or `cd … && opencode-split`, is not a run.
RUN = re.compile(r"\s*(?:command\s+)?(?:[\w.~/-]*/)?opencode-split\s*")

# A call still streaming has its arguments as raw JSON text, possibly cut short.
STREAMING_COMMAND = re.compile(r'"command"\s*:\s*"((?:[^"\\]|\\.)*)')

STANDALONE = "run it as `opencode-split` on its own, as /split shows"


def run_json(*argv):
    result = subprocess.run(argv, capture_output=True, text=True, check=False)
    if result.returncode:
        raise RuntimeError(
            result.stderr.strip() or result.stdout.strip() or f"{argv[0]} failed"
        )
    return json.loads(result.stdout)


def post(path, body):
    return run_json("opencode", "api", "post", path, "--data", json.dumps(body))["data"]


def history(session_id):
    """The session's messages, newest first, a page at a time."""
    # In the path: `opencode api get` ignores query parameters given with --param.
    query = {"order": "desc"}
    while True:
        page = run_json(
            "opencode",
            "api",
            "get",
            f"/api/session/{session_id}/message?{urllib.parse.urlencode(query)}",
        )
        yield from page["data"]
        cursor = (page.get("cursor") or {}).get("next")
        if not cursor or not page["data"]:
            return
        query = {"cursor": cursor}


def command_prompt():
    """The text of the user message /split puts in the session: the command file's body."""
    text = COMMAND.read_text()
    if text.startswith("---\n"):
        text = text.split("\n---\n", 1)[1]
    return text.strip()


def is_split_message(text, prompt):
    """Whether a user message's text is /split, with or without arguments.

    OpenCode (v2.4.1) expands a command without $ARGUMENTS or $1 in its body to the body,
    or, given arguments, to the body, a blank line and the arguments.
    """
    return text == prompt or text.startswith(prompt + "\n\n")


def tool_command(part):
    """A tool call's shell command; for a call still streaming, as far as it has come."""
    args = (part.get("state") or {}).get("input")
    if isinstance(args, dict):
        return str(args.get("command") or "")
    streaming = STREAMING_COMMAND.search(str(args or ""))
    return streaming[1] if streaming else ""


def is_running(part):
    # Only a call that has started: a streaming one may never run.
    state = part.get("state") or {}
    return state.get("status") == "running" and isinstance(state.get("input"), dict)


def split_calls(message):
    """The message's tool calls that run this script."""
    return [
        part
        for part in message.get("content") or []
        if part.get("type") == "tool" and RUN.fullmatch(tool_command(part))
    ]


def fork_boundary(messages, prompt):
    """The ID of the /split message that started this run, so the fork stops before it.

    messages are the session's, newest first. This run is the one running call of this
    script; its /split message is the nearest user message before it with the command's
    text. A call of this script in between means that message started an earlier run.
    """
    found = False
    for message in messages:
        calls = split_calls(message)
        if not found:
            found = any(is_running(c) for c in calls)
            if found and len(calls) > 1:
                raise RuntimeError(
                    f"more than one opencode-split call in one step; {STANDALONE}, once"
                )
            if not found and any(
                is_running(part) and "opencode-split" in tool_command(part)
                for part in message.get("content") or []
                if part.get("type") == "tool"
            ):
                raise RuntimeError(
                    f"opencode-split ran inside another command; {STANDALONE}"
                )
            continue
        if calls:
            raise RuntimeError(
                "an earlier opencode-split run came after the last /split message; run /split again"
            )
        if message.get("type") == "user" and is_split_message(
            message.get("text", ""), prompt
        ):
            return message["id"]
    if not found:
        raise RuntimeError(
            "no running opencode-split call in this session; run it through /split"
        )
    raise RuntimeError("no /split message before this run in the session")


def rpc(method, params):
    """One JSON-RPC call through `hc connect`, after its hello."""
    calls = [
        {"jsonrpc": "2.0", "id": 0, "method": "hello", "params": {}},
        {"jsonrpc": "2.0", "id": 1, "method": method, "params": params},
    ]
    result = subprocess.run(
        ["hc", "connect"],
        input="".join(json.dumps(call) + "\n" for call in calls),
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    for line in filter(str.strip, result.stdout.splitlines()):
        reply = json.loads(line)
        if reply.get("id") == 1:
            return reply
    raise RuntimeError(f"hc connect gave no reply to {method}: {result.stderr.strip()}")


def find_block(node, terminal_id, parent=None):
    """Returns the block showing terminal_id and its parent split."""
    if node.get("type") == "block":
        content = node.get("content") or {}
        return (node, parent) if content.get("terminal") == terminal_id else None
    for child in node.get("children") or []:
        found = find_block(child, terminal_id, node)
        if found:
            return found
    return None


def place_right(value, terminal_id, new_terminal_id):
    """Splits the block showing terminal_id, putting new_terminal_id to its right."""
    spaces = value.get("spaces") if isinstance(value, dict) else None
    if not isinstance(spaces, list):
        raise TypeError(
            f"the {DOC} document has a shape this script doesn't know; the app's format may have changed"
        )
    for space in spaces:
        for tab in space.get("tabs") or []:
            found = find_block(tab.get("root") or {}, terminal_id)
            if found:
                break
        else:
            continue
        break
    else:
        raise RuntimeError(f"Herdr terminal {terminal_id} has no pane in the app")

    block, parent = found
    new_block = {
        "id": "p" + secrets.token_hex(16),
        "type": "block",
        "content": {"terminal": new_terminal_id},
    }
    if parent.get("type") == "row":
        # Already side by side: the new pane takes half of the calling pane's width.
        # A pane without a size has the default weight of 1.
        weight = block.get("size", {}).get("weight", 1.0) / 2
        block["size"] = {"weight": weight}
        new_block["size"] = {"weight": weight}
        siblings = parent["children"]
        siblings.insert(siblings.index(block) + 1, new_block)
    else:
        # In a column: the calling pane becomes a row of itself and the new pane.
        row = {
            "id": "s" + secrets.token_hex(16),
            "type": "row",
            "children": [block, new_block],
        }
        if "size" in block:
            row["size"] = block.pop("size")
        siblings = parent["children"]
        siblings[siblings.index(block)] = row


def show_right_of(terminal_id, new_terminal_id):
    """Edits the app's layout, retrying when the app writes the document in between."""
    for _ in range(5):
        got = rpc("doc.get", {"name": DOC})
        if "error" in got:
            raise RuntimeError(f"doc.get {DOC}: {got['error']}")
        value, version = got["result"]["value"], got["result"]["version"]
        place_right(value, terminal_id, new_terminal_id)
        put = rpc("doc.set", {"name": DOC, "value": value, "version": version})
        if "result" in put:
            return
        if (put["error"].get("data") or {}).get("kind") != "conflict":
            raise RuntimeError(f"doc.set {DOC}: {put['error']}")
    raise RuntimeError(f"doc.set {DOC} kept losing to other writes: {put.get('error')}")


def split():
    parent_id = os.environ.get("OPENCODE_SESSION_ID")
    terminal_id = os.environ.get("HC_TERMINAL_ID")
    if not parent_id or not terminal_id:
        raise RuntimeError("Run /split from an OpenCode session in a Herdr pane")

    # The fork ends before the /split message: without it, it would hold the parent's
    # unfinished step and whatever came in after the user ran /split.
    before = fork_boundary(history(parent_id), command_prompt())
    fork = post(f"/api/session/{parent_id}/fork", {"before": before})
    fork_id = fork["id"]
    print(f"Forked OpenCode session: {fork_id}", flush=True)

    # Submit this before the pane accepts the user's first instruction.
    post(
        f"/api/session/{fork_id}/prompt",
        {
            "text": f"You were forked from OpenCode session {parent_id}. Stop and wait for instructions."
        },
    )
    # Unlabelled, so the app does not place it after the tab's last pane;
    # the app labels it once the layout shows it.
    new_terminal_id = run_json(
        "hc",
        "run",
        "--json",
        "--bg",
        "--keep",
        "--no-parent",
        "--cwd",
        fork["location"]["directory"],
        "--",
        "opencode",
        "--session",
        fork_id,
    )["address"]
    # A terminal the layout doesn't show would keep running hidden, so end it
    # on any failure, including Ctrl-C.
    try:
        show_right_of(terminal_id, new_terminal_id)
    except BaseException:
        for action in ("kill", "rm"):
            subprocess.run(
                ["hc", action, new_terminal_id], capture_output=True, check=False
            )
        raise
    # OpenCode gives the shell HC_TERMINAL_ID from one of the windows showing
    # this session, not necessarily the one in view, so say where the pane went.
    # The app names the space and tab in the `where` label of the panes it shows.
    where = run_json("hc", "get", "--json", terminal_id)["labels"].get("where")
    print(
        f"Placed {new_terminal_id} right of {terminal_id} in {where or 'an unlabelled tab'}"
    )


if __name__ == "__main__":
    argparse.ArgumentParser(
        description="Fork the current OpenCode session into a Herdr pane to the right."
    ).parse_args()
    try:
        split()
    except (
        RuntimeError,
        OSError,
        TypeError,
        ValueError,
        KeyError,
        subprocess.TimeoutExpired,
    ) as error:
        sys.exit(f"/split: {error}")
