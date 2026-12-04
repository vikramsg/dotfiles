"""Fork the current OpenCode session into a pane to the right, in Herdr or Rex.

Inner to outer: a ShellClient runs every command; the models parse what the commands
return where it enters; fork_boundary finds where the fork ends; the OpenCode functions
fork the session and add messages to the fork; place_in_herdr and place_in_rex tell the
fork where it came from and runs, in the order each app allows, and show it; split()
runs those steps in order; split_terminal() forks all of the session a Herdr terminal
shows, found from what OpenCode reported to herdr-core, for a key binding; main() alone
reads the settings and PATH, and reads /split's command file from the settings or where
OpenCode's config discovery finds it.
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
from typing import Annotated, Any, Literal, Protocol, TextIO

from pydantic import (
    AliasPath,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    RootModel,
    TypeAdapter,
    ValidationError,
    model_validator,
)
from pydantic_settings import BaseSettings

# --- Commands ---------------------------------------------------------------------------


class ShellClient(Protocol):
    """Runs a command; the script starts no process any other way."""

    def run(
        self, argv: list[str], *, input: str | None = None, timeout: float | None = None
    ) -> subprocess.CompletedProcess[str]: ...


class SubprocessShell:
    def run(
        self, argv: list[str], *, input: str | None = None, timeout: float | None = None
    ) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            argv,
            input=input,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )


def run_json(shell: ShellClient, argv: list[str]) -> Any:
    """A command's JSON output, or its error output as the exception."""
    result = shell.run(argv)
    if result.returncode:
        raise RuntimeError(
            result.stderr.strip() or result.stdout.strip() or f"{argv[0]} failed"
        )
    return json.loads(result.stdout)


# --- OpenCode messages ------------------------------------------------------------------


class ScriptUse(StrEnum):
    """What a tool call's shell command does with this script."""

    # The one shape /split asks for: the script on its own, by name or by path,
    # optionally after `command`.
    RUNS = "runs"
    # Anything else that names it, such as `opencode-split --help`, a heredoc or
    # `cd … && opencode-split`.
    NAMES = "names"
    ABSENT = "absent"

    @classmethod
    def from_command(cls, command: object) -> ScriptUse:
        text = str(command)
        if re.fullmatch(r"\s*(?:command\s+)?(?:[\w.~/-]*/)?opencode-split\s*", text):
            return cls.RUNS
        if "opencode-split" in text:
            return cls.NAMES
        return cls.ABSENT

    @classmethod
    def from_streaming_input(cls, raw: object) -> ScriptUse:
        """From a call's arguments while they still arrive, as raw JSON text that may be
        cut short: the command as far as it has come."""
        if not isinstance(raw, str):
            # Pydantic reports a ValueError as this variant not matching; a TypeError
            # would escape validation.
            raise ValueError("a streaming call's input is JSON text")  # noqa: TRY004
        found = re.search(r'"command"\s*:\s*"((?:[^"\\]|\\.)*)', raw)
        return cls.from_command(found[1] if found else "")


class Streaming(BaseModel):
    """A call whose arguments are still arriving."""

    status: Literal["streaming"]
    script: Annotated[ScriptUse, BeforeValidator(ScriptUse.from_streaming_input)] = (
        Field(validation_alias="input")
    )


class Running(BaseModel):
    status: Literal["running"]
    input: dict[str, Any]
    script: Annotated[ScriptUse, BeforeValidator(ScriptUse.from_command)] = Field(
        ScriptUse.ABSENT, validation_alias=AliasPath("input", "command")
    )


class Finished(BaseModel):
    status: Literal["completed", "error"]
    input: dict[str, Any]
    script: Annotated[ScriptUse, BeforeValidator(ScriptUse.from_command)] = Field(
        ScriptUse.ABSENT, validation_alias=AliasPath("input", "command")
    )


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


class CommandPrompt(BaseModel):
    """The user message /split puts in the session: the command file's body."""

    model_config = ConfigDict(frozen=True)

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


class ConfigDocument(BaseModel):
    """A config file OpenCode read, such as opencode.json, with the commands it defines."""

    type: Literal["document"]
    path: Path | None = None
    commands: dict[str, Any] = Field({}, validation_alias=AliasPath("info", "commands"))


class ConfigDirectory(BaseModel):
    """A directory OpenCode reads command files from, as commands/<name>.md."""

    type: Literal["directory"]
    path: Path


class ConfigSources(
    RootModel[
        list[Annotated[ConfigDocument | ConfigDirectory, Field(discriminator="type")]]
    ]
):
    """OpenCode's config sources for one directory, lowest to highest priority."""

    def command_file(self, name: str) -> Path:
        """The file of /name's highest-priority definition."""
        for source in reversed(self.root):
            match source:
                case ConfigDocument(commands=commands) if name in commands:
                    raise RuntimeError(
                        f"/{name} is defined in {source.path}; opencode-split reads only commands/{name}.md"
                    )
                case ConfigDirectory():
                    file = source.path / "commands" / f"{name}.md"
                    if file.is_file():
                        return file
        raise RuntimeError(
            f"OpenCode has no commands/{name}.md for this session's directory"
        )


class SessionLocation(BaseModel):
    directory: Path = Field(validation_alias=AliasPath("location", "directory"))


def command_prompt(
    shell: ShellClient, *, opencode: Path, session_id: str
) -> CommandPrompt:
    """/split as OpenCode expands it in the session: the command file OpenCode's config
    discovery finds for the session's directory."""
    session = run_json(
        shell, [str(opencode), "api", "get", f"/api/session/{session_id}"]
    )
    directory = SessionLocation.model_validate(session["data"]).directory
    # In the path: `opencode api get` ignores query parameters given with --param.
    query = urllib.parse.urlencode({"location[directory]": str(directory)})
    sources = ConfigSources.model_validate(
        run_json(shell, [str(opencode), "api", "get", f"/api/config?{query}"])
    )
    return CommandPrompt.from_command_file(sources.command_file("split").read_text())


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


# --- OpenCode sessions ------------------------------------------------------------------


class Fork(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    directory: Path = Field(validation_alias=AliasPath("location", "directory"))


class MessagePage(BaseModel):
    # Each message is parsed only when it is read, so history stops parsing at the
    # boundary as well as fetching.
    data: list[dict[str, Any]]
    next: str | None = Field(None, validation_alias=AliasPath("cursor", "next"))


def history(
    shell: ShellClient, *, opencode: Path, session_id: str
) -> Iterator[Message]:
    """The session's messages, newest first, fetched a page at a time as they are read."""
    message = TypeAdapter(Message)
    # In the path: `opencode api get` ignores query parameters given with --param.
    query = {"order": "desc"}
    while True:
        path = f"/api/session/{session_id}/message?{urllib.parse.urlencode(query)}"
        page = MessagePage.model_validate(
            run_json(shell, [str(opencode), "api", "get", path])
        )
        for raw in page.data:
            yield message.validate_python(raw)
        if not page.next or not page.data:
            return
        query = {"cursor": page.next}


def fork_session(
    shell: ShellClient, *, opencode: Path, parent_id: str, before: str | None
) -> Fork:
    """Forks the session before the message `before`, or all of it."""
    body = json.dumps({"before": before} if before else {})
    path = f"/api/session/{parent_id}/fork"
    reply = run_json(shell, [str(opencode), "api", "post", path, "--data", body])
    return Fork.model_validate(reply["data"])


def admit_message(
    shell: ShellClient, *, opencode: Path, fork: Fork, text: str, resume: bool
) -> None:
    """Adds a user message to the fork. OpenCode admits it and returns without waiting
    for a reply; with resume false it starts no turn, and the fork reads the message
    with the next one."""
    body = json.dumps({"text": text, "resume": resume})
    path = f"/api/session/{fork.id}/prompt"
    run_json(shell, [str(opencode), "api", "post", path, "--data", body])


# --- Panes ------------------------------------------------------------------------------


class Placement(BaseModel):
    """The pane a split created, the pane it is right of, and that pane's tab as the user
    would name it."""

    model_config = ConfigDict(frozen=True)

    new: str
    anchor: str
    where: str

    def __str__(self) -> str:
        return f"Placed {self.new} right of {self.anchor} in {self.where}"


class RexPane(BaseModel):
    """The Rex block OpenCode runs in."""

    model_config = ConfigDict(frozen=True)

    rex_block: str

    @model_validator(mode="before")
    @classmethod
    def _not_inherited(cls, data: Any) -> Any:
        # With both IDs, one was inherited from the outer app; TERM_PROGRAM names the
        # inner one. With REX_BLOCK alone, it is Rex whatever TERM_PROGRAM says.
        if data.get("hc_terminal_id") and data.get("term_program") != "rex":
            raise ValueError("REX_BLOCK was inherited by a Herdr terminal")
        return data


class HerdrPane(BaseModel):
    """The Herdr terminal OpenCode runs in."""

    model_config = ConfigDict(frozen=True)

    hc_terminal_id: str


# Rex first, and only when RexPane accepts the environment; otherwise Herdr.
Pane = Annotated[RexPane | HerdrPane, Field(union_mode="left_to_right")]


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
        for space in self.spaces:
            for tab in space.tabs:
                if tab.root is None:
                    continue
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


def herdr_rpc(
    shell: ShellClient, *, method: str, params: dict[str, Any]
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
    raise RuntimeError(f"hc connect gave no reply to {method}: {result.stderr.strip()}")


def show_in_herdr_layout(shell: ShellClient, *, pane: HerdrPane, new: str) -> None:
    """Edits the app's layout to show new right of pane, retrying when the app writes
    the document in between."""
    doc = "herdr-app"
    for _ in range(5):
        match herdr_rpc(shell, method="doc.get", params={"name": doc}):
            case RpcFailure(error=error):
                raise RuntimeError(f"doc.get {doc}: {error}")
            case RpcResult(result=result):
                layout = LayoutVersion.model_validate(result)
        layout.value.place_right_of(pane.hc_terminal_id, new)
        params = {
            "name": doc,
            "value": layout.value.document(),
            "version": layout.version,
        }
        match herdr_rpc(shell, method="doc.set", params=params):
            case RpcResult():
                return
            case RpcFailure(kind="conflict"):
                continue
            case RpcFailure(error=error):
                raise RuntimeError(f"doc.set {doc}: {error}")
    raise RuntimeError(f"doc.set {doc} kept losing to other writes")


class HcStarted(BaseModel):
    address: str


class HcTerminal(BaseModel):
    # The app names the space and tab in the `where` label of the panes it shows.
    where: str | None = Field(None, validation_alias=AliasPath("labels", "where"))


def place_in_herdr(
    shell: ShellClient, *, pane: HerdrPane, fork: Fork, parent_id: str, opencode: Path
) -> Placement:
    """Herdr starts the fork's terminal where no pane shows it, the fork is told where it
    came from and runs, and then the app's layout is edited to show it right of pane, so
    the user can't type into the fork before that message. A terminal the layout doesn't
    show is ended."""
    # Unlabelled, so the app does not place it after the tab's last pane;
    # the app labels it once the layout shows it.
    started = run_json(
        shell,
        ["hc", "run", "--json", "--bg", "--keep", "--no-parent"]
        + [
            "--cwd",
            str(fork.directory),
            "--",
            str(opencode),
            "--session",
            fork.id,
        ],
    )
    new = HcStarted.model_validate(started).address
    # A terminal the layout doesn't show would keep running hidden, so end it
    # on any failure, including Ctrl-C.
    try:
        admit_message(
            shell,
            opencode=opencode,
            fork=fork,
            text=f"You were forked from OpenCode session {parent_id} in Herdr terminal "
            f"{pane.hc_terminal_id}. You run in Herdr terminal {new}. "
            "Stop and wait for instructions.",
            resume=True,
        )
        show_in_herdr_layout(shell, pane=pane, new=new)
    except BaseException:
        for action in ("kill", "rm"):
            shell.run(["hc", action, new])
        raise
    # OpenCode gives the shell HC_TERMINAL_ID from one of the windows showing
    # this session, not necessarily the one in view, so say where the pane went.
    terminal = run_json(shell, ["hc", "get", "--json", pane.hc_terminal_id])
    where = HcTerminal.model_validate(terminal).where
    return Placement(
        new=new, anchor=pane.hc_terminal_id, where=where or "an unlabelled tab"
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
        tab = next((w.label for w in self.windows if w.window_id == window_id), "")
        return " / ".join(filter(None, [self.label, tab])) or "an unlabelled tab"


def place_in_rex(
    shell: ShellClient, *, pane: RexPane, fork: Fork, parent_id: str, opencode: Path
) -> Placement:
    """Rex creates and shows the new block in one step, and only then gives its ID. So the
    fork is told to wait before the block exists, and its block ID follows as a message
    that starts no turn; input the user sends in between can arrive before it. If that
    message or naming the block's tab fails, the block stays open and the error says
    why."""
    admit_message(
        shell,
        opencode=opencode,
        fork=fork,
        text=f"You were forked from OpenCode session {parent_id} in Rex block "
        f"{pane.rex_block}. Stop and wait for instructions.",
        resume=True,
    )
    split = run_json(
        shell,
        ["rex", "split", "--json", "-b", pane.rex_block, "--split", "right"]
        + ["--focus=false", "--keep-open", "--cwd", str(fork.directory)]
        # Start the command directly; its first word is already an absolute path.
        + ["--shell", "none", "--", str(opencode), "--session", fork.id],
    )
    new = RexSplit.model_validate(split).new
    admit_message(
        shell,
        opencode=opencode,
        fork=fork,
        text=f"You run in Rex block {new}.",
        resume=False,
    )
    block = run_json(shell, ["rex", "block", "inspect", pane.rex_block, "--json"])
    # A full block ID also names its session, so it can stand for the session.
    session = run_json(shell, ["rex", "session", "inspect", pane.rex_block, "--json"])
    where = RexSession.model_validate(session).where(
        RexBlock.model_validate(block).window_id
    )
    return Placement(new=new, anchor=pane.rex_block, where=where)


# --- The session a Herdr terminal shows -------------------------------------------------

# OpenCode reports the session it shows with OSC 7577 (Program Resume), on every switch,
# and herdr-core keeps the report in its state file. `hc get` leaves the report out, so
# the script reads the file: herdr-core's own format, not a public API, and a part that
# doesn't match fails validation rather than being guessed at.


def session_argument(argv: list[str]) -> str | None:
    """The session an OpenCode command line opens: `--session <id>`, `--session=<id>` or
    `-s <id>`."""
    for index, word in enumerate(argv):
        if word.startswith("--session="):
            return word.removeprefix("--session=")
        if word in ("--session", "-s") and index + 1 < len(argv):
            return argv[index + 1]
    return None


class Identity(BaseModel):
    model_config = ConfigDict(frozen=True)

    pid: int
    start: int


class ResumeRecord(BaseModel):
    owner: Identity
    ancestors: list[Identity]
    argv: list[str]


class ResumeWord(BaseModel):
    offset: int
    record: ResumeRecord | None = None


class TerminalResume(BaseModel):
    # The terminal's first process, usually its shell.
    root: Identity | None = None
    words: dict[str, ResumeWord] = {}

    def shown_by(self, foreground_pid: int) -> ResumeRecord | None:
        """The reported record, if the terminal's foreground job runs it: the foreground
        process is the reporting program or one it runs under, such as `zsh -c`, other
        than the terminal's shell, which is in the foreground again once the program has
        exited."""
        record = self.reported()
        if record is None:
            return None
        shell = {self.root.pid} if self.root else set()
        under = {a.pid for a in record.ancestors} - shell
        if foreground_pid == record.owner.pid or foreground_pid in under:
            return record
        return None

    def reported(self) -> ResumeRecord | None:
        """The command herdr-core would resume: among the reporting programs that run
        inside no other one, the latest report."""
        records = [(w.offset, w.record) for w in self.words.values() if w.record]
        owners = {record.owner for _, record in records}
        outermost = [
            (offset, record)
            for offset, record in records
            if not owners.intersection(record.ancestors)
        ]
        return max(outermost, key=lambda pair: pair[0], default=(0, None))[1]


class SavedTerminal(BaseModel):
    address: str
    # Absent for a terminal started before herdr-core supported OSC 7577.
    resume: TerminalResume | None = None


class SavedTerminals(BaseModel):
    terminals: dict[str, SavedTerminal]

    def find(self, address: str) -> SavedTerminal:
        for terminal in self.terminals.values():
            if terminal.address == address:
                return terminal
        raise RuntimeError(f"herdr-core has no terminal {address}")


class HcForeground(BaseModel):
    pid: int
    argv: list[str]


class HcLiveTerminal(BaseModel):
    foreground: HcForeground | None = None


def open_session(shell: ShellClient, *, terminal: str, terminals_file: Path) -> str:
    """The session OpenCode shows in the terminal: the one it last reported, or for a
    terminal that takes no reports, the one its command line opened."""
    live = HcLiveTerminal.model_validate(
        run_json(shell, ["hc", "get", "--json", terminal])
    )
    if live.foreground is None:
        raise RuntimeError(f"nothing runs in Herdr terminal {terminal}")
    saved = SavedTerminals.model_validate_json(terminals_file.read_text()).find(
        terminal
    )
    if saved.resume is None:
        argv = live.foreground.argv
        session = session_argument(argv) if Path(argv[0]).name == "opencode" else None
    else:
        record = saved.resume.shown_by(live.foreground.pid)
        session = session_argument(record.argv) if record else None
    if session is None:
        raise RuntimeError(f"no OpenCode session is open in Herdr terminal {terminal}")
    return session


# --- The run ----------------------------------------------------------------------------


def split(
    *,
    parent_id: str,
    pane: Pane,
    shell: ShellClient,
    opencode: Path,
    prompt: CommandPrompt,
    out: TextIO,
) -> Placement:
    """Forks the session before its /split message and shows the fork right of pane, which
    tells the fork where it came from and runs. A failure after the fork leaves the fork in
    OpenCode; its ID is written to out first, so the user can still open it."""
    before = fork_boundary(
        history(shell, opencode=opencode, session_id=parent_id), prompt
    )
    fork = fork_session(shell, opencode=opencode, parent_id=parent_id, before=before)
    print(f"Forked OpenCode session: {fork.id}", file=out, flush=True)
    match pane:
        case RexPane():
            return place_in_rex(
                shell, pane=pane, fork=fork, parent_id=parent_id, opencode=opencode
            )
        case HerdrPane():
            return place_in_herdr(
                shell, pane=pane, fork=fork, parent_id=parent_id, opencode=opencode
            )


def split_terminal(
    *,
    pane: HerdrPane,
    shell: ShellClient,
    opencode: Path,
    terminals_file: Path,
    out: TextIO,
) -> Placement:
    """Forks all of the session OpenCode shows in pane's terminal and shows the fork right
    of pane, as split() does."""
    parent_id = open_session(
        shell, terminal=pane.hc_terminal_id, terminals_file=terminals_file
    )
    fork = fork_session(shell, opencode=opencode, parent_id=parent_id, before=None)
    print(f"Forked OpenCode session: {fork.id}", file=out, flush=True)
    return place_in_herdr(
        shell, pane=pane, fork=fork, parent_id=parent_id, opencode=opencode
    )


class Settings(BaseSettings):
    """The calling shell's environment. Only main() reads it."""

    # Set in OpenCode's shell, so for /split; --terminal finds the session itself.
    opencode_session_id: str | None = None
    hc_terminal_id: str | None = None
    rex_block: str | None = None
    term_program: str | None = None
    # The /split command, whose body OpenCode puts in the session as the user's message;
    # when this is unset, main() asks OpenCode's config which file that is.
    opencode_split_command: Path | None = None
    # Where herdr-core keeps its terminals: $XDG_STATE_HOME/herdr-core/$HC_SESSION.
    hc_session: str = "default"
    xdg_state_home: Path = Path.home() / ".local" / "state"

    def terminals_file(self) -> Path:
        return self.xdg_state_home / "herdr-core" / self.hc_session / "terminals.json"


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Fork an OpenCode session into a pane to the right, in Herdr or Rex: the calling "
        "session, or with --terminal the one a Herdr terminal shows."
    )
    parser.add_argument(
        "--terminal",
        metavar="ID",
        help="fork the session OpenCode shows in this Herdr terminal on this machine, "
        "such as t3, instead of the calling session",
    )
    terminal = parser.parse_args().terminal
    settings = Settings()
    opencode = shutil.which("opencode")
    if terminal:
        if not opencode:
            sys.exit("opencode-split: opencode is not on PATH")
        try:
            placement = split_terminal(
                pane=HerdrPane(hc_terminal_id=terminal),
                shell=SubprocessShell(),
                opencode=Path(opencode),
                terminals_file=settings.terminals_file(),
                out=sys.stdout,
            )
        except (RuntimeError, OSError, ValueError, subprocess.TimeoutExpired) as error:
            sys.exit(f"opencode-split: {error}")
        print(placement)
        return
    if not settings.opencode_session_id:
        sys.exit("/split: run it from an OpenCode session")
    try:
        pane = TypeAdapter(Pane).validate_python(settings.model_dump())
    except ValidationError:
        sys.exit("/split: run it from an OpenCode session in a Herdr or Rex pane")
    if not opencode:
        sys.exit("/split: opencode is not on PATH")
    shell = SubprocessShell()
    try:
        if settings.opencode_split_command:
            prompt = CommandPrompt.from_command_file(
                settings.opencode_split_command.read_text()
            )
        else:
            prompt = command_prompt(
                shell, opencode=Path(opencode), session_id=settings.opencode_session_id
            )
        placement = split(
            parent_id=settings.opencode_session_id,
            pane=pane,
            shell=shell,
            opencode=Path(opencode),
            prompt=prompt,
            out=sys.stdout,
        )
    except (RuntimeError, OSError, ValueError, subprocess.TimeoutExpired) as error:
        sys.exit(f"/split: {error}")
    print(placement)
