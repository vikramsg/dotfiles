"""The CLIs mux-split splits and forks, and the state of the pane a key was pressed in.

A pane is in one of three states, each of which answers both keys itself:

- `ActiveSession`: a live OSC 7577 report from the pane's foreground names an `App` session.
- `AppWithoutSession`: an `App` runs in the foreground and no live report names its
  session, such as OpenCode Mini, which reports nothing, or `opencode-native`'s Home,
  whose report names no session.
- `NoApp`: a shell or any other program, including one that reports OSC 7577 for itself.

Rex and Herdr decide which report is live (see `rex.py` and `herdr.py`); this module only
reads what a live report and the foreground process say. Nothing here runs a command.
"""

import posixpath
import re
import shlex
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Literal

from pydantic import AliasPath, AnyHttpUrl, BaseModel, ConfigDict, Field


class ForkRefused(RuntimeError):
    """The pane shows nothing that can be forked; raised before anything is changed."""


class Fork(BaseModel):
    """A session OpenCode forked, and its directory."""

    model_config = ConfigDict(frozen=True)

    id: str
    directory: Path = Field(validation_alias=AliasPath("location", "directory"))


class Launch(BaseModel):
    """What a new pane runs. Programs are named, not resolved, so the pane's login shell
    finds them on its PATH, including the OSC 7577 wrappers. No argv starts the machine's
    shell; no cwd leaves the directory to the multiplexer (Herdr: the source pane's)."""

    model_config = ConfigDict(frozen=True)

    cwd: Path | None
    argv: tuple[str, ...] = ()

    def __str__(self) -> str:
        program = shlex.join(self.argv) if self.argv else "a shell"
        return f"Open {program} in {self.cwd or 'the default directory'}"


class Placement(BaseModel):
    """The pane a split created, the pane it is right of, and that pane's tab as the user
    would name it."""

    model_config = ConfigDict(frozen=True)

    new: str
    anchor: str
    where: str

    def __str__(self) -> str:
        return f"Placed {self.new} right of {self.anchor} in {self.where}"


class Process(BaseModel):
    """A pane's foreground process, as the multiplexer reports it."""

    model_config = ConfigDict(frozen=True)

    pid: int
    # The name the multiplexer gives it, for messages.
    program: str
    # Basenames it runs as: its name, executable, argv[0] and, where the multiplexer
    # identifies one, its interpreter's script.
    names: frozenset[str]
    # The first argument of an interpreter, such as node's script, when the multiplexer
    # reports the command line; only the agy wrapper is recognised from it.
    script: str | None = None
    cwd: Path | None = None

    def state(self, live: ReportedCommand | None) -> PaneState:
        """What the pane shows, from this process and the OSC 7577 report its foreground
        job owns, if any. A malformed report from an `App` raises ValueError."""
        if live is not None:
            app = App.of_report(live.argv)
            if app is not None:
                return app.reported_state(live)
            # A program mux-split has no driver for reports itself: treat it as any other.
            return NoApp(program=self.program, cwd=self.cwd)
        app = App.of_process(self)
        if app is not None:
            return AppWithoutSession(app=app, launch=app.bare(self.cwd))
        return NoApp(program=self.program, cwd=self.cwd)


class ReportedCommand(BaseModel):
    """The command an OSC 7577 report says reopens the program, and where."""

    model_config = ConfigDict(frozen=True)

    argv: tuple[str, ...]
    cwd: Path


class App(StrEnum):
    """The CLIs with a driver. Another CLI needs a member here, its recognition in `runs`,
    and a parser for its report in `reported_state`."""

    OPENCODE = "opencode"
    OPENCODE_NATIVE = "opencode-native"
    AGY = "agy"

    @classmethod
    def of_process(cls, process: Process) -> App | None:
        return next((app for app in cls if app.runs(process)), None)

    @classmethod
    def of_report(cls, argv: tuple[str, ...]) -> App | None:
        program = posixpath.basename(argv[0]) if argv else ""
        return next((app for app in cls if program == app.value), None)

    def runs(self, process: Process) -> bool:
        match self:
            case App.OPENCODE:
                return bool(process.names & {"opencode", "opencode.exe"})
            case App.OPENCODE_NATIVE:
                return "opencode-native" in process.names
            case App.AGY:
                # Herdr names agy's job leader node; its script identifies the OSC runtime.
                runtime = process.script is not None and posixpath.normpath(
                    process.script
                ).endswith("/osc7577/plugins/agy/runtime/agy")
                return runtime or bool(process.names & {"agy", "antigravity"})

    def reported_state(
        self, reported: ReportedCommand
    ) -> ActiveSession | AppWithoutSession:
        """What this app's live report shows. A malformed report raises ValueError."""
        match self:
            case App.OPENCODE | App.OPENCODE_NATIVE:
                return OpenCodeTui.from_report(self, reported)
            case App.AGY:
                return ActiveSession(session=AgySession.from_report(reported))

    def bare(self, cwd: Path | None) -> Launch:
        return Launch(cwd=cwd, argv=(self.value,))


# --- OpenCode -----------------------------------------------------------------------------


class SharedServer(BaseModel):
    """OpenCode's shared local service, which `opencode api` reaches by default."""

    model_config = ConfigDict(frozen=True)

    kind: Literal["shared"] = "shared"

    def flags(self) -> tuple[str, ...]:
        return ()


class StandaloneServer(BaseModel):
    """A private server only its own TUI can reach, so its sessions cannot be forked."""

    model_config = ConfigDict(frozen=True)

    kind: Literal["standalone"] = "standalone"

    def flags(self) -> tuple[str, ...]:
        return ("--standalone",)


class RemoteServer(BaseModel):
    model_config = ConfigDict(frozen=True)

    kind: Literal["remote"] = "remote"
    url: AnyHttpUrl

    def flags(self) -> tuple[str, ...]:
        return ("--server", str(self.url))


class RemoteOrigin(BaseModel):
    """An OpenCode server reached with `--server`, and the directory on this machine the
    reported TUI runs in. The server's session directories may be on another machine, so
    a fork opens in this directory, as the osc7577 reporter resumes it."""

    model_config = ConfigDict(frozen=True)

    url: AnyHttpUrl
    cwd: Path


class ForkableOpenCode(BaseModel):
    """An OpenCode session on a server `opencode api` can reach: the shared local service,
    or a remote one. `opencode-native` uses the same servers."""

    model_config = ConfigDict(frozen=True)

    app: Literal[App.OPENCODE, App.OPENCODE_NATIVE]
    session_id: str
    auto: bool
    remote: RemoteOrigin | None

    @property
    def server(self) -> AnyHttpUrl | None:
        return self.remote.url if self.remote else None

    def launch(self, fork: Fork) -> Launch:
        """The fork in the source's program with its persistent flags: in the fork's
        directory on the shared service, in the reported directory on a remote one."""
        flags = ("--auto",) if self.auto else ()
        cwd = fork.directory
        if self.remote is not None:
            flags += ("--server", str(self.remote.url))
            cwd = self.remote.cwd
        return Launch(cwd=cwd, argv=(self.app.value, *flags, "--session", fork.id))


class OpenCodeTui(BaseModel):
    """What an OpenCode report says besides its session: the program, its persistent
    flags and the directory it runs in. The osc7577 OpenCode plugin
    (bin/osc7577/plugins/opencode/models.js) reports `opencode [--auto] [--standalone |
    --server <url>] --session <id>`. `opencode-native` reports for itself
    `opencode-native [--session <id>] [--standalone]`, without `--session` on its Home,
    and reports nothing under `--server`. Either shape is read with the same rules."""

    model_config = ConfigDict(frozen=True, hide_input_in_errors=True)

    app: Literal[App.OPENCODE, App.OPENCODE_NATIVE]
    auto: bool
    server: Annotated[
        SharedServer | StandaloneServer | RemoteServer, Field(discriminator="kind")
    ]
    cwd: Path

    @classmethod
    def from_report(
        cls,
        app: Literal[App.OPENCODE, App.OPENCODE_NATIVE],
        reported: ReportedCommand,
    ) -> ActiveSession | AppWithoutSession:
        """The reported session, or the app without one when the report names none."""
        session = None
        server = None
        standalone = False
        auto = False
        words = iter(reported.argv[1:])
        for word in words:
            flag, equals, value = word.partition("=")
            if flag in ("--session", "-s", "--server"):
                argument = value if equals else next(words, "")
                if not argument or argument.startswith("-"):
                    raise ValueError(f"the {app} report has no value for {flag}")
                if flag == "--server":
                    if server is not None:
                        raise ValueError(f"the {app} report has more than one --server")
                    server = argument
                else:
                    if session is not None:
                        raise ValueError(f"the {app} report has more than one session")
                    session = argument
            elif flag in ("--auto", "--standalone"):
                on = not equals or value.lower() not in ("false", "0", "no", "off")
                if flag == "--auto":
                    auto = on
                else:
                    standalone = on
            elif flag in ("--no-auto", "--no-standalone") and not equals:
                continue
            else:
                raise ValueError(f"the {app} report has an unsupported argument {flag}")
        if standalone and server is not None:
            raise ValueError(f"the {app} report has both --standalone and --server")
        if server is not None:
            connection = RemoteServer(url=server)
        elif standalone:
            connection = StandaloneServer()
        else:
            connection = SharedServer()
        tui = cls(app=app, auto=auto, server=connection, cwd=reported.cwd)
        if session is None:
            return AppWithoutSession(app=app, launch=tui.new())
        return ActiveSession(session=OpenCodeSession(tui=tui, session_id=session))

    def new(self) -> Launch:
        """A new TUI with the same persistent flags, in the reported directory."""
        auto = ("--auto",) if self.auto else ()
        return Launch(cwd=self.cwd, argv=(self.app.value, *auto, *self.server.flags()))


class OpenCodeSession(BaseModel):
    """The session an OpenCode report shows, and the TUI that shows it."""

    model_config = ConfigDict(frozen=True, hide_input_in_errors=True)

    tui: OpenCodeTui
    # OpenCode's session IDs only start with `ses`; `--session` can create one by name.
    session_id: str = Field(pattern=r"^ses")

    def new(self) -> Launch:
        return self.tui.new()

    def forkable(self) -> ForkableOpenCode:
        match self.tui.server:
            case StandaloneServer():
                raise ForkRefused(
                    "this OpenCode runs --standalone; its private server cannot be reached to fork the session"
                )
            case RemoteServer(url=url):
                return ForkableOpenCode(
                    app=self.tui.app,
                    session_id=self.session_id,
                    auto=self.tui.auto,
                    remote=RemoteOrigin(url=url, cwd=self.tui.cwd),
                )
            case SharedServer():
                return ForkableOpenCode(
                    app=self.tui.app,
                    session_id=self.session_id,
                    auto=self.tui.auto,
                    remote=None,
                )


# --- Antigravity --------------------------------------------------------------------------


class AgyFlag(StrEnum):
    """The flags the osc7577 agy wrapper (bin/osc7577/plugins/agy/models.js) keeps in a
    report: the persistent ones, and the conversation."""

    MODEL = "model"
    EFFORT = "effort"
    MODE = "mode"
    AGENT = "agent"
    ADD_DIR = "add-dir"
    PROJECT = "project"
    SANDBOX = "sandbox"
    DANGEROUSLY_SKIP_PERMISSIONS = "dangerously-skip-permissions"
    REMOTE_AGENT = "remote-agent"
    REMOTE_CONTROL = "remote-control"
    CONVERSATION = "conversation"

    def takes_value(self) -> bool:
        return self in (
            AgyFlag.MODEL,
            AgyFlag.EFFORT,
            AgyFlag.MODE,
            AgyFlag.AGENT,
            AgyFlag.ADD_DIR,
            AgyFlag.PROJECT,
            AgyFlag.CONVERSATION,
        )


class AgySession(BaseModel):
    """`agy <persistent flags> --conversation <id>`. agy takes Go flags: one or two dashes,
    with the value after `=` or as the next word; the flags keep their spelling."""

    model_config = ConfigDict(frozen=True, hide_input_in_errors=True)

    conversation_id: str = Field(min_length=1)
    flags: tuple[str, ...]
    cwd: Path

    @classmethod
    def from_report(cls, reported: ReportedCommand) -> AgySession:
        conversation = None
        flags: list[str] = []
        words = iter(reported.argv[1:])
        for word in words:
            spelling = re.fullmatch(r"(--?([a-z-]+))(?:=(.*))?", word, re.DOTALL)
            if spelling is None:
                # Not echoed: a word that is no flag may be a prompt.
                raise ValueError("the agy report has an argument that is not a flag")
            written, name, value = spelling.groups()
            try:
                flag = AgyFlag(name)
            except ValueError:
                raise ValueError(
                    f"the agy report has an unsupported argument {written}"
                ) from None
            spelled = [word]
            if flag.takes_value() and value is None:
                value = next(words, "")
                spelled.append(value)
            if flag.takes_value() and not value:
                raise ValueError(f"the agy report has no value for {written}")
            if flag is AgyFlag.CONVERSATION:
                if conversation is not None:
                    raise ValueError("the agy report has more than one conversation")
                conversation = value
            else:
                flags += spelled
        if conversation is None:
            raise ValueError("the agy report names no conversation")
        return cls(conversation_id=conversation, flags=tuple(flags), cwd=reported.cwd)

    def new(self) -> Launch:
        """A new agy with the same persistent flags, in the reported directory."""
        return Launch(cwd=self.cwd, argv=("agy", *self.flags))

    def forkable(self) -> ForkableOpenCode:
        raise ForkRefused("agy does not support forking conversations")


# --- What a pane shows --------------------------------------------------------------------


class ActiveSession(BaseModel):
    model_config = ConfigDict(frozen=True)

    session: OpenCodeSession | AgySession

    def new(self) -> Launch:
        return self.session.new()

    def forkable(self) -> ForkableOpenCode:
        return self.session.forkable()


class AppWithoutSession(BaseModel):
    model_config = ConfigDict(frozen=True)

    app: App
    # The app, with the persistent flags its report names, if any.
    launch: Launch

    def new(self) -> Launch:
        return self.launch

    def forkable(self) -> ForkableOpenCode:
        raise ForkRefused(f"{self.app} has no active session to fork")


class NoApp(BaseModel):
    model_config = ConfigDict(frozen=True)

    # The foreground program's name, for messages.
    program: str
    cwd: Path | None

    def new(self) -> Launch:
        return Launch(cwd=self.cwd)

    def forkable(self) -> ForkableOpenCode:
        raise ForkRefused(
            f"{self.program} is not opencode or agy; there is no session to fork"
        )


PaneState = ActiveSession | AppWithoutSession | NoApp
