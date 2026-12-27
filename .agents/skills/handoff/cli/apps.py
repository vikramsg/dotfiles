"""Herdr and Rex: worker panes, input, state and teardown."""

import json
import secrets
from collections.abc import Callable
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

from models import (
    ExitedPane,
    FrozenModel,
    HandoffError,
    HerdrPlacement,
    LivePane,
    PaneState,
    Placement,
    RexPlacement,
)
from processes import Commands


@runtime_checkable
class AppRuntime(Protocol):
    @property
    def placement(self) -> Placement: ...
    def send_line(self, text: str) -> None: ...
    def interrupt_pane(self) -> None: ...
    def capture(self) -> str: ...
    def process_state(self) -> PaneState: ...
    def diagnostic_fields(self) -> dict[str, Any]: ...
    def close(self) -> None: ...


class App[P: Placement](Protocol):
    """A terminal app that opens worker panes and finds them again by placement."""

    def open_pane(self, worktree: Path, title: str, argv: list[str]) -> AppRuntime: ...
    def pane(self, placement: P) -> AppRuntime: ...


class HerdrApp(FrozenModel):
    commands: Commands

    def open_pane(self, worktree: Path, title: str, argv: list[str]) -> HerdrPane:
        # --no-parent lets the worker outlive the coordinator's terminal.
        terminal = start_herdr_terminal(self.commands, worktree, argv)
        try:
            tab_id = "tb" + secrets.token_hex(16)
            space_id = "sp" + secrets.token_hex(16)
            block = {
                "id": "p" + secrets.token_hex(16),
                "type": "block",
                "content": {"terminal": terminal},
                "size": {"weight": 1.0},
            }
            column = {
                "id": "s" + secrets.token_hex(16),
                "type": "column",
                "size": {"weight": 1.0},
                "children": [block],
            }
            root = {"id": tab_id, "type": "row", "children": [column]}
            space = {
                "folder": str(worktree),
                "id": space_id,
                "name": "",
                "tabs": [{"id": tab_id, "name": "", "root": root}],
            }
            update_spaces(self.commands, lambda spaces: [*spaces, space])
        except HandoffError as error:
            raise HandoffError(f"{error}; kept Herdr terminal {terminal}") from error
        return self.pane(HerdrPlacement(terminal=terminal, space_id=space_id))

    def pane(self, placement: HerdrPlacement) -> HerdrPane:
        return HerdrPane(commands=self.commands, placement=placement)


class HerdrPane(FrozenModel):
    commands: Commands
    placement: HerdrPlacement

    def send_line(self, text: str) -> None:
        self.commands.run(["hc", "send", self.placement.terminal, text])

    def interrupt_pane(self) -> None:
        self.commands.run(["hc", "keys", self.placement.terminal, "ctrl+c"])

    def capture(self) -> str:
        result = self.commands.capture(["hc", "read", self.placement.terminal, "--lines", "0"])
        if result.returncode != 0 and not hc_not_found(result.stderr):
            raise HandoffError(f"hc read {self.placement.terminal}: {result.stderr.strip() or result.stdout.strip()}")
        return result.stdout if result.returncode == 0 else ""

    def process_state(self) -> PaneState:
        terminal = self.placement.terminal
        result = self.commands.capture(["hc", "get", terminal, "--json"])
        if result.returncode != 0:
            if hc_not_found(result.stderr):
                return ExitedPane(evidence={"missing": terminal})
            raise HandoffError(f"hc get {terminal}: {result.stderr.strip() or result.stdout.strip()}")
        data = json.loads(result.stdout)
        return LivePane(evidence=data) if data["state"] == "live" else ExitedPane(evidence=data)

    def diagnostic_fields(self) -> dict[str, Any]:
        return {"terminal_live": isinstance(self.process_state(), LivePane)}

    def close(self) -> None:
        closing: list[str] = []

        def without_space(spaces: list[dict[str, Any]]) -> list[dict[str, Any]]:
            nonlocal closing
            closing = [
                terminal
                for space in spaces
                if space["id"] == self.placement.space_id
                for terminal in space_terminals(space)
            ]
            closing.append(self.placement.terminal)
            return [space for space in spaces if space["id"] != self.placement.space_id]

        update_spaces(self.commands, without_space)
        for terminal in dict.fromkeys(closing):
            reap_herdr_terminal(self.commands, terminal)


class RexApp(FrozenModel):
    commands: Commands
    coordinator_block: str | None

    def open_pane(self, worktree: Path, title: str, argv: list[str]) -> RexPane:
        if self.coordinator_block is None:
            raise HandoffError("REX_BLOCK is not set: this is not a Rex block")
        # Rex starts the program without a shell, so it needs the program's path.
        executable = self.commands.executable(argv[0])
        session = json.loads(self.commands.run(["rex", "block", "inspect", self.coordinator_block, "--json"]))[
            "session_id"
        ]
        window = json.loads(
            self.commands.run(
                [
                    "rex",
                    "window",
                    "new",
                    "-s",
                    session,
                    title,
                    "--cwd",
                    str(worktree),
                    "--focus=false",
                    "--keep-open",
                    "--shell",
                    "none",
                    "--json",
                    "--",
                    executable,
                    *argv[1:],
                ]
            )
        )
        return self.pane(RexPlacement(window_id=window["window_id"], block_id=window["block_ids"][0]))

    def pane(self, placement: RexPlacement) -> RexPane:
        return RexPane(commands=self.commands, placement=placement)


class RexPane(FrozenModel):
    commands: Commands
    placement: RexPlacement

    def send_line(self, text: str) -> None:
        self.commands.run(["rex", "send", "-b", self.placement.block_id, text])
        try:
            self.commands.run(["rex", "send-key", "-b", self.placement.block_id, "enter"])
        except HandoffError as error:
            raise HandoffError(f"{error}; text was typed but Enter was not confirmed; do not retry blindly") from error

    def interrupt_pane(self) -> None:
        self.commands.run(["rex", "send-key", "-b", self.placement.block_id, "ctrl+c"])

    def capture(self) -> str:
        return self.commands.run(["rex", "capture", "-b", self.placement.block_id, "--trim"])

    def process_state(self) -> PaneState:
        block_id = self.placement.block_id
        result = self.commands.capture(["rex", "block", "call", "-b", block_id, "process"])
        if result.returncode != 0:
            if rex_not_found(result.stderr):
                return ExitedPane(evidence={"missing": block_id})
            raise HandoffError(f"rex process {block_id}: {result.stderr.strip()}")
        data = json.loads(result.stdout)
        return LivePane(evidence=data) if data["last_exit"] is None else ExitedPane(evidence=data)

    def diagnostic_fields(self) -> dict[str, Any]:
        # Either OpenCode TUI can exit while its service session keeps running.
        return {}

    def close(self) -> None:
        self.commands.run(["rex", "window", "close", self.placement.window_id])


def start_herdr_terminal(commands: Commands, worktree: Path, argv: list[str]) -> str:
    reply = commands.run(["hc", "run", "--json", "--bg", "--no-parent", "--cwd", str(worktree), "--", *argv])
    return str(json.loads(reply)["address"])


def reap_herdr_terminal(commands: Commands, terminal: str) -> None:
    for command in ("kill", "rm"):
        result = commands.capture(["hc", command, terminal])
        if result.returncode != 0 and not hc_not_found(result.stderr):
            raise HandoffError(f"hc {command} {terminal}: {result.stderr.strip()}")


def space_terminals(space: object) -> list[str]:
    tabs = space.get("tabs") if isinstance(space, dict) else None
    if not isinstance(tabs, list) or not all(isinstance(tab, dict) for tab in tabs):
        raise HandoffError(f"a herdr-app space has a shape this CLI does not know: {space!r}")
    return [terminal for tab in tabs for terminal in terminals(tab.get("root"))]


def terminals(node: object) -> list[str]:
    if isinstance(node, dict):
        children = node.get("children")
        if node.get("type") in ("row", "column") and isinstance(children, list):
            return [terminal for child in children for terminal in terminals(child)]
        content = node.get("content")
        if node.get("type") == "block" and isinstance(content, dict):
            if isinstance(content.get("terminal"), str):
                return [content["terminal"]]
            # A mod block draws the mod's own view and holds no terminal of the space.
            if "terminal" not in content and isinstance(content.get("mod"), str):
                return []
    raise HandoffError(f"a herdr-app layout node has a shape this CLI does not know: {node!r}")


def hc_not_found(stderr: str) -> bool:
    try:
        return bool(json.loads(stderr)["error"]["kind"] == "not_found")
    except ValueError, KeyError, TypeError:
        return False


def rex_not_found(stderr: str) -> bool:
    return "not_found" in stderr or "not found" in stderr.lower()


def read_herdr_document(commands: Commands) -> tuple[dict[str, Any], int]:
    reply = hc_rpc(commands, "doc.get", {"name": "herdr-app"})
    if "error" in reply:
        raise HandoffError(f"doc.get herdr-app: {reply['error']}")
    value, version = reply["result"]["value"], reply["result"]["version"]
    if value is None:
        value = {"spaces": []}
    if not isinstance(value, dict) or not isinstance(value.get("spaces"), list):
        raise HandoffError(f"the herdr-app document has a shape this CLI does not know: {value!r}")
    return value, version


def update_spaces(commands: Commands, change: Callable[[list[dict[str, Any]]], list[dict[str, Any]]]) -> None:
    """Versioned document write; retry the app's concurrent updates up to five attempts."""
    error = None
    for _ in range(5):
        value, version = read_herdr_document(commands)
        spaces = change(value["spaces"])
        if spaces is value["spaces"]:
            return
        value["spaces"] = spaces
        reply = hc_rpc(commands, "doc.set", {"name": "herdr-app", "value": value, "version": version})
        if "error" not in reply:
            return
        error = reply["error"]
    raise HandoffError(f"doc.set herdr-app kept losing to other writes: {error}")


def hc_rpc(commands: Commands, method: str, params: dict[str, Any]) -> dict[str, Any]:
    calls = [
        {"jsonrpc": "2.0", "id": 0, "method": "hello", "params": {}},
        {"jsonrpc": "2.0", "id": 1, "method": method, "params": params},
    ]
    result = commands.capture(["hc", "connect"], stdin="".join(json.dumps(call) + "\n" for call in calls))
    replies = {reply.get("id"): reply for reply in map(json.loads, filter(str.strip, result.stdout.splitlines()))}
    if 1 not in replies:
        raise HandoffError(f"hc connect gave no reply to {method}: {result.stderr.strip()}")
    return replies[1]
