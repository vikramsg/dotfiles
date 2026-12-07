"""mux-split: split or fork what a Rex or Herdr pane shows into a pane to its right.

Inner to outer: `shell` runs every command; `opencode` reads and forks OpenCode sessions,
and `agy` forks agy conversations; `apps` turns a pane's live OSC 7577 report and foreground
into a `PaneState`, which answers both keys; `rex` and `herdr` read that state and place
panes. The runs here put those steps in order, and main() alone reads the settings, the
arguments and PATH.
"""

import argparse
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Annotated, TextIO

from pydantic import Field, TypeAdapter, ValidationError
from pydantic_settings import BaseSettings

from mux_split.agy import fork_conversation
from mux_split.apps import App, Fork, ForkableAgy, ForkableOpenCode, Launch, Placement
from mux_split.herdr import HerdrPane, place_in_herdr, terminal_state
from mux_split.opencode import (
    CommandPrompt,
    admit_message,
    command_prompt,
    fork_boundary,
    fork_session,
    history,
)
from mux_split.rex import (
    RexLocalServer,
    RexPane,
    block_state,
    rex_anchor,
    rex_where,
    show_in_rex,
)
from mux_split.shell import ShellClient, SubprocessShell

# Rex first, and only when RexPane accepts the environment; otherwise Herdr.
Pane = Annotated[RexPane | HerdrPane, Field(union_mode="left_to_right")]


def fork_into_rex(
    shell: ShellClient,
    *,
    pane: RexPane,
    fork: Fork,
    source: ForkableOpenCode,
    opencode: Path,
    rex: RexLocalServer | None,
    announce_block: bool,
) -> Placement:
    """Tell the fork to wait and show it right of pane, keeping the focus.

    Rex gives the new block's ID only after showing it. With announce_block, that ID
    follows as a prompt that doesn't wake an idle session, but a running turn can still
    consume it. If announcing the ID or reading the placement labels fails, the block
    stays open.
    """
    admit_message(
        shell,
        opencode=opencode,
        fork=fork,
        text=f"You were forked from OpenCode session {source.session_id} in Rex block "
        f"{pane.rex_block}. Stop and wait for instructions.",
        resume=True,
        server=source.server,
    )
    new = show_in_rex(
        shell,
        rex=rex,
        pane=pane,
        launch=source.launch(fork),
        focus=False,
        keep_open=True,
    )
    if announce_block:
        admit_message(
            shell,
            opencode=opencode,
            fork=fork,
            text=f"You run in Rex block {new}.",
            resume=False,
            server=source.server,
        )
    return Placement(
        new=new,
        anchor=pane.rex_block,
        where=rex_where(shell, rex=rex, pane=pane),
        focus=False,
    )


def fork_into_herdr(
    shell: ShellClient,
    *,
    pane: HerdrPane,
    fork: Fork,
    source: ForkableOpenCode,
    opencode: Path,
) -> Placement:
    """Show the fork right of pane, after telling it where it came from and runs."""

    def tell(new: str) -> None:
        admit_message(
            shell,
            opencode=opencode,
            fork=fork,
            text=f"You were forked from OpenCode session {source.session_id} in Herdr terminal "
            f"{pane.hc_terminal_id}. You run in Herdr terminal {new}. "
            "Stop and wait for instructions.",
            resume=True,
            server=source.server,
        )

    return place_in_herdr(
        shell, pane=pane, launch=source.launch(fork), focus=False, before_shown=tell
    )


def fork_now(
    shell: ShellClient, *, source: ForkableOpenCode, opencode: Path, out: TextIO
) -> Fork:
    """All of the source session, forked. Its ID is written to out at once, so the user
    can still open the fork if placing it fails."""
    fork = fork_session(
        shell,
        opencode=opencode,
        parent_id=source.session_id,
        before=None,
        server=source.server,
    )
    print(f"Forked OpenCode session: {fork.id}", file=out, flush=True)
    return fork


def fork_agy(
    shell: ShellClient, *, source: ForkableAgy, agy: Path, out: TextIO
) -> Launch:
    """All of the source conversation, forked, and the launch that opens the fork. Its ID
    is written to out at once, so the user can still open the fork if placing it fails.
    Nothing is said to the fork: any ACP prompt would start a model turn."""
    fork_id = fork_conversation(shell, agy=agy, source=source)
    print(f"Forked agy conversation: {fork_id}", file=out, flush=True)
    return source.launch(fork_id)


# --- The keys -----------------------------------------------------------------------------


def new_in_rex(shell: ShellClient, *, block_id: str, session_id: str) -> Placement:
    """Opens what the block shows, new, in a focused block to its right."""
    rex, pane = rex_anchor(shell, block_id=block_id, session_id=session_id)
    launch = block_state(shell, rex=rex, block_id=block_id).new()
    new = show_in_rex(
        shell, rex=rex, pane=pane, launch=launch, focus=True, keep_open=False
    )
    return Placement(
        new=new, anchor=block_id, where=rex_where(shell, rex=rex, pane=pane), focus=True
    )


def fork_in_rex(
    shell: ShellClient,
    *,
    block_id: str,
    session_id: str,
    which: Callable[[str], str | None],
    out: TextIO,
) -> Placement:
    """Forks the session or conversation the block shows into a block to its right,
    keeping the focus. Nothing is changed when the block shows nothing to fork, or when
    PATH lacks its app. which finds an app on this machine's PATH."""
    rex, pane = rex_anchor(shell, block_id=block_id, session_id=session_id)
    match block_state(shell, rex=rex, block_id=block_id).forkable():
        case ForkableOpenCode() as source:
            opencode = App.OPENCODE.executable(which)
            fork = fork_now(shell, source=source, opencode=opencode, out=out)
            return fork_into_rex(
                shell,
                pane=pane,
                fork=fork,
                source=source,
                opencode=opencode,
                rex=rex,
                announce_block=False,
            )
        case ForkableAgy() as source:
            launch = fork_agy(
                shell, source=source, agy=App.AGY.executable(which), out=out
            )
            new = show_in_rex(
                shell, rex=rex, pane=pane, launch=launch, focus=False, keep_open=True
            )
            return Placement(
                new=new,
                anchor=block_id,
                where=rex_where(shell, rex=rex, pane=pane),
                focus=False,
            )


def new_in_herdr(
    shell: ShellClient, *, pane: HerdrPane, terminals_file: Path
) -> Placement:
    """Opens what the terminal shows, new, right of its pane; the app focuses it."""
    state = terminal_state(
        shell, terminal=pane.hc_terminal_id, terminals_file=terminals_file
    )
    return place_in_herdr(
        shell, pane=pane, launch=state.new(), focus=True, before_shown=lambda new: None
    )


def fork_in_herdr(
    shell: ShellClient,
    *,
    pane: HerdrPane,
    which: Callable[[str], str | None],
    terminals_file: Path,
    out: TextIO,
) -> Placement:
    """Forks the session or conversation the terminal shows right of its pane, keeping
    the focus. Nothing is changed when the terminal shows nothing to fork, or when PATH
    lacks its app. which finds an app on this machine's PATH."""
    state = terminal_state(
        shell, terminal=pane.hc_terminal_id, terminals_file=terminals_file
    )
    match state.forkable():
        case ForkableOpenCode() as source:
            opencode = App.OPENCODE.executable(which)
            fork = fork_now(shell, source=source, opencode=opencode, out=out)
            return fork_into_herdr(
                shell, pane=pane, fork=fork, source=source, opencode=opencode
            )
        case ForkableAgy() as source:
            launch = fork_agy(
                shell, source=source, agy=App.AGY.executable(which), out=out
            )
            return place_in_herdr(
                shell,
                pane=pane,
                launch=launch,
                focus=False,
                before_shown=lambda new: None,
            )


# --- /split -------------------------------------------------------------------------------


def split(
    *,
    parent_id: str,
    pane: Pane,
    shell: ShellClient,
    opencode: Path,
    prompt: CommandPrompt,
    out: TextIO,
) -> Placement:
    """Forks the calling session before its /split message and shows the fork right of
    pane, which tells the fork where it came from and runs. A failure after the fork leaves
    the fork in OpenCode; its ID is written to out first, so the user can still open it."""
    before = fork_boundary(
        history(shell, opencode=opencode, session_id=parent_id), prompt
    )
    fork = fork_session(shell, opencode=opencode, parent_id=parent_id, before=before)
    print(f"Forked OpenCode session: {fork.id}", file=out, flush=True)
    # The shared local service, which the calling shell's `opencode api` reached.
    source = ForkableOpenCode(session_id=parent_id, auto=False, remote=None)
    match pane:
        case RexPane():
            return fork_into_rex(
                shell,
                pane=pane,
                fork=fork,
                source=source,
                opencode=opencode,
                rex=None,
                announce_block=True,
            )
        case HerdrPane():
            return fork_into_herdr(
                shell, pane=pane, fork=fork, source=source, opencode=opencode
            )


class Settings(BaseSettings):
    """The calling shell's environment. Only main() reads it."""

    # Set in OpenCode's shell, so for /split; the keys find the session themselves.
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


def parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="mux-split",
        description="Split or fork what a Rex block or Herdr terminal shows into a pane to its "
        "right. It changes nothing when the pane's state does not allow the action.",
    )
    verbs = parser.add_subparsers(dest="verb", required=True)
    for verb, help in (
        ("new", "open the same app, new, or a shell, in a focused pane"),
        (
            "fork",
            "fork the shown OpenCode session or agy conversation into a pane, keeping the focus",
        ),
    ):
        key = verbs.add_parser(verb, help=help)
        target = key.add_mutually_exclusive_group(required=True)
        target.add_argument(
            "--terminal",
            metavar="ID",
            help="a Herdr terminal on this machine, such as t3",
        )
        target.add_argument("--rex-block", metavar="ID", help="a Rex block")
        key.add_argument(
            "--rex-session",
            metavar="ID",
            help="the captured Rex session holding --rex-block",
        )
        key.add_argument(
            "--json", action="store_true", help="print the placement as one JSON line"
        )
    verbs.add_parser(
        "split",
        help="OpenCode's /split: fork the calling session before its /split message",
    )
    return parser


def run_key(
    args: argparse.Namespace,
    *,
    which: Callable[[str], str | None],
    terminals_file: Path,
) -> Placement:
    """The key's run. which finds an app on this machine's PATH, needed only to fork."""
    shell = SubprocessShell()
    if args.rex_block:
        if args.verb == "new":
            return new_in_rex(
                shell, block_id=args.rex_block, session_id=args.rex_session
            )
        return fork_in_rex(
            shell,
            block_id=args.rex_block,
            session_id=args.rex_session,
            which=which,
            out=sys.stdout,
        )
    pane = HerdrPane(hc_terminal_id=args.terminal)
    if args.verb == "new":
        return new_in_herdr(shell, pane=pane, terminals_file=terminals_file)
    return fork_in_herdr(
        shell,
        pane=pane,
        which=which,
        terminals_file=terminals_file,
        out=sys.stdout,
    )


def main() -> None:
    cli = parser()
    args = cli.parse_args()
    if args.verb != "split":
        if args.terminal is not None and (
            not args.terminal or args.rex_session is not None
        ):
            cli.error("--terminal takes a non-empty ID and no --rex-session")
        if args.terminal is None and not (args.rex_block and args.rex_session):
            cli.error(
                "--rex-block and --rex-session must be given together as non-empty IDs"
            )
        try:
            placement = run_key(
                args,
                which=shutil.which,
                terminals_file=Settings().terminals_file(),
            )
        except (RuntimeError, OSError, ValueError, subprocess.TimeoutExpired) as error:
            sys.exit(f"mux-split: {error}")
        print(placement.model_dump_json() if args.json else placement)
        return
    settings = Settings()
    if not settings.opencode_session_id:
        sys.exit("/split: run it from an OpenCode session")
    try:
        pane = TypeAdapter(Pane).validate_python(settings.model_dump())
    except ValidationError:
        sys.exit("/split: run it from an OpenCode session in a Herdr or Rex pane")
    opencode = shutil.which("opencode")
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
