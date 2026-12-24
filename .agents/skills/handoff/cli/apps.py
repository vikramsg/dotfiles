"""Herdr and Rex: worker panes, splits, input, state and teardown."""

import json
import secrets
from collections.abc import Callable
from itertools import pairwise
from pathlib import Path
from typing import Any, Literal, Protocol, runtime_checkable

from models import (
    ExitedPane,
    FrozenModel,
    HandoffError,
    HerdrPlacement,
    LivePane,
    PaneState,
    Placement,
    RexPlacement,
    SplitDirection,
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
    def split_pane(self, worktree: Path, argv: list[str], *, direction: SplitDirection = "right") -> str:
        """Run argv beside the worker without moving focus; return the ID for close_split."""
        ...

    def close_split(self, split_id: str) -> None:
        """Close a split created by this runtime. An already-closed split is success."""
        ...

    def close(self) -> None: ...


class App[P: Placement](Protocol):
    """A terminal app that opens worker panes and finds them again by placement."""

    def open_pane(self, worktree: Path, title: str, argv: list[str]) -> AppRuntime: ...
    def pane(self, placement: P) -> AppRuntime: ...


class HerdrApp(FrozenModel):
    commands: Commands

    def open_pane(self, worktree: Path, title: str, argv: list[str]) -> HerdrPane:
        terminal = start_herdr_terminal(self.commands, worktree, argv)
        try:
            tab_id = "tb" + secrets.token_hex(16)
            space_id = "sp" + secrets.token_hex(16)
            column = herdr_container("column", [herdr_block(terminal)])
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
        result = self.commands.capture(["hc", "get", self.placement.terminal, "--json"])
        if result.returncode != 0:
            if hc_not_found(result.stderr):
                return ExitedPane(evidence={"missing": self.placement.terminal})
            raise HandoffError(f"hc get {self.placement.terminal}: {result.stderr.strip() or result.stdout.strip()}")
        data = json.loads(result.stdout)
        return LivePane(evidence=data) if data["state"] == "live" else ExitedPane(evidence=data)

    def diagnostic_fields(self) -> dict[str, Any]:
        return {"terminal_live": isinstance(self.process_state(), LivePane)}

    def split_pane(self, worktree: Path, argv: list[str], *, direction: SplitDirection = "right") -> str:
        terminal = start_herdr_terminal(self.commands, worktree, argv)
        block = herdr_block(terminal)

        def insert_split(spaces: list[dict[str, Any]]) -> list[dict[str, Any]]:
            for space in spaces:
                if space["id"] != self.placement.space_id:
                    continue
                for tab in space["tabs"]:
                    path = terminal_path(tab["root"], self.placement.terminal)
                    if path:
                        insert_herdr_split(tab, path, block, direction)
                        return spaces
            raise HandoffError(f"Herdr worker terminal {self.placement.terminal} is not in {self.placement.space_id}")

        try:
            update_spaces(self.commands, insert_split)
        except (HandoffError, OSError) as error:
            try:
                close_herdr_terminal(self.commands, terminal)
            except (HandoffError, OSError) as cleanup:
                raise HandoffError(f"{error}; failed to clean up Herdr terminal {terminal}: {cleanup}") from cleanup
            raise
        return terminal

    def close_split(self, split_id: str) -> None:
        def remove_split(spaces: list[dict[str, Any]]) -> list[dict[str, Any]]:
            for space in spaces:
                if space["id"] != self.placement.space_id:
                    continue
                for tab in space["tabs"]:
                    path = terminal_path(tab["root"], split_id)
                    if path:
                        for child, parent in pairwise(reversed(path)):
                            parent["children"].remove(child)
                            if parent["children"]:
                                return spaces
                        space["tabs"].remove(tab)
                        return spaces if space["tabs"] else [other for other in spaces if other is not space]
            return spaces

        update_spaces(self.commands, remove_split)
        close_herdr_terminal(self.commands, split_id)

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
            close_herdr_terminal(self.commands, terminal)


class RexApp(FrozenModel):
    commands: Commands
    coordinator_block: str | None

    def open_pane(self, worktree: Path, title: str, argv: list[str]) -> RexPane:
        if self.coordinator_block is None:
            raise HandoffError("REX_BLOCK is not set: this is not a Rex block")
        # Rex starts the program without a shell, so it needs the program's path.
        executable = self.commands.executable(argv[0])
        session = rex_session(self.commands, self.coordinator_block)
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
        result = self.commands.capture(["rex", "block", "call", "-b", self.placement.block_id, "process"])
        if result.returncode != 0:
            if rex_not_found(result.stderr):
                return ExitedPane(evidence={"missing": self.placement.block_id})
            raise HandoffError(f"rex process {self.placement.block_id}: {result.stderr.strip()}")
        data = json.loads(result.stdout)
        return LivePane(evidence=data) if data["last_exit"] is None else ExitedPane(evidence=data)

    def diagnostic_fields(self) -> dict[str, Any]:
        # Either OpenCode TUI can exit while its service session keeps running.
        return {}

    def split_pane(self, worktree: Path, argv: list[str], *, direction: SplitDirection = "right") -> str:
        program = argv[0]
        executable = str(worktree / program) if "/" in program else self.commands.executable(program)
        session = rex_session(self.commands, self.placement.block_id)
        where = "right" if direction == "right" else "below"
        result = self.commands.run(
            [
                "rex",
                "split",
                "-s",
                session,
                "-b",
                self.placement.block_id,
                f"--split={where}",
                "--cwd",
                str(worktree),
                "--focus=false",
                "--shell=none",
                "--json",
                "--",
                executable,
                *argv[1:],
            ]
        )
        return str(json.loads(result)["block_ids"][0])

    def close_split(self, split_id: str) -> None:
        session = rex_session(self.commands, self.placement.block_id)
        result = self.commands.capture(["rex", "block", "close", "-s", session, split_id])
        if result.returncode != 0 and not rex_not_found(result.stderr):
            raise HandoffError(f"rex block close {split_id}: {result.stderr.strip() or result.stdout.strip()}")

    def close(self) -> None:
        self.commands.run(["rex", "window", "close", self.placement.window_id])


def rex_session(commands: Commands, block_id: str) -> str:
    return str(json.loads(commands.run(["rex", "block", "inspect", block_id, "--json"]))["session_id"])


def rex_not_found(stderr: str) -> bool:
    return "not_found" in stderr or "not found" in stderr.lower()


def start_herdr_terminal(commands: Commands, worktree: Path, argv: list[str]) -> str:
    # --no-parent lets the terminal outlive the coordinator's terminal.
    return str(
        json.loads(commands.run(["hc", "run", "--json", "--bg", "--no-parent", "--cwd", str(worktree), "--", *argv]))[
            "address"
        ]
    )


def close_herdr_terminal(commands: Commands, terminal: str) -> None:
    for command in ("kill", "rm"):
        result = commands.capture(["hc", command, terminal])
        if result.returncode != 0 and not hc_not_found(result.stderr):
            raise HandoffError(f"hc {command} {terminal}: {result.stderr.strip()}")


def herdr_block(terminal: str) -> dict[str, Any]:
    return {
        "id": "p" + secrets.token_hex(16),
        "type": "block",
        "content": {"terminal": terminal},
        "size": {"weight": 1.0},
    }


def herdr_container(kind: Literal["row", "column"], children: list[dict[str, Any]]) -> dict[str, Any]:
    return {"id": "s" + secrets.token_hex(16), "type": kind, "size": {"weight": 1.0}, "children": children}


def terminal_path(node: dict[str, Any], terminal: str) -> list[dict[str, Any]]:
    if node["type"] == "block" and node["content"].get("terminal") == terminal:
        return [node]
    for child in node.get("children", []):
        path = terminal_path(child, terminal)
        if path:
            return [node, *path]
    return []


def insert_herdr_split(
    tab: dict[str, Any], path: list[dict[str, Any]], block: dict[str, Any], direction: SplitDirection
) -> None:
    if direction == "right":
        column = herdr_container("column", [block])
        for child, parent in pairwise(reversed(path)):
            if parent["type"] == "row":
                siblings = parent["children"]
                siblings.insert(siblings.index(child) + 1, column)
                return
        tab["root"] = herdr_container("row", [tab["root"], column])
    elif len(path) == 1:
        tab["root"] = herdr_container("column", [path[-1], block])
    else:
        parent, worker = path[-2:]
        siblings = parent["children"]
        index = siblings.index(worker)
        if parent["type"] == "column":
            siblings.insert(index + 1, block)
        else:
            column = herdr_container("column", [worker, block])
            column["size"] = worker.pop("size", {"weight": 1.0})
            siblings[index] = column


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
