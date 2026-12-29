"""Herdr and Rex placement, liveness and teardown at their command boundaries."""

from functools import partial
from typing import TYPE_CHECKING, Any

from handoff.apps import capture_screen, close_pane, close_split, open_pane, open_split, split_live, terminal_live
from handoff.models import HerdrPlacement, HerdrSplit, RexSplit
from tests.fakes import run_peer

if TYPE_CHECKING:
    from pathlib import Path

    from handoff.runtime import Env


def test_herdr_edits_only_its_space_and_reaps_terminals(env: Env, tmp_path: Path) -> None:
    # GIVEN
    other = {"id": "other", "tabs": []}
    state: dict[str, Any] = {"concurrent_space": other}
    run = partial(run_peer, state)
    placement = open_pane(run, env, "herdr", tmp_path, "worker", ["opencode-native"])

    # WHEN
    split = open_split(run, env, tmp_path, placement, "review", None)
    space = state["doc"]["value"]["spaces"][1]
    row = space["tabs"][0]["root"]["children"][0]["children"][0]
    live = split_live(run, env, placement, split)
    screen = capture_screen(run, env, placement)
    close_split(run, env, placement, split)
    after_split = set(state["terminals"])
    close_pane(run, env, placement)

    # THEN
    worker, reviewer = "terminal-1", "terminal-2"
    assert placement == HerdrPlacement(terminal=worker, space_id=space["id"])
    assert split == HerdrSplit(terminal=reviewer)
    assert live
    assert screen == ["worker screen"]
    assert row["type"] == "row"
    assert [block["content"]["terminal"] for block in row["children"]] == [worker, reviewer]
    assert after_split == {worker}
    assert not terminal_live(run, env, worker)
    assert state["doc"]["value"]["spaces"] == [other]
    assert state["terminals"] == {}


def test_rex_keeps_unrelated_blocks_and_checks_split_process(env: Env, tmp_path: Path) -> None:
    # GIVEN
    state: dict[str, Any] = {"blocks": {"anchor": "coordinator", "foreign": "other-window"}}
    run = partial(run_peer, state)
    rex_env = {**env, "REX_BLOCK": "anchor"}

    # WHEN
    placement = open_pane(run, rex_env, "rex", tmp_path, "worker", ["opencode-native"])
    split = open_split(run, rex_env, tmp_path, placement, "review", None)
    live = split_live(run, rex_env, placement, split)
    state["exits"] = {"review": 0}
    exited = split_live(run, rex_env, placement, split)
    screen = capture_screen(run, rex_env, placement)
    close_split(run, rex_env, placement, RexSplit(block_id="foreign"))
    close_split(run, rex_env, placement, split)
    after_split = set(state["blocks"])
    close_pane(run, rex_env, placement)

    # THEN
    assert live
    assert not exited
    assert screen == ["Rex screen"]
    assert after_split == {"anchor", "foreign", "worker"}
    assert state["blocks"] == {"anchor": "coordinator", "foreign": "other-window"}
