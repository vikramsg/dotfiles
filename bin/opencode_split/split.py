#!/usr/bin/env -S uv run --no-project --script
# /// script
# requires-python = ">=3.14"
# dependencies = ["pydantic>=2.7", "pydantic-settings>=2.3"]
# ///
"""Fork the current OpenCode session into a pane to the right, in Herdr or Rex.

A run moves through states, each its own type, so a step can only follow the one before
it: Requested (where to fork from and which pane to split) -> Forked (the fork exists) ->
Prompted (the fork waits for instructions) -> Placed (a pane on the right shows it).
"""

import argparse
import json
import re
import secrets
import shutil
import subprocess
import sys
import urllib.parse
from collections.abc import Iterable
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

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


class Model(BaseModel):
    """Data read from a tool's JSON: unknown fields are ignored."""

    model_config = ConfigDict(extra="ignore", frozen=True)


class Env(BaseSettings):
    """What the calling shell says about where it runs."""

    model_config = SettingsConfigDict(extra="ignore")

    opencode_session_id: str | None = None
    hc_terminal_id: str | None = None
    rex_block: str | None = None
    term_program: str | None = None


# --- OpenCode ---------------------------------------------------------------------------


class ToolState(Model):
    status: str | None = None
    # A started call's arguments; a call still streaming has them as raw JSON text.
    input: dict | str | None = None


class Part(Model):
    type: str | None = None
    state: ToolState = ToolState()

    def command(self):
        """A tool call's shell command; for a call still streaming, as far as it has come."""
        if isinstance(self.state.input, dict):
            return str(self.state.input.get("command") or "")
        streaming = STREAMING_COMMAND.search(str(self.state.input or ""))
        return streaming[1] if streaming else ""

    def is_running(self):
        # Only a call that has started: a streaming one may never run.
        return self.state.status == "running" and isinstance(self.state.input, dict)

    def is_split_call(self):
        return self.type == "tool" and RUN.fullmatch(self.command()) is not None


class Message(Model):
    id: str
    type: str | None = None
    text: str = ""
    content: list[Part] = Field(default_factory=list)

    @field_validator("content", mode="before")
    @classmethod
    def _none_is_empty(cls, value):
        return value or []

    def split_calls(self):
        """The message's tool calls that run this script."""
        return [part for part in self.content if part.is_split_call()]


class Location(Model):
    directory: str


class Session(Model):
    id: str
    location: Location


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


def fork_boundary(messages: Iterable[dict], prompt):
    """The ID of the /split message that started this run, so the fork stops before it.

    messages are the session's, newest first, read only as far as needed. This run is the
    one running call of this script; its /split message is the nearest user message
    before it with the command's text. A call of this script in between means that
    message started an earlier run.
    """
    found = False
    for message in map(Message.model_validate, messages):
        calls = message.split_calls()
        if not found:
            found = any(call.is_running() for call in calls)
            if found and len(calls) > 1:
                raise RuntimeError(
                    f"more than one opencode-split call in one step; {STANDALONE}, once"
                )
            if not found and any(
                part.type == "tool"
                and part.is_running()
                and "opencode-split" in part.command()
                for part in message.content
            ):
                raise RuntimeError(
                    f"opencode-split ran inside another command; {STANDALONE}"
                )
            continue
        if calls:
            raise RuntimeError(
                "an earlier opencode-split run came after the last /split message; run /split again"
            )
        if message.type == "user" and is_split_message(message.text, prompt):
            return message.id
    if not found:
        raise RuntimeError(
            "no running opencode-split call in this session; run it through /split"
        )
    raise RuntimeError("no /split message before this run in the session")


# --- Panes ------------------------------------------------------------------------------


class Placement(Model):
    """The pane a split created, and where its tab is, as the user would name it."""

    pane: str
    where: str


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


# The layout document stays plain dicts: the script writes it back whole, including the
# fields it doesn't know, and it is the app's private format rather than a contract.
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


class HcTerminal(Model):
    address: str


class HcLabels(Model):
    labels: dict[str, str] = Field(default_factory=dict)


class HerdrPane(Model):
    """A Herdr terminal. Herdr starts the fork's terminal, then the script edits the
    app's layout to show it right of this one."""

    kind: Literal["herdr"] = "herdr"
    terminal_id: str

    def place_right(self, cwd, argv) -> Placement:
        # Unlabelled, so the app does not place it after the tab's last pane;
        # the app labels it once the layout shows it.
        new = HcTerminal.model_validate(
            run_json(
                "hc",
                "run",
                "--json",
                "--bg",
                "--keep",
                "--no-parent",
                "--cwd",
                cwd,
                "--",
                *argv,
            )
        ).address
        # A terminal the layout doesn't show would keep running hidden, so end it
        # on any failure, including Ctrl-C.
        try:
            show_right_of(self.terminal_id, new)
        except BaseException:
            for action in ("kill", "rm"):
                subprocess.run(["hc", action, new], capture_output=True, check=False)
            raise
        # OpenCode gives the shell HC_TERMINAL_ID from one of the windows showing
        # this session, not necessarily the one in view, so say where the pane went.
        # The app names the space and tab in the `where` label of the panes it shows.
        where = HcLabels.model_validate(
            run_json("hc", "get", "--json", self.terminal_id)
        ).labels.get("where")
        return Placement(pane=new, where=where or "an unlabelled tab")


class RexSplit(Model):
    block_ids: list[str] = Field(min_length=1)


class RexBlock(Model):
    window_id: str


class RexBlockInfo(Model):
    block: RexBlock


class RexWindow(Model):
    window_id: str
    label: str = ""


class RexSession(Model):
    label: str = ""
    windows: list[RexWindow] = Field(default_factory=list)


class RexPane(Model):
    """A Rex block. Rex creates and places the new block in one step, so a failure
    leaves no hidden terminal behind."""

    kind: Literal["rex"] = "rex"
    block_id: str

    def place_right(self, cwd, argv) -> Placement:
        new = RexSplit.model_validate(
            run_json(
                "rex",
                "split",
                "--json",
                "-b",
                self.block_id,
                "--split",
                "right",
                "--focus=false",
                "--keep-open",
                # Start the command directly; argv[0] is already an absolute path.
                "--shell",
                "none",
                "--cwd",
                cwd,
                "--",
                *argv,
            )
        ).block_ids[0]
        # A full block ID also names its session, so it can stand for the session.
        window = RexBlockInfo.model_validate(
            run_json("rex", "block", "inspect", self.block_id, "--json")
        ).block.window_id
        session = RexSession.model_validate(
            run_json("rex", "session", "inspect", self.block_id, "--json")
        )
        tab = next((w.label for w in session.windows if w.window_id == window), "")
        where = " / ".join(filter(None, [session.label, tab]))
        return Placement(pane=new, where=where or "an unlabelled tab")


Pane = Annotated[HerdrPane | RexPane, Field(discriminator="kind")]


def pane_from(env: Env) -> Pane:
    """The pane OpenCode runs in. A shell normally has only one of the two IDs; with
    both, inherited from an outer multiplexer, TERM_PROGRAM names the inner one."""
    if env.rex_block and (not env.hc_terminal_id or env.term_program == "rex"):
        return RexPane(block_id=env.rex_block)
    if env.hc_terminal_id:
        return HerdrPane(terminal_id=env.hc_terminal_id)
    raise RuntimeError("Run /split from an OpenCode session in a Herdr or Rex pane")


# --- The run, as type states ------------------------------------------------------------


class Requested(Model):
    parent_id: str
    pane: Pane

    @classmethod
    def from_env(cls, env: Env) -> Requested:
        if not env.opencode_session_id:
            raise RuntimeError("Run /split from an OpenCode session")
        return cls(parent_id=env.opencode_session_id, pane=pane_from(env))

    def fork(self) -> Forked:
        # The fork ends before the /split message: without it, it would hold the parent's
        # unfinished step and whatever came in after the user ran /split.
        before = fork_boundary(history(self.parent_id), command_prompt())
        fork = Session.model_validate(
            post(f"/api/session/{self.parent_id}/fork", {"before": before})
        )
        print(f"Forked OpenCode session: {fork.id}", flush=True)
        return Forked(parent_id=self.parent_id, pane=self.pane, fork=fork)


class Forked(Model):
    parent_id: str
    pane: Pane
    fork: Session

    def prompt(self) -> Prompted:
        # Submit this before the pane accepts the user's first instruction.
        post(
            f"/api/session/{self.fork.id}/prompt",
            {
                "text": f"You were forked from OpenCode session {self.parent_id}. Stop and wait for instructions."
            },
        )
        return Prompted(parent_id=self.parent_id, pane=self.pane, fork=self.fork)


class Prompted(Model):
    # Not a Forked subclass, so a prompted run has no prompt() to call again.
    parent_id: str
    pane: Pane
    fork: Session

    def place(self) -> Placed:
        opencode = shutil.which("opencode")
        if not opencode:
            raise RuntimeError("opencode is not on PATH")
        placement = self.pane.place_right(
            self.fork.location.directory, [opencode, "--session", self.fork.id]
        )
        return Placed(pane=self.pane, placement=placement)


class Placed(Model):
    pane: Pane
    placement: Placement

    def report(self):
        anchor = (
            self.pane.terminal_id
            if isinstance(self.pane, HerdrPane)
            else self.pane.block_id
        )
        print(
            f"Placed {self.placement.pane} right of {anchor} in {self.placement.where}"
        )


def split():
    Requested.from_env(Env()).fork().prompt().place().report()


if __name__ == "__main__":
    argparse.ArgumentParser(
        description="Fork the current OpenCode session into a pane to the right, in Herdr or Rex."
    ).parse_args()
    try:
        split()
    except (
        RuntimeError,
        OSError,
        TypeError,
        ValueError,
        KeyError,
        ValidationError,
        subprocess.TimeoutExpired,
    ) as error:
        sys.exit(f"/split: {error}")
