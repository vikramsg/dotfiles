"""mux-split: split or fork what a Rex or Herdr pane shows into a pane to its right.

Inner to outer: `shell` runs every command; `opencode` forks OpenCode sessions; `apps`
turns a pane's live OSC 7577 report and foreground into a `PaneState`, which answers both
keys; `rex` reads that state and places blocks, `herdr` only reads it, as the Herdr app
places the pane. The runs here put those steps in order, and main() alone reads the
settings, the arguments and PATH.
"""

import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import TextIO

from pydantic_settings import BaseSettings

from mux_split.apps import Fork, ForkableOpenCode, Launch, Placement
from mux_split.herdr import terminal_state
from mux_split.opencode import admit_message, fork_session
from mux_split.rex import (
    RexLocalServer,
    RexPane,
    block_state,
    rex_anchor,
    rex_where,
    show_in_rex,
)
from mux_split.shell import ShellClient, SubprocessShell


def fork_into_rex(
    shell: ShellClient,
    *,
    pane: RexPane,
    fork: Fork,
    source: ForkableOpenCode,
    opencode: Path,
    rex: RexLocalServer,
) -> Placement:
    """Tell the fork to wait and show it right of pane, keeping the focus. If reading the
    placement labels fails, the block stays open."""
    admit_message(
        shell,
        opencode=opencode,
        fork=fork,
        text=f"You were forked from OpenCode session {source.session_id} in Rex block "
        f"{pane.rex_block}. Stop and wait for instructions.",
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
    return Placement(
        new=new, anchor=pane.rex_block, where=rex_where(shell, rex=rex, pane=pane)
    )


def fork_now(
    shell: ShellClient,
    *,
    source: ForkableOpenCode,
    opencode: Path,
    out: TextIO,
    as_json: bool = False,
) -> Fork:
    """All of the source session, forked. Its ID is written to out at once, as
    `{"forked": "<id>"}` when as_json, so the user can still open the fork if a later
    step fails."""
    fork = fork_session(
        shell, opencode=opencode, parent_id=source.session_id, server=source.server
    )
    notice = (
        json.dumps({"forked": fork.id})
        if as_json
        else f"Forked OpenCode session: {fork.id}"
    )
    print(notice, file=out, flush=True)
    return fork


# --- The keys -----------------------------------------------------------------------------


def new_in_rex(shell: ShellClient, *, block_id: str, session_id: str) -> Placement:
    """Opens what the block shows, new, in a focused block to its right."""
    rex, pane = rex_anchor(shell, block_id=block_id, session_id=session_id)
    launch = block_state(shell, rex=rex, block_id=block_id).new()
    new = show_in_rex(
        shell, rex=rex, pane=pane, launch=launch, focus=True, keep_open=False
    )
    return Placement(
        new=new, anchor=block_id, where=rex_where(shell, rex=rex, pane=pane)
    )


def fork_in_rex(
    shell: ShellClient,
    *,
    block_id: str,
    session_id: str,
    opencode: Path,
    out: TextIO,
    as_json: bool = False,
) -> Placement:
    """Forks the session the block shows into a block to its right, keeping the focus.
    Nothing is changed when the block shows nothing to fork."""
    rex, pane = rex_anchor(shell, block_id=block_id, session_id=session_id)
    source = block_state(shell, rex=rex, block_id=block_id).forkable()
    fork = fork_now(shell, source=source, opencode=opencode, out=out, as_json=as_json)
    return fork_into_rex(
        shell,
        pane=pane,
        fork=fork,
        source=source,
        opencode=opencode,
        rex=rex,
    )


def new_in_herdr(shell: ShellClient, *, terminal: str, terminals_file: Path) -> Launch:
    """What to open, new, right of the terminal's pane; the app opens and focuses it."""
    return terminal_state(shell, terminal=terminal, terminals_file=terminals_file).new()


def fork_in_herdr(
    shell: ShellClient,
    *,
    terminal: str,
    opencode: Path,
    terminals_file: Path,
    out: TextIO,
) -> Launch:
    """Forks the session the terminal shows and tells the fork to wait; the app opens the
    returned launch right of the terminal's pane. Nothing is changed when the terminal
    shows nothing to fork."""
    source = terminal_state(
        shell, terminal=terminal, terminals_file=terminals_file
    ).forkable()
    fork = fork_now(shell, source=source, opencode=opencode, out=out)
    admit_message(
        shell,
        opencode=opencode,
        fork=fork,
        text=f"You were forked from OpenCode session {source.session_id} in Herdr "
        f"terminal {terminal}. Stop and wait for instructions.",
        server=source.server,
    )
    return source.launch(fork)


class Settings(BaseSettings):
    """The calling shell's environment. Only main() reads it."""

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
        ("fork", "fork the shown OpenCode session into a pane, keeping the focus"),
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
            "--json",
            action="store_true",
            help='in Rex, print one JSON object per line: {"forked": <id>} once a fork '
            'exists, then the placement or {"error": <message>}; in Herdr, print the '
            "launch (cwd, argv) as one JSON line",
        )
    return parser


def run_key(
    args: argparse.Namespace, *, opencode: str | None, terminals_file: Path
) -> Placement | Launch:
    """The key's run. opencode is its path on this machine, needed only to fork. Rex
    places the block itself; for Herdr, the launch is returned for the app to open."""
    shell = SubprocessShell()
    if args.verb == "fork" and not opencode:
        raise RuntimeError("opencode is not on PATH")
    if args.rex_block:
        if args.verb == "new":
            return new_in_rex(
                shell, block_id=args.rex_block, session_id=args.rex_session
            )
        return fork_in_rex(
            shell,
            block_id=args.rex_block,
            session_id=args.rex_session,
            opencode=Path(opencode),
            out=sys.stdout,
            as_json=args.json,
        )
    if args.verb == "new":
        return new_in_herdr(
            shell, terminal=args.terminal, terminals_file=terminals_file
        )
    return fork_in_herdr(
        shell,
        terminal=args.terminal,
        opencode=Path(opencode),
        terminals_file=terminals_file,
        out=sys.stdout,
    )


def main() -> None:
    cli = parser()
    args = cli.parse_args()
    if args.terminal is not None and (
        not args.terminal or args.rex_session is not None
    ):
        cli.error("--terminal takes a non-empty ID and no --rex-session")
    if args.terminal is None and not (args.rex_block and args.rex_session):
        cli.error(
            "--rex-block and --rex-session must be given together as non-empty IDs"
        )
    try:
        result = run_key(
            args,
            opencode=shutil.which("opencode"),
            terminals_file=Settings().terminals_file(),
        )
    except (RuntimeError, OSError, ValueError, subprocess.TimeoutExpired) as error:
        if args.json and args.rex_block:
            print(json.dumps({"error": str(error)}), flush=True)
            sys.exit(1)
        sys.exit(f"mux-split: {error}")
    print(result.model_dump_json() if args.json else result)
