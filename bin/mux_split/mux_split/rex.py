"""Rex: what a block shows, from Rex's native Program Resume API and its process tree,
and placing a new block right of it."""

from pathlib import Path
from typing import Any

from pydantic import AliasPath, AnyUrl, BaseModel, ConfigDict, Field, model_validator

from mux_split.apps import Launch, PaneState, Process, ReportedCommand
from mux_split.shell import ShellClient, run_json


class RexPane(BaseModel):
    """A Rex block a new pane is placed beside, by its ID."""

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


class RexAPISupport(BaseModel):
    model_config = ConfigDict(frozen=True, hide_input_in_errors=True)

    api_revision: int

    @model_validator(mode="after")
    def supported(self) -> RexAPISupport:
        if self.api_revision < 31:
            raise ValueError(
                "mux-split needs the pane's running Rex server and CLI at stable 1.0.1/API 31 or later"
            )
        return self


class RexLocalServer(RexAPISupport):
    """A discovered local server, pinned for every read and placement."""

    model_config = ConfigDict(frozen=True, hide_input_in_errors=True)

    endpoint: AnyUrl

    @model_validator(mode="after")
    def local(self) -> RexLocalServer:
        if (
            self.endpoint.scheme != "unix"
            or self.endpoint.host
            or not self.endpoint.path
            or not self.endpoint.path.startswith("/")
        ):
            raise ValueError(
                "the Rex key helper must run on the pane's machine, against its local Unix socket"
            )
        return self

    def command(self, *args: str) -> list[str]:
        return ["rex", "--autostart=false", "-S", str(self.endpoint), *args]


# --- What a block shows -------------------------------------------------------------------


class RexProcessIdentity(BaseModel):
    model_config = ConfigDict(frozen=True, hide_input_in_errors=True)

    pid: int = Field(strict=True)
    name: str = Field(strict=True)

    def same_process(self, other: RexProcessIdentity) -> bool:
        return self.pid == other.pid and self.name == other.name


class RexForeground(RexProcessIdentity):
    path: Path | None = None
    invoked_path: Path | None = None
    argv0: str | None = None
    # Rex's own finding of the script an interpreter runs.
    script: Path | None = None
    cwd: Path | None = None


class RexChild(BaseModel):
    """The block's first process, usually its shell."""

    cwd: Path | None = None


class RexProcess(BaseModel):
    model_config = ConfigDict(hide_input_in_errors=True)

    foreground: RexForeground | None = None
    # The foreground's parent first, up to the block's first process; absent when the
    # foreground is that first process.
    ancestors: list[RexProcessIdentity] = []
    child: RexChild | None = None

    def owns(self, record: RexResumeRecord) -> bool:
        """Whether the record's owner runs the foreground job: it is the foreground, as
        OpenCode is, or above it, as the agy wrapper is. A program that exited is in
        neither; one suspended with Ctrl-Z is below the shell that is foreground again."""
        chain = [*filter(None, [self.foreground]), *self.ancestors]
        return any(record.owner.same_process(process) for process in chain)

    def process(self, block_id: str) -> Process:
        if self.foreground is None:
            raise RuntimeError(f"nothing runs in Rex block {block_id}")
        fg = self.foreground
        words = (fg.name, fg.path, fg.invoked_path, fg.argv0, fg.script)
        return Process(
            pid=fg.pid,
            program=fg.name,
            names=frozenset(Path(word).name for word in words if word),
            script=str(fg.script) if fg.script else None,
            cwd=fg.cwd or (self.child.cwd if self.child else None),
        )


class RexResumeRecord(BaseModel):
    model_config = ConfigDict(hide_input_in_errors=True)

    owner: RexProcessIdentity
    # None for a program's own report; Rex fills it for commands it detected.
    source: str | None = None
    command: list[str]
    # The raw report, when Rex's restart policy rewrote `command`.
    reported_command: list[str] | None = None
    cwd: Path

    def reported(self) -> ReportedCommand:
        command = (
            self.reported_command if self.reported_command is not None else self.command
        )
        return ReportedCommand(argv=tuple(command), cwd=self.cwd)


class RexResumeRecords(BaseModel):
    model_config = ConfigDict(hide_input_in_errors=True)

    records: list[RexResumeRecord]

    def live(self, process: RexProcess, block_id: str) -> ReportedCommand | None:
        """The program's own report from the foreground job. Detected launch commands
        and the restart policy's choice never stand in for it."""
        owned = [r for r in self.records if r.source is None and process.owns(r)]
        if len(owned) > 1:
            raise RuntimeError(
                f"Rex block {block_id} has more than one OSC 7577 report from its foreground"
            )
        return owned[0].reported() if owned else None


class RexBlockDetails(BaseModel):
    block_id: str
    creator_name: str
    placement: str


class RexBlockInspection(BaseModel):
    session_id: str
    block: RexBlockDetails

    def anchor(self, block_id: str, session_id: str) -> RexPane:
        if self.session_id != session_id or self.block.block_id != block_id:
            raise RuntimeError(
                "the local Rex runtime does not own the captured session/block"
            )
        if (
            self.block.creator_name != "com.superlogical.terminal"
            or self.block.placement != "placed"
        ):
            raise RuntimeError("Focus a placed Rex terminal pane")
        return RexPane(rex_block=block_id)


def rex_anchor(
    shell: ShellClient, *, block_id: str, session_id: str
) -> tuple[RexLocalServer, RexPane]:
    """The local server that owns the captured block, checked before anything is read
    from the block."""
    RexAPISupport.model_validate(
        run_json(shell, ["rex", "--autostart=false", "version", "--json"])
    )
    rex = RexLocalServer.model_validate(
        run_json(shell, ["rex", "--autostart=false", "whoami", "--json"])
    )
    inspection = RexBlockInspection.model_validate(
        run_json(shell, rex.command("block", "inspect", block_id, "--json"))
    )
    return rex, inspection.anchor(block_id, session_id)


def block_state(shell: ShellClient, *, rex: RexLocalServer, block_id: str) -> PaneState:
    """What the block shows. The report is read before the foreground, so a program that
    exits in between leaves a report no live process owns."""
    records = RexResumeRecords.model_validate(
        run_json(
            shell,
            rex.command("block", "call", "-b", block_id, "program_resume_records"),
        )
    )
    process = RexProcess.model_validate(
        run_json(shell, rex.command("block", "call", "-b", block_id, "process"))
    )
    foreground = process.process(block_id)
    return foreground.state(records.live(process, block_id))


# --- Placing a block ----------------------------------------------------------------------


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


def show_in_rex(
    shell: ShellClient,
    *,
    rex: RexLocalServer | None,
    pane: RexPane,
    launch: Launch,
    focus: bool,
    keep_open: bool,
) -> str:
    """Splits pane to the right with launch and returns the new block's ID. Rex starts
    the command in the pane machine's login shell, so its PATH finds the osc7577 wrappers
    and mise's tools, which the Rex server's own PATH lacks."""
    argv = [
        *(rex.command() if rex else ["rex"]),
        "split",
        "--json",
        "-b",
        pane.rex_block,
    ]
    argv += ["--split", "right", f"--focus={str(focus).lower()}"]
    if keep_open:
        argv.append("--keep-open")
    if launch.cwd is not None:
        argv += ["--cwd", str(launch.cwd)]
    if launch.argv:
        argv += ["--", *launch.argv]
    return RexSplit.model_validate(run_json(shell, argv)).new


def rex_where(shell: ShellClient, *, rex: RexLocalServer | None, pane: RexPane) -> str:
    """The tab of pane, as `<session> / <tab>`."""
    command = rex.command() if rex else ["rex"]
    block = run_json(shell, [*command, "block", "inspect", pane.rex_block, "--json"])
    # A full block ID also names its session, so it can stand for the session.
    session = run_json(
        shell, [*command, "session", "inspect", pane.rex_block, "--json"]
    )
    return RexSession.model_validate(session).where(
        RexBlock.model_validate(block).window_id
    )
