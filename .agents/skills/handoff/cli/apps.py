"""Place OpenCode terminals in Herdr and Rex without taking focus."""

from __future__ import annotations

import json
from functools import partial
from secrets import token_hex
from shutil import which
from typing import TYPE_CHECKING, Any

from pydantic import AliasPath, BaseModel, Field, TypeAdapter

from models import Backend, HandoffError, HerdrPlacement, HerdrSplit, Placement, RexPlacement, RexSplit, Split
from runtime import Env, Runner, output

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

type Layout = dict[str, Any]  # Preserve app fields unrelated to the edit.


class HerdrDocument(BaseModel, frozen=True):
    """A versioned snapshot of the Herdr layout document."""

    version: int
    value: Layout | None


class RexBlock(BaseModel, frozen=True):
    """The Rex session and window containing an inspected block."""

    session_id: str
    window_id: str = Field(validation_alias=AliasPath("block", "window_id"))


class RexSpawn(BaseModel, frozen=True):
    """The block IDs returned by a Rex split."""

    block_ids: list[str]


class RexWindow(BaseModel, frozen=True):
    """The window and initial blocks returned by a Rex window launch."""

    window_id: str
    block_ids: list[str]


def _read(run: Runner, env: Env, *argv: str) -> str | None:
    result = run(list(argv), env, None, None)
    if result.returncode and ("not_found" in result.stderr or "not found" in result.stderr.lower()):
        return None
    return output(result)


def _rpc(run: Runner, env: Env, method: str, **params: object) -> Layout:
    calls = [
        {"jsonrpc": "2.0", "id": i, "method": name, "params": body}
        for i, name, body in ((0, "hello", {}), (1, method, params))
    ]
    text = output(run(["hc", "connect"], env, None, "".join(json.dumps(call) + "\n" for call in calls)))
    for line in filter(str.strip, text.splitlines()):
        reply = json.loads(line)
        if reply.get("id") == 1:
            return reply
    raise HandoffError(f"hc connect did not reply to {method}")


def _document(run: Runner, env: Env) -> HerdrDocument:
    reply = _rpc(run, env, "doc.get", name="herdr-app")
    if "error" in reply:
        raise HandoffError(f"doc.get herdr-app: {reply['error']}")
    return HerdrDocument.model_validate(reply["result"])


def _terminals(node: Layout) -> set[str]:
    if node["type"] == "block":
        return {terminal} if (terminal := node["content"].get("terminal")) is not None else set()
    return {terminal for child in node["children"] for terminal in _terminals(child)}


def _terminals_in(spaces: list[Layout]) -> set[str]:
    return {terminal for space in spaces for tab in space["tabs"] for terminal in _terminals(tab["root"])}


def _replace(node: Layout, terminal: str, block: Layout | None, *, root: bool = False) -> Layout | None:
    if node["type"] == "block":
        if node["content"].get("terminal") != terminal:
            return node
        if block is None:
            return None
        return {
            "type": "row",
            "id": "s" + token_hex(16),
            **({"size": node["size"]} if "size" in node else {}),
            "children": [{**node, "size": {"weight": 1}}, block],
        }
    original = node["children"]
    children = [child for old in original if (child := _replace(old, terminal, block)) is not None]
    if not children and original:
        return None
    if len(children) == 1 < len(original) and not root:
        return {**children[0], "size": node["size"]} if "size" in node else children[0]
    return {**node, "children": children}


def _edit(run: Runner, env: Env, change: Callable[[list[Layout]], set[str]]) -> None:
    for _ in range(5):
        document = _document(run, env)
        value = document.value if document.value is not None else {"spaces": []}
        spaces = value["spaces"]
        reaping = change(spaces)
        reply = _rpc(run, env, "doc.set", name="herdr-app", value=value, version=document.version)
        if "error" not in reply:
            if reaping:
                _reap(run, env, reaping - _terminals_in(spaces))
            return
        if reply["error"].get("data", {}).get("kind") != "conflict":
            raise HandoffError(f"doc.set herdr-app: {reply['error']}")
    raise HandoffError("doc.set herdr-app kept conflicting with other writes")


def _add(space: Layout, spaces: list[Layout]) -> set[str]:
    spaces.append(space)
    return set()


def _drop(placement: HerdrPlacement, spaces: list[Layout]) -> set[str]:
    owned = [space for space in spaces if space["id"] == placement.space_id]
    spaces[:] = [space for space in spaces if space["id"] != placement.space_id]
    return _terminals_in(owned) | {placement.terminal}


def _change_split(space_id: str, terminal: str, block: Layout | None, spaces: list[Layout]) -> set[str]:
    owned = [space for space in spaces if space["id"] == space_id]
    if block is not None and terminal not in _terminals_in(owned):
        raise HandoffError("worker left its Herdr space")
    for space in owned:
        space["tabs"] = [
            {**tab, "root": node}
            for tab in space["tabs"]
            if (node := _replace(tab["root"], terminal, block, root=True)) is not None
        ]
    return {terminal} if block is None else set()


def _reap(run: Runner, env: Env, terminals: set[str]) -> None:
    for terminal in sorted(terminals):
        _read(run, env, "hc", "kill", terminal)
        _read(run, env, "hc", "rm", terminal)


def _start(run: Runner, env: Env, tree: Path, argv: list[str]) -> str:
    cmd = ["hc", "run", "--json", "--bg", "--no-parent", "--cwd", str(tree), "--", *argv]
    return TypeAdapter(str).validate_python(json.loads(output(run(cmd, env, None, None)))["address"])


def _block(terminal: str) -> Layout:
    return {"id": "p" + token_hex(16), "type": "block", "content": {"terminal": terminal}, "size": {"weight": 1}}


def _rex_block(run: Runner, env: Env, block: str) -> RexBlock | None:
    text = _read(run, env, "rex", "block", "inspect", block, "--json")
    return RexBlock.model_validate_json(text) if text is not None else None


def _rex_spawn(run: Runner, env: Env, tree: Path, action: list[str], argv: list[str]) -> str:
    options = ["--focus=false", "--keep-open", "--cwd", str(tree), "--shell", "none", "--json"]
    return output(run(["rex", *action, *options, "--", *argv], env, None, None))


def _rex_live(run: Runner, env: Env, placement: RexPlacement, block: str) -> RexBlock | None:
    anchor = _rex_block(run, env, block)
    if anchor is not None and anchor.window_id == placement.window_id:
        text = _read(run, env, "rex", "block", "call", "-b", block, "process")
        if text is not None and json.loads(text)["last_exit"] is None:
            return anchor
    return None


def _in_herdr_space(run: Runner, env: Env, placement: HerdrPlacement, *terminals: str) -> bool:
    spaces = (_document(run, env).value or {"spaces": []})["spaces"]
    owned = [space for space in spaces if space["id"] == placement.space_id]
    return set(terminals) <= _terminals_in(owned) and all(terminal_live(run, env, terminal) for terminal in terminals)


def executable(env: Env) -> str:
    """Resolve the TUI executable before opening or replacing a pane."""
    if (path := which("opencode-native", path=env.get("PATH", ""))) is not None:
        return path
    raise HandoffError("opencode-native is not on PATH")


def open_pane(run: Runner, env: Env, backend: Backend, tree: Path, title: str, argv: list[str]) -> Placement:
    """Attach the worker in a new space or window."""
    if backend == "rex":
        anchor = _rex_block(run, env, env.get("REX_BLOCK", ""))
        if anchor is None:
            raise HandoffError("no Rex coordinator block")
        action = ["window", "new", "-s", anchor.session_id, title]
        window = RexWindow.model_validate_json(_rex_spawn(run, env, tree, action, argv))
        return RexPlacement(window_id=window.window_id, block_id=window.block_ids[0])
    terminal = _start(run, env, tree, argv)
    placement = HerdrPlacement(terminal=terminal, space_id="sp" + token_hex(16))
    tab_id = "tb" + token_hex(16)
    column = {"id": "s" + token_hex(16), "type": "column", "size": {"weight": 1}, "children": [_block(terminal)]}
    tab = {"id": tab_id, "name": "", "root": {"id": tab_id, "type": "row", "children": [column]}}
    space = {"folder": str(tree), "id": placement.space_id, "name": "", "tabs": [tab]}
    try:
        _edit(run, env, partial(_add, space))
    except HandoffError:
        _reap(run, env, {terminal})
        raise
    return placement


def terminal_live(run: Runner, env: Env, terminal: str) -> bool:
    """Read Herdr process liveness independently of the layout."""
    text = _read(run, env, "hc", "get", terminal, "--json")
    return text is not None and TypeAdapter(str).validate_python(json.loads(text)["state"]) == "live"


def capture_screen(run: Runner, env: Env, placement: Placement) -> list[str]:
    """Read up to 40 nonblank lines; a missing terminal has no screen."""
    if isinstance(placement, HerdrPlacement):
        text = _read(run, env, "hc", "read", placement.terminal, "--lines", "0")
    else:
        text = _read(run, env, "rex", "capture", "-b", placement.block_id, "--trim")
    return [line for line in (text or "").splitlines() if line.strip()][-40:]


def pane_live(run: Runner, env: Env, placement: Placement) -> bool:
    """Check that the worker is live in its saved space or window."""
    if isinstance(placement, HerdrPlacement):
        return _in_herdr_space(run, env, placement, placement.terminal)
    return _rex_live(run, env, placement, placement.block_id) is not None


def open_split(run: Runner, env: Env, tree: Path, placement: Placement, session: str, replacing: Split | None) -> Split:
    """Start a reviewer to the right of the worker in its saved layout."""
    argv = [executable(env), "--session", session]
    if isinstance(placement, RexPlacement):
        anchor = _rex_live(run, env, placement, placement.block_id)
        if anchor is None:
            raise HandoffError("worker is not live in its Rex window")
        if replacing:
            close_split(run, env, placement, replacing)
        action = ["split", "-s", anchor.session_id, "-b", placement.block_id, "--split=right"]
        return RexSplit(block_id=RexSpawn.model_validate_json(_rex_spawn(run, env, tree, action, argv)).block_ids[0])
    if not _in_herdr_space(run, env, placement, placement.terminal):
        raise HandoffError("worker is not live in its Herdr space")
    if replacing:
        close_split(run, env, placement, replacing)
    split = HerdrSplit(terminal=_start(run, env, tree, argv))
    try:
        _edit(run, env, partial(_change_split, placement.space_id, placement.terminal, _block(split.terminal)))
    except HandoffError:
        _reap(run, env, {split.terminal})
        raise
    return split


def split_live(run: Runner, env: Env, placement: Placement, split: Split) -> bool:
    """Both processes must be alive in the worker's space or window."""
    if isinstance(placement, HerdrPlacement) and isinstance(split, HerdrSplit):
        return _in_herdr_space(run, env, placement, placement.terminal, split.terminal)
    if isinstance(placement, RexPlacement) and isinstance(split, RexSplit):
        return all(_rex_live(run, env, placement, block) is not None for block in (placement.block_id, split.block_id))
    raise HandoffError("review split does not match the worker backend")


def close_split(run: Runner, env: Env, placement: Placement, split: Split) -> None:
    """Close only the split owned by the worker's layout."""
    if isinstance(placement, HerdrPlacement) and isinstance(split, HerdrSplit):
        _edit(run, env, partial(_change_split, placement.space_id, split.terminal, None))
    elif isinstance(placement, RexPlacement) and isinstance(split, RexSplit):
        anchor = _rex_block(run, env, split.block_id)
        if anchor is not None and anchor.window_id == placement.window_id:
            _read(run, env, "rex", "block", "close", "-s", anchor.session_id, "-w", placement.window_id, split.block_id)
    else:
        raise HandoffError("review split does not match the worker backend")


def close_pane(run: Runner, env: Env, placement: Placement) -> None:
    """Close the worker's space or window and any extra shells it holds."""
    if isinstance(placement, HerdrPlacement):
        _edit(run, env, partial(_drop, placement))
    else:
        _read(run, env, "rex", "window", "close", placement.window_id)
