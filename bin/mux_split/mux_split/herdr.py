"""Herdr: what a terminal shows, from herdr-core's saved OSC 7577 reports and its live
foreground, and placing a new terminal right of its pane in the Herdr app's layout."""

import json
import secrets
from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal

from pydantic import AliasPath, BaseModel, ConfigDict, Field, TypeAdapter

from mux_split.apps import Launch, PaneState, Placement, Process, ReportedCommand
from mux_split.shell import ShellClient, run_json


class HerdrPane(BaseModel):
    """A Herdr terminal on this machine, by its address, such as t3."""

    model_config = ConfigDict(frozen=True)

    hc_terminal_id: str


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
    shell: ShellClient,
    *,
    pane: HerdrPane,
    launch: Launch,
    focus: bool,
    before_shown: Callable[[str], None],
) -> Placement:
    """Herdr starts launch in a terminal no pane shows, before_shown gets its address, and
    then the app's layout is edited to show it right of pane, so the user can't type into
    it before then. A terminal the layout doesn't show is ended. The app moves the focus,
    not this: Placement says whether it should."""
    # Unlabelled, so the app does not place it after the tab's last pane;
    # the app labels it once the layout shows it.
    argv = ["hc", "run", "--json", "--bg", "--keep", "--no-parent"]
    if launch.cwd is not None:
        argv += ["--cwd", str(launch.cwd)]
    if launch.argv:
        # A name, not a path: herdr-core starts it through the machine's login shell.
        argv += ["--", *launch.argv]
    new = HcStarted.model_validate(run_json(shell, argv)).address
    # A terminal the layout doesn't show would keep running hidden, so end it
    # on any failure, including Ctrl-C.
    try:
        before_shown(new)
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
        new=new,
        anchor=pane.hc_terminal_id,
        where=where or "an unlabelled tab",
        focus=focus,
    )


# --- What a Herdr terminal shows --------------------------------------------------------

# A program reports what it shows with OSC 7577 (Program Resume), on every switch, and
# herdr-core keeps the report in its state file. `hc get` leaves the report out, so the
# script reads the file: herdr-core's own format, not a public API, and a part that
# doesn't match fails validation rather than being guessed at.


class Identity(BaseModel):
    model_config = ConfigDict(frozen=True)

    pid: int
    start: int


class ResumeRecord(BaseModel):
    owner: Identity
    ancestors: list[Identity]
    argv: list[str]
    reported_cwd: Path

    def reported(self) -> ReportedCommand:
        return ReportedCommand(argv=tuple(self.argv), cwd=self.reported_cwd)


class ResumeWord(BaseModel):
    offset: int
    record: ResumeRecord | None = None


class TerminalResume(BaseModel):
    # The terminal's first process, usually its shell.
    root: Identity | None = None
    words: dict[str, ResumeWord] = {}

    def shown_by(self, foreground_pid: int) -> ResumeRecord | None:
        """The reported record, if the terminal's foreground job runs it: the foreground
        process is the reporting program, as OpenCode and the agy wrapper (which leads its
        job) are, or one it runs under, such as `zsh -c`, other than the terminal's shell,
        which is in the foreground again once the program has exited."""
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
    # Absent for a terminal started before herdr-core supported OSC 7577: it has no
    # reports, so only its foreground says what it shows.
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
    name: str
    argv: list[str]
    cwd: Path | None = None

    def process(self) -> Process:
        names = {self.name, Path(self.argv[0]).name} if self.argv else {self.name}
        return Process(
            pid=self.pid,
            program=self.name,
            names=frozenset(names),
            script=self.argv[1] if len(self.argv) > 1 else None,
            cwd=self.cwd,
        )


class HcLiveTerminal(BaseModel):
    foreground: HcForeground | None = None


def terminal_state(
    shell: ShellClient, *, terminal: str, terminals_file: Path
) -> PaneState:
    """What the terminal on this machine shows, such as t3."""
    live = HcLiveTerminal.model_validate(
        run_json(shell, ["hc", "get", "--json", terminal])
    )
    if live.foreground is None:
        raise RuntimeError(f"nothing runs in Herdr terminal {terminal}")
    saved = SavedTerminals.model_validate_json(terminals_file.read_text()).find(
        terminal
    )
    record = saved.resume.shown_by(live.foreground.pid) if saved.resume else None
    return live.foreground.process().state(record.reported() if record else None)
