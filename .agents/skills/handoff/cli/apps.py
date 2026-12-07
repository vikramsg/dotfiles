"""Worker-independent pane operations for Herdr and Rex."""

import json
import secrets
from collections.abc import Callable
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

from models import (
    Backend,
    Environment,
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
    def other_panes(self) -> list[str]: ...
    def close(self) -> None: ...


class HerdrRuntime(FrozenModel):
    commands: Commands
    placement: HerdrPlacement

    @classmethod
    def open_pane(cls, commands: Commands, worktree: Path, title: str, argv: list[str]) -> HerdrRuntime:
        # --no-parent lets the worker outlive the coordinator's terminal.
        terminal = str(
            json.loads(
                commands.run(
                    [
                        "hc",
                        "run",
                        "--json",
                        "--bg",
                        "--no-parent",
                        "--cwd",
                        str(worktree),
                        "--",
                        *argv,
                    ]
                )
            )["address"]
        )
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
            update_spaces(commands, lambda spaces: [*spaces, space])
        except HandoffError as error:
            raise HandoffError(f"{error}; kept Herdr terminal {terminal}") from error
        return cls(commands=commands, placement=HerdrPlacement(terminal=terminal, space_id=space_id))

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
        result = self.commands.capture(["hc", "get", self.placement.terminal, "--json"])
        if result.returncode != 0:
            if hc_not_found(result.stderr):
                return ExitedPane(evidence={"missing": self.placement.terminal})
            raise HandoffError(f"hc get {self.placement.terminal}: {result.stderr.strip() or result.stdout.strip()}")
        data = json.loads(result.stdout)
        return LivePane(evidence=data) if data["state"] == "live" else ExitedPane(evidence=data)

    def diagnostic_fields(self) -> dict[str, Any]:
        return {"terminal_live": isinstance(self.process_state(), LivePane)}

    def other_panes(self) -> list[str]:
        reply = hc_rpc(self.commands, "doc.get", {"name": "herdr-app"})
        if "error" in reply:
            raise HandoffError(f"doc.get herdr-app: {reply['error']}")
        value = reply["result"]["value"]
        spaces = value.get("spaces") if isinstance(value, dict) else None
        if not isinstance(spaces, list):
            raise HandoffError(f"the herdr-app document has a shape this CLI does not know: {value!r}")
        shown = [
            terminal
            for space in spaces
            if isinstance(space, dict) and space.get("id") == self.placement.space_id
            for terminal in space_terminals(space)
        ]
        return [terminal for terminal in shown if terminal != self.placement.terminal]

    def close(self) -> None:
        update_spaces(self.commands, lambda spaces: [s for s in spaces if s["id"] != self.placement.space_id])
        for command in ("kill", "rm"):
            result = self.commands.capture(["hc", command, self.placement.terminal])
            if result.returncode != 0 and not hc_not_found(result.stderr):
                raise HandoffError(f"hc {command} {self.placement.terminal}: {result.stderr.strip()}")


class RexRuntime(FrozenModel):
    commands: Commands
    placement: RexPlacement

    @classmethod
    def open_pane(
        cls, commands: Commands, worktree: Path, title: str, argv: list[str], coordinator_block: str | None
    ) -> RexRuntime:
        if coordinator_block is None:
            raise HandoffError("REX_BLOCK is not set: this is not a Rex block")
        executable = commands.executable(argv[0])
        session = json.loads(commands.run(["rex", "block", "inspect", coordinator_block, "--json"]))["session_id"]
        window = json.loads(
            commands.run(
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
        return cls(
            commands=commands,
            placement=RexPlacement(window_id=window["window_id"], block_id=window["block_ids"][0]),
        )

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
        result = self.commands.capture(["rex", "block", "call", "-b", self.placement.block_id, "process"])
        if result.returncode != 0:
            if "not_found" in result.stderr or "not found" in result.stderr.lower():
                return ExitedPane(evidence={"missing": self.placement.block_id})
            raise HandoffError(f"rex process {self.placement.block_id}: {result.stderr.strip()}")
        data = json.loads(result.stdout)
        return LivePane(evidence=data) if data["last_exit"] is None else ExitedPane(evidence=data)

    def diagnostic_fields(self) -> dict[str, Any]:
        # Either OpenCode TUI can exit while its service session keeps running.
        return {}

    def other_panes(self) -> list[str]:
        window = json.loads(self.commands.run(["rex", "window", "inspect", self.placement.window_id, "--json"]))
        blocks = [block["block_id"] for layer in window["layers"] for block in layer["blocks"]]
        return [block for block in blocks if block != self.placement.block_id]

    def close(self) -> None:
        self.commands.run(["rex", "window", "close", self.placement.window_id])


def open_pane(
    commands: Commands, env: Environment, backend: Backend, worktree: Path, title: str, argv: list[str]
) -> AppRuntime:
    match backend:
        case "herdr":
            return HerdrRuntime.open_pane(commands, worktree, title, argv)
        case "rex":
            return RexRuntime.open_pane(commands, worktree, title, argv, env.rex_block)


def for_placement(commands: Commands, placement: Placement) -> AppRuntime:
    match placement:
        case HerdrPlacement():
            return HerdrRuntime(commands=commands, placement=placement)
        case RexPlacement():
            return RexRuntime(commands=commands, placement=placement)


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
        if node.get("type") == "block" and isinstance(content, dict) and isinstance(content.get("terminal"), str):
            return [content["terminal"]]
    raise HandoffError(f"a herdr-app layout node has a shape this CLI does not know: {node!r}")


def hc_not_found(stderr: str) -> bool:
    try:
        return bool(json.loads(stderr)["error"]["kind"] == "not_found")
    except ValueError, KeyError, TypeError:
        return False


def update_spaces(commands: Commands, change: Callable[[list[dict[str, Any]]], list[dict[str, Any]]]) -> None:
    """Versioned document write; retry the app's concurrent updates up to five attempts."""
    error = None
    for _ in range(5):
        reply = hc_rpc(commands, "doc.get", {"name": "herdr-app"})
        if "error" in reply:
            raise HandoffError(f"doc.get herdr-app: {reply['error']}")
        value, version = reply["result"]["value"], reply["result"]["version"]
        if value is None:
            value = {"spaces": []}
        if not isinstance(value, dict) or not isinstance(value.get("spaces"), list):
            raise HandoffError(f"the herdr-app document has a shape this CLI does not know: {value!r}")
        value["spaces"] = change(value["spaces"])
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
