"""Herdr and Rex: worker panes, their splits, input, state and teardown."""

import json
import secrets
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Any, Protocol

from models import FrozenModel, HandoffError, HerdrPlacement, Placement, RexPlacement
from services import Commands


class HerdrSplit(FrozenModel):
    pane_id: str
    terminal: str


class RexSplit(FrozenModel):
    block_id: str


@dataclass(frozen=True)
class PaneState:
    live: bool
    evidence: dict[str, Any]


class Pane(Protocol):
    @property
    def placement(self) -> Placement:
        """Identity required to find this pane again."""
        ...

    def send_line(self, text: str) -> None:
        """Submit input to the running worker."""
        ...

    def interrupt_pane(self) -> None:
        """Request interruption through the terminal."""
        ...

    def capture(self) -> str:
        """Read screen text independently of process or session state."""
        ...

    def process_state(self) -> PaneState:
        """Observe process existence and exit evidence."""
        ...

    def diagnostic_fields(self) -> dict[str, Any]:
        """Supply any backend-specific public fields."""
        ...

    def close(self) -> None:
        """Close the worker's containing space or tab."""
        ...


class ReviewPane[S: FrozenModel](Pane, Protocol):
    def require_live_anchor(self) -> None:
        """Refuse if the worker is no longer live in its saved space or tab."""
        ...

    def split_pane(self, worktree: Path, argv: list[str], *, replacing: S | None = None) -> S:
        """Start a command to the worker's right without changing focus.

        Keep the previous split if the worker or executable is unavailable.
        """
        ...

    def split_is_live(self, split: S) -> bool:
        """Whether both the worker and its split are live in the worker's space or tab."""
        ...

    def close_split(self, split: S) -> None:
        """Close only this split in the worker's space or tab; an absent split is already closed."""
        ...


@dataclass(frozen=True)
class HerdrApp:
    commands: Commands

    def open_pane(self, worktree: Path, title: str, argv: list[str]) -> HerdrPane:
        """Open a background terminal and give it a Herdr space."""
        # --no-parent lets the worker outlive the coordinator's terminal.
        terminal = _start_terminal(self.commands, worktree, argv)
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
            _update_spaces(self.commands, lambda spaces: ([*spaces, space], ()))
        except HandoffError as error:
            raise HandoffError(f"{error}; kept Herdr terminal {terminal}") from error
        return HerdrPane(self.commands, HerdrPlacement(terminal=terminal, space_id=space_id))


@dataclass(frozen=True)
class HerdrPane:
    commands: Commands
    placement: HerdrPlacement

    def _terminal_state(self, terminal: str) -> PaneState:
        result = self.commands.capture(["hc", "get", terminal, "--json"])
        if result.returncode != 0:
            if _hc_not_found(result.stderr):
                return PaneState(False, {"missing": terminal})
            raise HandoffError(f"hc get {terminal}: {result.stderr.strip() or result.stdout.strip()}")
        data = json.loads(result.stdout)
        return PaneState(data["state"] == "live", data)

    def _contains(self, spaces: list[dict[str, Any]], terminal: str) -> bool:
        return any(terminal in _space_terminals(space) for space in spaces if space["id"] == self.placement.space_id)

    def _require_anchor(self, spaces: list[dict[str, Any]]) -> None:
        if not self._contains(spaces, self.placement.terminal) or not self.process_state().live:
            raise HandoffError(
                f"worker pane {self.placement.terminal} is not live in Herdr space {self.placement.space_id}"
            )

    def _beside_worker(self, block: dict[str, Any], row_id: str, spaces: list[dict[str, Any]]) -> SpaceEdit:
        self._require_anchor(spaces)
        updated = _edit_space(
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
        return updated, ()

    def _without_split(self, split: HerdrSplit, spaces: list[dict[str, Any]]) -> SpaceEdit:
        updated = _edit_space(
            spaces,
            self.placement.space_id,
            lambda node: node.get("id") == split.pane_id and node["content"].get("terminal") == split.terminal,
            lambda _: None,
        )
        if updated is not spaces and all(split.terminal not in _space_terminals(space) for space in updated):
            return updated, (split.terminal,)
        return updated, ()

    def _without_space(self, spaces: list[dict[str, Any]]) -> SpaceEdit:
        owned = [
            terminal
            for space in spaces
            if space["id"] == self.placement.space_id
            for terminal in _space_terminals(space)
        ]
        kept = [space for space in spaces if space["id"] != self.placement.space_id]
        return (
            kept if owned or len(kept) != len(spaces) else spaces,
            tuple(dict.fromkeys([*owned, self.placement.terminal])),
        )

    def send_line(self, text: str) -> None:
        """Submit a line to the worker terminal."""
        self.commands.run(["hc", "send", self.placement.terminal, text])

    def interrupt_pane(self) -> None:
        """Send Ctrl-C to the worker terminal."""
        self.commands.run(["hc", "keys", self.placement.terminal, "ctrl+c"])

    def capture(self) -> str:
        """Read the screen; a missing terminal has no screen."""
        result = self.commands.capture(["hc", "read", self.placement.terminal, "--lines", "0"])
        if result.returncode != 0 and not _hc_not_found(result.stderr):
            raise HandoffError(f"hc read {self.placement.terminal}: {result.stderr.strip() or result.stdout.strip()}")
        return result.stdout if result.returncode == 0 else ""

    def process_state(self) -> PaneState:
        """Check the terminal independently of its layout."""
        return self._terminal_state(self.placement.terminal)

    def diagnostic_fields(self) -> dict[str, Any]:
        """Expose Herdr terminal liveness separately from the session state."""
        return {"terminal_live": self.process_state().live}

    def require_live_anchor(self) -> None:
        """Refuse if the worker is no longer live in its saved space."""
        document, _ = _read_document(self.commands)
        self._require_anchor(document["spaces"])

    def split_pane(self, worktree: Path, argv: list[str], *, replacing: HerdrSplit | None = None) -> HerdrSplit:
        """Start a terminal beside the worker, preserving the old split on preflight failure."""
        self.require_live_anchor()
        executable = self.commands.executable(argv[0])
        if replacing is not None:
            self.close_split(replacing)
        terminal = _start_terminal(self.commands, worktree, [executable, *argv[1:]])
        split = HerdrSplit(pane_id="p" + secrets.token_hex(16), terminal=terminal)
        block = {
            "id": split.pane_id,
            "type": "block",
            "content": {"terminal": terminal},
            "size": {"weight": 1.0},
        }
        row_id = "s" + secrets.token_hex(16)

        try:
            _update_spaces(self.commands, partial(self._beside_worker, block, row_id))
        except (HandoffError, OSError) as error:
            try:
                _reap_terminal(self.commands, terminal)
            except HandoffError as cleanup:
                raise HandoffError(f"{error}; could not reap Herdr terminal {terminal}: {cleanup}") from error
            raise
        return split

    def split_is_live(self, split: HerdrSplit) -> bool:
        """Check both live terminals still belong to this space."""
        document, _ = _read_document(self.commands)
        spaces = document["spaces"]
        return (
            self._contains(spaces, self.placement.terminal)
            and self._contains(spaces, split.terminal)
            and self.process_state().live
            and self._terminal_state(split.terminal).live
        )

    def close_split(self, split: HerdrSplit) -> None:
        """Close only the recorded split, leaving other spaces alone."""
        for terminal in _update_spaces(self.commands, partial(self._without_split, split)):
            _reap_terminal(self.commands, terminal)

    def close(self) -> None:
        """Close the entire worker space, including its other terminals."""
        for terminal in _update_spaces(self.commands, self._without_space):
            _reap_terminal(self.commands, terminal)


@dataclass(frozen=True)
class RexApp:
    commands: Commands
    coordinator_block: str | None

    def open_pane(self, worktree: Path, title: str, argv: list[str]) -> RexPane:
        """Open an unfocused tab in the coordinator block's session."""
        if self.coordinator_block is None:
            raise HandoffError("REX_BLOCK is not set: this is not a Rex block")
        # Rex starts the program without a shell, so it needs the program's path.
        executable = self.commands.executable(argv[0])
        session = json.loads(self.commands.run(["rex", "block", "inspect", self.coordinator_block, "--json"]))[
            "session_id"
        ]
        window = _rex_spawn(self.commands, ["window", "new", "-s", session, title], worktree, [executable, *argv[1:]])
        return RexPane(self.commands, RexPlacement(window_id=window["window_id"], block_id=window["block_ids"][0]))


@dataclass(frozen=True)
class RexPane:
    commands: Commands
    placement: RexPlacement

    def _block_state(self, block: str) -> PaneState:
        result = self.commands.capture(["rex", "block", "call", "-b", block, "process"])
        if result.returncode and _rex_not_found(result.stderr):
            return PaneState(False, {"missing": block})
        if result.returncode:
            raise HandoffError(f"rex process {block}: {result.stderr.strip()}")
        data = json.loads(result.stdout)
        return PaneState(data["last_exit"] is None, data)

    def _placed_session(self, block: str) -> str | None:
        result = self.commands.capture(["rex", "block", "inspect", block, "--json"])
        if result.returncode and _rex_not_found(result.stderr):
            return None
        if result.returncode:
            raise HandoffError(f"rex inspect {block}: {result.stderr.strip()}")
        data = json.loads(result.stdout)
        return str(data["session_id"]) if data["block"]["window_id"] == self.placement.window_id else None

    def _require_anchor_session(self) -> str:
        worker = self.placement.block_id
        session = self._placed_session(worker)
        if session is None or not self.process_state().live:
            raise HandoffError(f"worker block {worker} is not live in Rex window {self.placement.window_id}")
        return session

    def send_line(self, text: str) -> None:
        """Type and submit input, reporting a partial send if Enter fails."""
        self.commands.run(["rex", "send", "-b", self.placement.block_id, text])
        try:
            self.commands.run(["rex", "send-key", "-b", self.placement.block_id, "enter"])
        except HandoffError as error:
            raise HandoffError(f"{error}; text was typed but Enter was not confirmed; do not retry blindly") from error

    def interrupt_pane(self) -> None:
        """Send Ctrl-C to the saved worker block."""
        self.commands.run(["rex", "send-key", "-b", self.placement.block_id, "ctrl+c"])

    def capture(self) -> str:
        """Read the worker's screen; a missing block has no screen."""
        block = self.placement.block_id
        result = self.commands.capture(["rex", "capture", "-b", block, "--trim"])
        if result.returncode and not _rex_not_found(result.stderr):
            raise HandoffError(f"rex capture {block}: {result.stderr.strip()}")
        return result.stdout if result.returncode == 0 else ""

    def process_state(self) -> PaneState:
        """Read the Rex process exit evidence."""
        return self._block_state(self.placement.block_id)

    def diagnostic_fields(self) -> dict[str, Any]:
        """Rex diagnostics add no terminal status field."""
        return {}

    def require_live_anchor(self) -> None:
        """Refuse if the worker is no longer live in its saved window."""
        self._require_anchor_session()

    def split_pane(self, worktree: Path, argv: list[str], *, replacing: RexSplit | None = None) -> RexSplit:
        """Open an unfocused split on the right after preflight."""
        session = self._require_anchor_session()
        executable = self.commands.executable(argv[0])
        if replacing is not None:
            self.close_split(replacing)
        split = ["split", "-s", session, "-b", self.placement.block_id, "--split=right"]
        result = _rex_spawn(self.commands, split, worktree, [executable, *argv[1:]])
        return RexSplit(block_id=result["block_ids"][0])

    def split_is_live(self, split: RexSplit) -> bool:
        """Check both blocks are alive in the original window."""
        return (
            self._placed_session(self.placement.block_id) is not None
            and self._placed_session(split.block_id) is not None
            and self.process_state().live
            and self._block_state(split.block_id).live
        )

    def close_split(self, split: RexSplit) -> None:
        """Close a saved split only if still in this window."""
        session = self._placed_session(split.block_id)
        if session is None:
            return
        result = self.commands.capture(
            ["rex", "block", "close", "-s", session, "-w", self.placement.window_id, split.block_id]
        )
        if result.returncode != 0 and not _rex_not_found(result.stderr):
            raise HandoffError(f"rex close {split.block_id}: {result.stderr.strip()}")

    def close(self) -> None:
        """Close the entire worker tab."""
        self.commands.run(["rex", "window", "close", self.placement.window_id])


def _start_terminal(commands: Commands, worktree: Path, argv: list[str]) -> str:
    reply = commands.run(["hc", "run", "--json", "--bg", "--no-parent", "--cwd", str(worktree), "--", *argv])
    return str(json.loads(reply)["address"])


def _rex_spawn(commands: Commands, action: list[str], tree: Path, argv: list[str]) -> dict[str, Any]:
    options = ["--focus=false", "--keep-open", "--cwd", str(tree), "--shell", "none", "--json"]
    return json.loads(commands.run(["rex", *action, *options, "--", *argv]))


def _reap_terminal(commands: Commands, terminal: str) -> None:
    for command in ("kill", "rm"):
        result = commands.capture(["hc", command, terminal])
        if result.returncode != 0 and not _hc_not_found(result.stderr):
            raise HandoffError(f"hc {command} {terminal}: {result.stderr.strip()}")


def _edit_node(
    node: dict[str, Any],
    matches: Callable[[dict[str, Any]], bool],
    replacement: Callable[[dict[str, Any]], dict[str, Any] | None],
    *,
    root: bool = False,
) -> dict[str, Any] | None:
    if node["type"] == "block":
        return replacement(node) if matches(node) else node
    children = node["children"]
    updated = [_edit_node(child, matches, replacement) for child in children]
    if all(old is new for old, new in zip(children, updated, strict=True)):
        return node
    kept = [child for child in updated if child is not None]
    if not kept:
        return None
    if not root and len(kept) == 1 and len(kept) < len(children):
        child = {key: value for key, value in kept[0].items() if key != "size"}
        return {**child, **({"size": node["size"]} if "size" in node else {})}
    return {**node, "children": kept}


def _edit_space(
    spaces: list[dict[str, Any]],
    space_id: str,
    matches: Callable[[dict[str, Any]], bool],
    replacement: Callable[[dict[str, Any]], dict[str, Any] | None],
) -> list[dict[str, Any]]:
    for index, space in enumerate(spaces):
        if space["id"] != space_id:
            continue
        _space_terminals(space)
        for tab_index, tab in enumerate(space["tabs"]):
            old_root = tab["root"]
            root = _edit_node(old_root, matches, replacement, root=True)
            if root is old_root:
                continue
            tabs = [*space["tabs"]]
            if root is None:
                del tabs[tab_index]
            else:
                tabs[tab_index] = {**tab, "root": root}
            return [*spaces[:index], {**space, "tabs": tabs}, *spaces[index + 1 :]]
    return spaces


def _space_terminals(space: object) -> list[str]:
    tabs = space.get("tabs") if isinstance(space, dict) else None
    if not isinstance(tabs, list) or not all(isinstance(tab, dict) for tab in tabs):
        raise HandoffError(f"a herdr-app space has a shape this CLI does not know: {space!r}")
    return [terminal for tab in tabs for terminal in _terminals(tab.get("root"))]


def _terminals(node: object) -> list[str]:
    if isinstance(node, dict):
        children = node.get("children")
        if node.get("type") in ("row", "column") and isinstance(children, list):
            return [terminal for child in children for terminal in _terminals(child)]
        content = node.get("content")
        if node.get("type") == "block" and isinstance(content, dict):
            if isinstance(content.get("terminal"), str):
                return [content["terminal"]]
            # A mod block draws the mod's own view and holds no terminal of the space.
            if "terminal" not in content and isinstance(content.get("mod"), str):
                return []
    raise HandoffError(f"a herdr-app layout node has a shape this CLI does not know: {node!r}")


def _hc_not_found(stderr: str) -> bool:
    try:
        return bool(json.loads(stderr)["error"]["kind"] == "not_found")
    except ValueError, KeyError, TypeError:
        return False


def _rex_not_found(stderr: str) -> bool:
    return "not_found" in stderr or "not found" in stderr.lower()


def _read_document(commands: Commands) -> tuple[dict[str, Any], int]:
    reply = _hc_rpc(commands, "doc.get", {"name": "herdr-app"})
    if "error" in reply:
        raise HandoffError(f"doc.get herdr-app: {reply['error']}")
    value, version = reply["result"]["value"], reply["result"]["version"]
    if value is None:
        value = {"spaces": []}
    if not isinstance(value, dict) or not isinstance(value.get("spaces"), list):
        raise HandoffError(f"the herdr-app document has a shape this CLI does not know: {value!r}")
    return value, version


type SpaceEdit = tuple[list[dict[str, Any]], tuple[str, ...]]


def _update_spaces(commands: Commands, change: Callable[[list[dict[str, Any]]], SpaceEdit]) -> tuple[str, ...]:
    """Versioned document write; retry the app's concurrent updates up to five attempts."""
    error = None
    for _ in range(5):
        value, version = _read_document(commands)
        spaces, closing = change(value["spaces"])
        if spaces is value["spaces"]:
            return closing
        value["spaces"] = spaces
        reply = _hc_rpc(commands, "doc.set", {"name": "herdr-app", "value": value, "version": version})
        if "error" not in reply:
            return closing
        error = reply["error"]
    raise HandoffError(f"doc.set herdr-app kept losing to other writes: {error}")


def _hc_rpc(commands: Commands, method: str, params: dict[str, Any]) -> dict[str, Any]:
    calls = [
        {"jsonrpc": "2.0", "id": 0, "method": "hello", "params": {}},
        {"jsonrpc": "2.0", "id": 1, "method": method, "params": params},
    ]
    result = commands.capture(["hc", "connect"], stdin="".join(json.dumps(call) + "\n" for call in calls))
    replies = {reply.get("id"): reply for reply in map(json.loads, filter(str.strip, result.stdout.splitlines()))}
    if 1 not in replies:
        raise HandoffError(f"hc connect gave no reply to {method}: {result.stderr.strip()}")
    return replies[1]
