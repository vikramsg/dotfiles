"""rex-sidebar: the commands behind the Rex right sidebar (rex/sidebar.lua).

Each Rex tab's sidebar is one Neovim that listens on a socket named after its Rex block.
Leaf and rexdiff run in a Snacks terminal float inside that Neovim, and their editor is
`rex-sidebar edit`, which opens files in the same Neovim through `$NVIM`. The reaper closes
hidden Neovims whose tab has closed. main() alone reads the environment, the arguments and
PATH, and runs or execs commands.
"""

import argparse
import json
import os
import re
import shlex
import subprocess
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from enum import StrEnum
from importlib.resources import files
from pathlib import Path


class SidebarError(RuntimeError):
    """A failure to report to the user as one line."""


Run = Callable[[Sequence[str]], subprocess.CompletedProcess[str]]


@dataclass(frozen=True)
class BlockId:
    """A Rex block ID, `block:<uuid>`."""

    uuid: str

    @classmethod
    def parse(cls, raw: str) -> BlockId:
        match = re.fullmatch(r"block:([0-9a-f-]{36})", raw)
        if not match:
            raise SidebarError(f"not a Rex block ID: {raw!r}")
        return cls(uuid=match.group(1))

    def socket(self, state_home: Path) -> Path:
        """The socket the sidebar Neovim in this block listens on. Under the state directory,
        not $TMPDIR: on macOS a socket path may hold 103 bytes, and $TMPDIR uses about 50."""
        return state_home / "rex-sidebar" / f"{self.uuid}.sock"


class Tool(StrEnum):
    """A review tool shown in a float in the sidebar Neovim, installed by mise."""

    LEAF = "leaf"
    REXDIFF = "rexdiff"

    def args(self) -> list[str]:
        match self:
            case Tool.LEAF:
                return ["diff", "--branch"]
            case Tool.REXDIFF:
                return []

    def terminal_argv(self, binary: Path, editor: Path) -> list[str]:
        """The command Neovim's terminal runs. The tools open an editor in a new pane when
        they see a Rex, Herdr or tmux pane, so those variables are unset and `e` runs
        $VISUAL or $EDITOR (rexdiff reads $VISUAL first), which opens the file in this
        Neovim."""
        multiplexer = [
            "REX_BLOCK",
            "REX_SESSION",
            "HERDR_ENV",
            "HERDR_PANE_ID",
            "TMUX",
            "TMUX_PANE",
        ]
        command = shlex.join([str(editor), "edit"])
        return [
            "env",
            *(arg for name in multiplexer for arg in ("-u", name)),
            f"EDITOR={command}",
            f"VISUAL={command}",
            str(binary),
            *self.args(),
        ]


@dataclass(frozen=True)
class EditTarget:
    """What `$EDITOR [+LINE] PATH` asks to open."""

    path: Path
    line: int | None

    @classmethod
    def parse(cls, args: Sequence[str], cwd: Path) -> EditTarget:
        match args:
            case [line, path] if re.fullmatch(r"\+\d+", line):
                return cls(path=cwd / path, line=int(line[1:]))
            case [path] if not path.startswith("+"):
                return cls(path=cwd / path, line=None)
            case _:
                raise SidebarError(f"expected [+LINE] PATH, got {shlex.join(args)!r}")

    def payload(self) -> dict[str, object]:
        payload: dict[str, object] = {"path": str(self.path)}
        if self.line is not None:
            payload["line"] = self.line
        return payload


def remote_argv(server: str, function: str, payload: dict[str, object]) -> list[str]:
    """`nvim --remote-expr` calling `require("config.rex_sidebar").<function>(payload)` in
    the Neovim at server. The payload travels as JSON inside a Vim string literal, in which
    only a single quote needs escaping."""
    literal = "'" + json.dumps(payload).replace("'", "''") + "'"
    expr = f"luaeval('require(\"config.rex_sidebar\").{function}(_A)', json_decode({literal}))"
    return ["nvim", "--server", server, "--remote-expr", expr]


def call_nvim(run: Run, argv: Sequence[str]) -> None:
    result = run(argv)
    if result.returncode != 0:
        raise SidebarError(f"Neovim refused the call: {result.stderr.strip()}")


def resolve(run: Run, tool: Tool) -> Path:
    """mise's binary, not an unrelated program of the same name earlier on PATH, such as
    Homebrew's leaf-markdown-viewer, and not the shim, which needs mise on PATH."""
    result = run(["mise", "which", tool.value])
    if result.returncode != 0:
        raise SidebarError(
            f"{tool.value} is not installed on this machine: {result.stderr.strip()}"
        )
    return Path(result.stdout.strip())


def wait_for(
    socket: Path,
    *,
    timeout: float,
    now: Callable[[], float],
    sleep: Callable[[float], None],
) -> None:
    deadline = now() + timeout
    while not socket.exists():
        if now() >= deadline:
            raise SidebarError(
                f"Neovim is not listening on {socket}; quit it and press Cmd+E"
            )
        sleep(0.02)


def show_tool(
    run: Run,
    *,
    block: BlockId,
    tool: Tool,
    toggle: bool,
    editor: Path,
    state_home: Path,
    now: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
) -> None:
    """Show tool's float in the block's Neovim, or with toggle hide it when it has the
    cursor. Neovim makes its socket about 35 ms after it starts, and a press can start it,
    so the socket gets 5 s; a Neovim that never listens fails here, with a message, before
    Rex's 10 s limit on the command."""
    binary = resolve(run, tool)
    socket = block.socket(state_home)
    wait_for(socket, timeout=5, now=now, sleep=sleep)
    payload = {"argv": tool.terminal_argv(binary, editor), "toggle": toggle}
    call_nvim(run, remote_argv(str(socket), "show", payload))


def nvim_argv(block: BlockId, state_home: Path, args: Sequence[str]) -> list[str]:
    return ["nvim", "--listen", str(block.socket(state_home)), *args]


def reap_argv(endpoint: str, session: str, script: Path) -> list[str]:
    """The reaper on the session's own server; --autostart=false so a stopped server is
    not replaced by an empty one."""
    return [
        "rex",
        "--autostart=false",
        "-S",
        endpoint,
        "do",
        "-s",
        session,
        str(script),
    ]


def parser() -> argparse.ArgumentParser:
    cli = argparse.ArgumentParser(
        prog="rex-sidebar", description=__doc__.split("\n")[0]
    )
    commands = cli.add_subparsers(dest="command", required=True)
    nvim = commands.add_parser(
        "nvim", help="run Neovim listening on this Rex block's sidebar socket"
    )
    nvim.add_argument("args", nargs=argparse.REMAINDER)
    tool = commands.add_parser(
        "tool", help="show Leaf or rexdiff in the float of a sidebar Neovim"
    )
    tool.add_argument(
        "--toggle", action="store_true", help="hide the float if it has the cursor"
    )
    tool.add_argument("block", help="the sidebar Neovim's Rex block ID")
    tool.add_argument("tool", choices=[t.value for t in Tool])
    edit = commands.add_parser(
        "edit", help="open [+LINE] PATH in the Neovim of $NVIM (an $EDITOR)"
    )
    edit.add_argument("args", nargs=argparse.REMAINDER)
    reap = commands.add_parser(
        "reap", help="close hidden sidebar Neovims of closed tabs in a session"
    )
    reap.add_argument("-S", dest="endpoint", required=True, help="the Rex server")
    reap.add_argument("-s", dest="session", required=True, help="the Rex session ID")
    return cli


def run_captured(argv: Sequence[str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(argv, capture_output=True, text=True, check=False)


def main() -> None:
    args = parser().parse_args()
    state_home = Path(
        os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state"
    )
    try:
        match args.command:
            case "nvim":
                block = BlockId.parse(os.environ.get("REX_BLOCK", ""))
                argv = nvim_argv(block, state_home, args.args)
                block.socket(state_home).parent.mkdir(
                    mode=0o700, parents=True, exist_ok=True
                )
                os.execvp(argv[0], argv)
            case "tool":
                show_tool(
                    run_captured,
                    block=BlockId.parse(args.block),
                    tool=Tool(args.tool),
                    toggle=args.toggle,
                    # Invoked from PATH, argv[0] is the script's absolute path.
                    editor=Path(sys.argv[0]).absolute(),
                    state_home=state_home,
                )
            case "edit":
                server = os.environ.get("NVIM")
                if not server:
                    raise SidebarError("$NVIM is not set; run it in Neovim's terminal")
                target = EditTarget.parse(args.args, Path.cwd())
                call_nvim(run_captured, remote_argv(server, "edit", target.payload()))
            case "reap":
                script = Path(str(files("rex_sidebar") / "reaper.lua"))
                argv = reap_argv(args.endpoint, args.session, script)
                os.execvp(argv[0], argv)
    except (SidebarError, OSError) as error:
        sys.exit(f"rex-sidebar: {error}")
