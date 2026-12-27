"""Herdr and Rex: worker panes, their splits, input, state and teardown."""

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
    HerdrSplit,
    LivePane,
    PaneState,
    Placement,
    RexPlacement,
    RexSplit,
    SplitPane,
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
    def require_live_anchor(self) -> None:
        """Refuse if the worker is no longer live in its saved space or tab."""
        ...

    def split_pane(self, worktree: Path, argv: list[str], *, replacing: SplitPane | None = None) -> SplitPane:
        """Start a command to the worker's right without changing focus.

        Keep the previous split if the worker or executable is unavailable.
        """
        ...

    def split_is_live(self, split: SplitPane) -> bool:
        """Whether both the worker and its split are live in the worker's space or tab."""
        ...

    def close_split(self, split: SplitPane) -> None:
        """Close only this split in the worker's space or tab; an absent split is already closed."""
        ...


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
        return self._terminal_state(self.placement.terminal)

    def _terminal_state(self, terminal: str) -> PaneState:
        result = self.commands.capture(["hc", "get", terminal, "--json"])
        if result.returncode != 0:
            if hc_not_found(result.stderr):
                return ExitedPane(evidence={"missing": terminal})
            raise HandoffError(f"hc get {terminal}: {result.stderr.strip() or result.stdout.strip()}")
        data = json.loads(result.stdout)
        return LivePane(evidence=data) if data["state"] == "live" else ExitedPane(evidence=data)

    def diagnostic_fields(self) -> dict[str, Any]:
        return {"terminal_live": isinstance(self.process_state(), LivePane)}

    def require_live_anchor(self) -> None:
        document, _ = read_herdr_document(self.commands)
        self._require_anchor(document["spaces"])

    def split_pane(self, worktree: Path, argv: list[str], *, replacing: SplitPane | None = None) -> HerdrSplit:
        self.require_live_anchor()
        executable = self.commands.executable(argv[0])
        if replacing is not None:
            self.close_split(replacing)
        terminal = start_herdr_terminal(self.commands, worktree, [executable, *argv[1:]])
        split = HerdrSplit(pane_id="p" + secrets.token_hex(16), terminal=terminal)
        block = {
            "id": split.pane_id,
            "type": "block",
            "content": {"terminal": terminal},
            "size": {"weight": 1.0},
        }
        row_id = "s" + secrets.token_hex(16)

        def beside_worker(spaces: list[dict[str, Any]]) -> list[dict[str, Any]]:
            self._require_anchor(spaces)
            return edit_herdr_space(
                spaces,
                self.placement.space_id,
                lambda node: node["content"].get("terminal") == self.placement.terminal,
                lambda worker: {
                    **({"size": worker["size"]} if "size" in worker else {}),
                    "id": row_id,
                    "type": "row",
                    "children": [{**worker, "size": {"weight": 1.0}}, block],
                },
            )

        try:
            update_spaces(self.commands, beside_worker)
        except (HandoffError, OSError) as error:
            try:
                reap_herdr_terminal(self.commands, terminal)
            except HandoffError as cleanup:
                raise HandoffError(f"{error}; could not reap Herdr terminal {terminal}: {cleanup}") from error
            raise
        return split

    def _require_anchor(self, spaces: list[dict[str, Any]]) -> None:
        if not self._contains_terminal(spaces, self.placement.terminal) or not isinstance(
            self.process_state(), LivePane
        ):
            raise HandoffError(
                f"worker pane {self.placement.terminal} is not live in Herdr space {self.placement.space_id}"
            )

    def _contains_terminal(self, spaces: list[dict[str, Any]], terminal: str) -> bool:
        return any(terminal in space_terminals(space) for space in spaces if space["id"] == self.placement.space_id)

    def split_is_live(self, split: SplitPane) -> bool:
        if not isinstance(split, HerdrSplit):
            raise HandoffError("a Herdr split requires a Herdr reference")
        document, _ = read_herdr_document(self.commands)
        spaces = document["spaces"]
        return (
            self._contains_terminal(spaces, self.placement.terminal)
            and self._contains_terminal(spaces, split.terminal)
            and isinstance(self.process_state(), LivePane)
            and isinstance(self._terminal_state(split.terminal), LivePane)
        )

    def close_split(self, split: SplitPane) -> None:
        if not isinstance(split, HerdrSplit):
            raise HandoffError("a Herdr split requires a Herdr reference")
        pane_id, terminal = split.pane_id, split.terminal
        closing = False

        def without_split(spaces: list[dict[str, Any]]) -> list[dict[str, Any]]:
            nonlocal closing
            updated = edit_herdr_space(
                spaces,
                self.placement.space_id,
                lambda node: node.get("id") == pane_id and node["content"].get("terminal") == terminal,
                lambda _: None,
            )
            closing = updated is not spaces and not any(terminal in space_terminals(space) for space in updated)
            return updated

        update_spaces(self.commands, without_split)
        if closing:
            reap_herdr_terminal(self.commands, terminal)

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
        return self._block_state(self.placement.block_id)

    def _block_state(self, block_id: str) -> PaneState:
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

    def require_live_anchor(self) -> None:
        self._require_anchor_session()

    def _require_anchor_session(self) -> str:
        worker = self.placement.block_id
        session = self._placed_session(worker)
        if session is None or not isinstance(self.process_state(), LivePane):
            raise HandoffError(f"worker block {worker} is not live in Rex window {self.placement.window_id}")
        return session

    def split_pane(self, worktree: Path, argv: list[str], *, replacing: SplitPane | None = None) -> RexSplit:
        session = self._require_anchor_session()
        executable = self.commands.executable(argv[0])
        if replacing is not None:
            self.close_split(replacing)
        result = json.loads(
            self.commands.run(
                [
                    "rex",
                    "split",
                    "-s",
                    session,
                    "-b",
                    self.placement.block_id,
                    "--split=right",
                    "--focus=false",
                    "--keep-open",
                    "--cwd",
                    str(worktree),
                    "--shell",
                    "none",
                    "--json",
                    "--",
                    executable,
                    *argv[1:],
                ]
            )
        )
        return RexSplit(block_id=result["block_ids"][0])

    def split_is_live(self, split: SplitPane) -> bool:
        if not isinstance(split, RexSplit):
            raise HandoffError("a Rex split requires a Rex reference")
        return (
            self._placed_session(self.placement.block_id) is not None
            and self._placed_session(split.block_id) is not None
            and isinstance(self.process_state(), LivePane)
            and isinstance(self._block_state(split.block_id), LivePane)
        )

    def close_split(self, split: SplitPane) -> None:
        if not isinstance(split, RexSplit):
            raise HandoffError("a Rex split requires a Rex reference")
        session = self._placed_session(split.block_id)
        if session is None:
            return
        result = self.commands.capture(
            ["rex", "block", "close", "-s", session, "-w", self.placement.window_id, split.block_id]
        )
        if result.returncode != 0 and not rex_not_found(result.stderr):
            raise HandoffError(f"rex close {split.block_id}: {result.stderr.strip()}")

    def _placed_session(self, block_id: str) -> str | None:
        result = self.commands.capture(["rex", "block", "inspect", block_id, "--json"])
        if result.returncode != 0:
            if rex_not_found(result.stderr):
                return None
            raise HandoffError(f"rex inspect {block_id}: {result.stderr.strip()}")
        data = json.loads(result.stdout)
        return str(data["session_id"]) if data["block"]["window_id"] == self.placement.window_id else None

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


def edit_herdr_space(
    spaces: list[dict[str, Any]],
    space_id: str,
    matches: Callable[[dict[str, Any]], bool],
    replacement: Callable[[dict[str, Any]], dict[str, Any] | None],
) -> list[dict[str, Any]]:
    def edit(node: dict[str, Any], *, root: bool = False) -> dict[str, Any] | None:
        if node["type"] == "block":
            return replacement(node) if matches(node) else node
        children = node["children"]
        updated = [edit(child) for child in children]
        if all(old is new for old, new in zip(children, updated, strict=True)):
            return node
        kept = [child for child in updated if child is not None]
        if not kept:
            return None
        if not root and len(kept) == 1 and len(kept) < len(children):
            child = {key: value for key, value in kept[0].items() if key != "size"}
            return {**child, **({"size": node["size"]} if "size" in node else {})}
        return {**node, "children": kept}

    for index, space in enumerate(spaces):
        if space["id"] != space_id:
            continue
        space_terminals(space)
        for tab_index, tab in enumerate(space["tabs"]):
            old_root = tab["root"]
            root = edit(old_root, root=True)
            if root is old_root:
                continue
            tabs = [*space["tabs"]]
            if root is None:
                del tabs[tab_index]
            else:
                tabs[tab_index] = {**tab, "root": root}
            return [*spaces[:index], {**space, "tabs": tabs}, *spaces[index + 1 :]]
    return spaces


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
