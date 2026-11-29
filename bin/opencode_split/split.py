#!/usr/bin/env -S uv run --no-project --script
# /// script
# requires-python = ">=3.14"
# dependencies = ["pydantic>=2.7", "pydantic-settings>=2.3"]
# ///
"""Fork the current OpenCode session into a pane to the right, in Herdr or Rex.

Layers, inner to outer: Shell starts every process; OpenCode reads and writes sessions
and parses what they return; fork_boundary finds where the fork ends; HerdrPane and
RexPane show the fork; split() runs those steps in order; main() alone reads the
settings, the command file and PATH, and builds what split() needs.
"""

import argparse
import json
import re
import secrets
import shutil
import subprocess
import sys
import urllib.parse
from collections.abc import Iterable, Iterator
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Any, ClassVar, Literal, TextIO

from pydantic import (
    AliasPath,
    BaseModel,
    ConfigDict,
    Field,
    TypeAdapter,
    ValidationError,
    field_validator,
)
from pydantic_settings import BaseSettings

# --- Processes --------------------------------------------------------------------------


class Shell:
    """Starts the commands the script runs; nothing else starts a process."""

    def run(
        self, argv: list[str], input: str | None = None, timeout: float | None = None
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            argv,
            input=input,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )

    def run_json(self, argv: list[str]) -> Any:
        result = self.run(argv)
        if result.returncode:
            raise RuntimeError(
                result.stderr.strip() or result.stdout.strip() or f"{argv[0]} failed"
            )
        return json.loads(result.stdout)


# --- OpenCode ---------------------------------------------------------------------------


class ScriptUse(StrEnum):
    """What a tool call's shell command does with this script."""

    # The one shape /split asks for: the script on its own, by name or by path,
    # optionally after `command`.
    RUNS = "runs"
    # Anything else that names it, such as `opencode-split --help`, a heredoc or
    # `cd … && opencode-split`.
    NAMES = "names"
    ABSENT = "absent"


class ToolState(BaseModel):
    """A tool call's state, with its shell command classified as it is parsed."""

    RUN: ClassVar[re.Pattern[str]] = re.compile(
        r"\s*(?:command\s+)?(?:[\w.~/-]*/)?opencode-split\s*"
    )

    @classmethod
    def script_use(cls, command: str) -> ScriptUse:
        if cls.RUN.fullmatch(command):
            return ScriptUse.RUNS
        if "opencode-split" in command:
            return ScriptUse.NAMES
        return ScriptUse.ABSENT


class Streaming(ToolState):
    """A call whose arguments are still arriving, as raw JSON text that may be cut short."""

    COMMAND: ClassVar[re.Pattern[str]] = re.compile(
        r'"command"\s*:\s*"((?:[^"\\]|\\.)*)'
    )

    status: Literal["streaming"]
    script: ScriptUse = Field(validation_alias="input")

    @field_validator("script", mode="before")
    @classmethod
    def _from_raw_input(cls, raw: object) -> ScriptUse:
        if not isinstance(raw, str):
            # Pydantic reports a ValueError as this variant not matching; a TypeError
            # would escape validation.
            raise ValueError("a streaming call's input is JSON text")  # noqa: TRY004
        # The command as far as it has arrived.
        found = cls.COMMAND.search(raw)
        return cls.script_use(found[1] if found else "")


class Called(ToolState):
    """A call that has all its arguments."""

    input: dict[str, Any]
    script: ScriptUse = Field(
        ScriptUse.ABSENT, validation_alias=AliasPath("input", "command")
    )

    @field_validator("script", mode="before")
    @classmethod
    def _from_command(cls, command: object) -> ScriptUse:
        return cls.script_use(str(command))


class Running(Called):
    status: Literal["running"]


class Finished(Called):
    status: Literal["completed", "error"]


class ToolPart(BaseModel):
    type: Literal["tool"]
    state: Streaming | Running | Finished


class OtherPart(BaseModel):
    """The parts the script doesn't read."""

    type: Literal["text", "reasoning"]


class UserMessage(BaseModel):
    type: Literal["user"]
    id: str
    text: str


class AssistantMessage(BaseModel):
    type: Literal["assistant"]
    id: str
    content: list[ToolPart | OtherPart]

    def tool_calls(self) -> list[Streaming | Running | Finished]:
        return [part.state for part in self.content if isinstance(part, ToolPart)]

    def script_runs(self) -> int:
        """How many of the step's calls, in any state, run this script."""
        return sum(call.script is ScriptUse.RUNS for call in self.tool_calls())


class OtherMessage(BaseModel):
    """The message types the script doesn't read."""

    type: Literal[
        "agent-switched",
        "model-switched",
        "location-switched",
        "synthetic",
        "system",
        "skill",
        "shell",
        "compaction",
        "idle",
    ]
    id: str


# OpenCode's message and part types are closed sets, so a message that matches none of
# them, such as a tool call in a state its schema doesn't have, fails instead of being
# read as one the script skips.
Message = UserMessage | AssistantMessage | OtherMessage


class MessagePage(BaseModel):
    data: list[Message]
    next: str | None = Field(None, validation_alias=AliasPath("cursor", "next"))


class Fork(BaseModel):
    id: str
    directory: str = Field(validation_alias=AliasPath("location", "directory"))


class WaitingFork(BaseModel):
    """A fork told to wait for instructions. Only this can be shown in a pane, so the user
    can't type into the fork before it has the message."""

    fork: Fork
    opencode: Path

    def command(self) -> list[str]:
        return [str(self.opencode), "--session", self.fork.id]


class OpenCode:
    """OpenCode's API through `opencode api`, on its shared local service."""

    def __init__(self, shell: Shell, binary: Path):
        self.shell = shell
        self.binary = binary

    def history(self, session_id: str) -> Iterator[Message]:
        """The session's messages, newest first, a page at a time."""
        # In the path: `opencode api get` ignores query parameters given with --param.
        query = {"order": "desc"}
        while True:
            page = MessagePage.model_validate(
                self.shell.run_json(
                    [
                        str(self.binary),
                        "api",
                        "get",
                        f"/api/session/{session_id}/message?{urllib.parse.urlencode(query)}",
                    ]
                )
            )
            yield from page.data
            if not page.next or not page.data:
                return
            query = {"cursor": page.next}

    def fork(self, parent_id: str, before: str) -> Fork:
        return Fork.model_validate(
            self._post(f"/api/session/{parent_id}/fork", {"before": before})
        )

    def ask_to_wait(self, fork: Fork, parent_id: str) -> WaitingFork:
        self._post(
            f"/api/session/{fork.id}/prompt",
            {
                "text": f"You were forked from OpenCode session {parent_id}. Stop and wait for instructions."
            },
        )
        return WaitingFork(fork=fork, opencode=self.binary)

    def _post(self, path: str, body: dict[str, str]) -> Any:
        return self.shell.run_json(
            [str(self.binary), "api", "post", path, "--data", json.dumps(body)]
        )["data"]


# --- Where the fork ends ----------------------------------------------------------------


class CommandPrompt(BaseModel):
    """The user message /split puts in the session: the command file's body."""

    body: str

    @classmethod
    def from_command_file(cls, text: str) -> CommandPrompt:
        if text.startswith("---\n"):
            text = text.split("\n---\n", 1)[1]
        return cls(body=text.strip())

    def matches(self, text: str) -> bool:
        """Whether a user message is /split, with or without arguments.

        OpenCode (v2.4) expands a command without $ARGUMENTS or $1 in its body to the body,
        or, given arguments, to the body, a blank line and the arguments.
        """
        return text == self.body or text.startswith(self.body + "\n\n")


def fork_boundary(messages: Iterable[Message], prompt: CommandPrompt) -> str:
    """The ID of the /split message that started this run, so the fork stops before it.

    messages are the session's, newest first, read only as far as needed. This run is the
    one running call of this script; its /split message is the nearest user message
    before it with the command's text. A call of this script in between means that
    message started an earlier run.
    """
    standalone = "run it as `opencode-split` on its own, as /split shows"
    this_run = None
    for message in messages:
        match message:
            case AssistantMessage() if this_run is None:
                running = [c for c in message.tool_calls() if isinstance(c, Running)]
                if any(call.script is ScriptUse.RUNS for call in running):
                    if message.script_runs() > 1:
                        raise RuntimeError(
                            f"more than one opencode-split call in one step; {standalone}, once"
                        )
                    this_run = message.id
                elif any(call.script is ScriptUse.NAMES for call in running):
                    raise RuntimeError(
                        f"opencode-split ran inside another command; {standalone}"
                    )
            case AssistantMessage() if message.script_runs():
                raise RuntimeError(
                    "an earlier opencode-split run came after the last /split message; run /split again"
                )
            case UserMessage() if this_run is not None and prompt.matches(message.text):
                return message.id
    if this_run is None:
        raise RuntimeError(
            "no running opencode-split call in this session; run it through /split"
        )
    raise RuntimeError("no /split message before this run in the session")


# --- Panes ------------------------------------------------------------------------------


class Placement(BaseModel):
    """The pane a split created, the pane it is right of, and that pane's tab as the user
    would name it."""

    new: str
    anchor: str
    where: str

    def __str__(self) -> str:
        return f"Placed {self.new} right of {self.anchor} in {self.where}"


# The Herdr app's layout document is its own format, not a public API. Each part keeps the
# fields the script doesn't know, so the document is written back whole; a node of another
# type fails validation, and the script stops rather than guess.


class Size(BaseModel):
    model_config = ConfigDict(extra="allow")

    # The app's weight for a pane that has none.
    weight: float = 1.0


class BlockContent(BaseModel):
    model_config = ConfigDict(extra="allow")

    terminal: str | None = None


class Block(BaseModel):
    model_config = ConfigDict(extra="allow")

    id: str | None = None
    type: Literal["block"]
    content: BlockContent = BlockContent()
    size: Size | None = None

    def with_right_of(
        self, terminal_id: str, new: Block, in_row: bool
    ) -> list[Block | Split] | None:
        """The nodes that replace this one to put new right of terminal_id's pane, or None
        if this pane doesn't show it."""
        if self.content.terminal != terminal_id:
            return None
        if in_row:
            # Already side by side: the new pane takes half of this pane's width.
            half = (self.size or Size()).weight / 2
            self.size = Size(weight=half)
            new.size = Size(weight=half)
            return [self, new]
        # In a column: this pane becomes a row of itself and the new pane, at its size.
        alone = Block.model_validate(
            self.model_dump(exclude_unset=True, exclude={"size"})
        )
        row = Split(id="s" + secrets.token_hex(16), type="row", children=[alone, new])
        if self.size is not None:
            row.size = self.size
        return [row]


class Split(BaseModel):
    model_config = ConfigDict(extra="allow")

    id: str | None = None
    type: Literal["row", "column"]
    children: list[Block | Split]
    size: Size | None = None

    def with_right_of(
        self, terminal_id: str, new: Block, in_row: bool
    ) -> list[Block | Split] | None:
        for index, child in enumerate(self.children):
            replacement = child.with_right_of(
                terminal_id, new, in_row=self.type == "row"
            )
            if replacement is not None:
                self.children[index : index + 1] = replacement
                return [self]
        return None


class Tab(BaseModel):
    model_config = ConfigDict(extra="allow")

    root: Block | Split | None = None


class Space(BaseModel):
    model_config = ConfigDict(extra="allow")

    tabs: list[Tab] = []


class Layout(BaseModel):
    model_config = ConfigDict(extra="allow")

    spaces: list[Space]

    def place_right_of(self, terminal_id: str, new_terminal_id: str) -> None:
        new = Block(
            id="p" + secrets.token_hex(16),
            type="block",
            content=BlockContent(terminal=new_terminal_id),
        )
        for tab in (
            tab for space in self.spaces for tab in space.tabs if tab.root is not None
        ):
            # The root sits in no row, so a pane at the root becomes a row of two.
            replacement = tab.root.with_right_of(terminal_id, new, in_row=False)
            if replacement is not None:
                (tab.root,) = replacement
                return
        raise RuntimeError(f"Herdr terminal {terminal_id} has no pane in the app")

    def document(self) -> dict[str, Any]:
        return self.model_dump(mode="json", exclude_unset=True)


class LayoutVersion(BaseModel):
    value: Layout
    version: int


class RpcResult(BaseModel):
    id: int
    result: Any


class RpcFailure(BaseModel):
    id: int
    error: dict[str, Any]
    kind: str | None = Field(None, validation_alias=AliasPath("error", "data", "kind"))


class HcStarted(BaseModel):
    address: str


class HcTerminal(BaseModel):
    # The app names the space and tab in the `where` label of the panes it shows.
    where: str | None = Field(None, validation_alias=AliasPath("labels", "where"))


class HerdrPane(BaseModel):
    """A Herdr terminal. Herdr starts the fork's terminal, then the script edits the
    app's layout to show it right of this one."""

    DOC: ClassVar[str] = "herdr-app"

    hc_terminal_id: str

    def place_right(self, shell: Shell, fork: WaitingFork) -> Placement:
        # Unlabelled, so the app does not place it after the tab's last pane;
        # the app labels it once the layout shows it.
        new = HcStarted.model_validate(
            shell.run_json(
                [
                    "hc",
                    "run",
                    "--json",
                    "--bg",
                    "--keep",
                    "--no-parent",
                    "--cwd",
                    fork.fork.directory,
                    "--",
                ]
                + fork.command()
            )
        ).address
        # A terminal the layout doesn't show would keep running hidden, so end it
        # on any failure, including Ctrl-C.
        try:
            self._show_right_of(shell, new)
        except BaseException:
            for action in ("kill", "rm"):
                shell.run(["hc", action, new])
            raise
        # OpenCode gives the shell HC_TERMINAL_ID from one of the windows showing
        # this session, not necessarily the one in view, so say where the pane went.
        where = HcTerminal.model_validate(
            shell.run_json(["hc", "get", "--json", self.hc_terminal_id])
        ).where
        return Placement(
            new=new, anchor=self.hc_terminal_id, where=where or "an unlabelled tab"
        )

    def _show_right_of(self, shell: Shell, new: str) -> None:
        """Edits the app's layout, retrying when the app writes the document in between."""
        for _ in range(5):
            got = self._rpc(shell, "doc.get", {"name": self.DOC})
            match got:
                case RpcFailure():
                    raise RuntimeError(f"doc.get {self.DOC}: {got.error}")
                case RpcResult():
                    layout = LayoutVersion.model_validate(got.result)
            layout.value.place_right_of(self.hc_terminal_id, new)
            put = self._rpc(
                shell,
                "doc.set",
                {
                    "name": self.DOC,
                    "value": layout.value.document(),
                    "version": layout.version,
                },
            )
            if isinstance(put, RpcResult):
                return
            if put.kind != "conflict":
                raise RuntimeError(f"doc.set {self.DOC}: {put.error}")
        raise RuntimeError(
            f"doc.set {self.DOC} kept losing to other writes: {put.error}"
        )

    def _rpc(
        self, shell: Shell, method: str, params: dict[str, Any]
    ) -> RpcResult | RpcFailure:
        """One JSON-RPC call through `hc connect`, after its hello."""
        calls = [
            {"jsonrpc": "2.0", "id": 0, "method": "hello", "params": {}},
            {"jsonrpc": "2.0", "id": 1, "method": method, "params": params},
        ]
        result = shell.run(
            ["hc", "connect"],
            input="".join(json.dumps(call) + "\n" for call in calls),
            timeout=30,
        )
        reply = TypeAdapter(RpcResult | RpcFailure)
        for line in filter(str.strip, result.stdout.splitlines()):
            parsed = reply.validate_json(line)
            if parsed.id == 1:
                return parsed
        raise RuntimeError(
            f"hc connect gave no reply to {method}: {result.stderr.strip()}"
        )


class RexSplit(BaseModel):
    new: str = Field(validation_alias=AliasPath("block_ids", 0))


class RexBlock(BaseModel):
    window_id: str = Field(validation_alias=AliasPath("block", "window_id"))


class RexWindow(BaseModel):
    window_id: str
    label: str = ""


class RexSession(BaseModel):
    label: str = ""
    windows: list[RexWindow] = []

    def where(self, window_id: str) -> str:
        """`<session> / <tab>`, as Rex labels them."""
        tab = next(
            (window.label for window in self.windows if window.window_id == window_id),
            "",
        )
        return " / ".join(filter(None, [self.label, tab])) or "an unlabelled tab"


class RexPane(BaseModel):
    """A Rex block. Rex creates and places the new block in one step, so a failure
    leaves no hidden terminal behind."""

    rex_block: str
    # Rex sets it in its shells; a REX_BLOCK inherited by a shell in another app is not one.
    term_program: Literal["rex"]

    def place_right(self, shell: Shell, fork: WaitingFork) -> Placement:
        new = RexSplit.model_validate(
            shell.run_json(
                [
                    "rex",
                    "split",
                    "--json",
                    "-b",
                    self.rex_block,
                    "--split",
                    "right",
                    "--focus=false",
                    "--keep-open",
                ]
                # Start the command directly; its first word is already an absolute path.
                + ["--shell", "none", "--cwd", fork.fork.directory, "--"]
                + fork.command()
            )
        ).new
        window = RexBlock.model_validate(
            shell.run_json(["rex", "block", "inspect", self.rex_block, "--json"])
        )
        # A full block ID also names its session, so it can stand for the session.
        session = RexSession.model_validate(
            shell.run_json(["rex", "session", "inspect", self.rex_block, "--json"])
        )
        return Placement(
            new=new, anchor=self.rex_block, where=session.where(window.window_id)
        )


# Rex first: a shell in Rex inside Herdr has both IDs, and TERM_PROGRAM names Rex.
Pane = Annotated[RexPane | HerdrPane, Field(union_mode="left_to_right")]


# --- The run ----------------------------------------------------------------------------


def split(
    parent_id: str,
    pane: RexPane | HerdrPane,
    opencode: OpenCode,
    shell: Shell,
    prompt: CommandPrompt,
    out: TextIO,
) -> Placement:
    # The fork ends before the /split message: without it, it would hold the parent's
    # unfinished step and whatever came in after the user ran /split.
    fork = opencode.fork(parent_id, fork_boundary(opencode.history(parent_id), prompt))
    print(f"Forked OpenCode session: {fork.id}", file=out, flush=True)
    return pane.place_right(shell, opencode.ask_to_wait(fork, parent_id))


class Settings(BaseSettings):
    """The calling shell's environment. Only main() reads it."""

    opencode_session_id: str
    hc_terminal_id: str | None = None
    rex_block: str | None = None
    term_program: str | None = None
    # The /split command, whose body OpenCode puts in the session as the user's message.
    opencode_split_command: Path = (
        Path(__file__).resolve().parents[2] / "opencode/commands/split.md"
    )


def main() -> None:
    argparse.ArgumentParser(
        description="Fork the current OpenCode session into a pane to the right, in Herdr or Rex."
    ).parse_args()
    try:
        settings = Settings()
    except ValidationError:
        sys.exit("/split: run it from an OpenCode session")
    try:
        pane = TypeAdapter(Pane).validate_python(settings.model_dump())
    except ValidationError:
        sys.exit("/split: run it from an OpenCode session in a Herdr or Rex pane")
    opencode = shutil.which("opencode")
    if not opencode:
        sys.exit("/split: opencode is not on PATH")
    shell = Shell()
    try:
        prompt = CommandPrompt.from_command_file(
            settings.opencode_split_command.read_text()
        )
        placement = split(
            settings.opencode_session_id,
            pane,
            OpenCode(shell, Path(opencode)),
            shell,
            prompt,
            sys.stdout,
        )
    except (RuntimeError, OSError, ValueError, subprocess.TimeoutExpired) as error:
        sys.exit(f"/split: {error}")
    print(placement)


if __name__ == "__main__":
    main()
