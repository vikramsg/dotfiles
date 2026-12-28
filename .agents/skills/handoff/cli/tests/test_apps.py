"""Herdr layout and Rex placement through their real command boundaries."""

import json
from pathlib import Path
from subprocess import CompletedProcess
from typing import Any

import pytest
from fakes import ScriptedCommands

from apps import HerdrApp, HerdrPane, RexApp, RexPane, RexSplit
from models import HandoffError, RexPlacement


def test_herdr_retries_document_conflict_then_closes_the_whole_worker_space(
    hc: HerdrScript,
    herdr: ScriptedCommands,
    tmp_path: Path,
) -> None:
    # GIVEN
    worker = HerdrApp(herdr).open_pane(tmp_path, "task", ["opencode-native"])
    extra = worker.split_pane(tmp_path, ["opencode-native"])
    other = HerdrApp(herdr).open_pane(tmp_path, "other", ["opencode-native"])
    hc.conflicts = 1

    # WHEN
    worker.close()

    # THEN
    assert extra.terminal not in hc.terminals and worker.placement.terminal not in hc.terminals
    assert set(hc.terminals) == {other.placement.terminal}
    assert [space["id"] for space in hc.document["spaces"]] == [other.placement.space_id]
    assert all("--no-parent" in argv for argv, _, _ in herdr.calls if argv[:2] == ["hc", "run"])


def test_herdr_keeps_terminal_if_layout_write_cannot_win(hc: HerdrScript, worker: HerdrPane) -> None:
    # GIVEN
    hc.conflicts = 5

    # WHEN
    with pytest.raises(HandoffError):
        worker.close()

    # THEN
    assert worker.process_state().live
    assert hc.document["spaces"][0]["id"] == worker.placement.space_id


def test_herdr_split_cleans_new_terminal_if_anchor_disappears(
    hc: HerdrScript,
    worker: HerdrPane,
    tmp_path: Path,
) -> None:
    # GIVEN
    hc.clear_on_run = True

    # WHEN
    with pytest.raises(HandoffError):
        worker.split_pane(tmp_path, ["opencode-native"])

    # THEN
    assert set(hc.terminals) == {worker.placement.terminal}


def test_herdr_missing_executable_keeps_previous_split(
    herdr: ScriptedCommands,
    worker: HerdrPane,
    tmp_path: Path,
) -> None:
    # GIVEN
    split = worker.split_pane(tmp_path, ["opencode-native"])

    # WHEN
    with pytest.raises(HandoffError):
        worker.split_pane(tmp_path, ["/not-an-executable"], replacing=split)

    # THEN
    assert worker.split_is_live(split)


def test_rex_creates_unfocused_window_and_right_split_then_closes_only_owned_resources(
    rex: ScriptedCommands,
    tmp_path: Path,
) -> None:
    # GIVEN
    app = RexApp(rex, "coordinator")

    # WHEN
    worker = app.open_pane(tmp_path, "task", ["opencode-native"])
    split = worker.split_pane(tmp_path, ["opencode-native"])
    worker.close_split(RexSplit(block_id="foreign"))
    worker.close_split(split)
    worker.close()

    # THEN
    commands = [call[0] for call in rex.calls]
    assert any(argv[1:5] == ["window", "new", "-s", "session"] and "--focus=false" in argv for argv in commands)
    assert any(
        argv[1:6] == ["split", "-s", "session", "-b", "worker"] and "--split=right" in argv and "--focus=false" in argv
        for argv in commands
    )
    assert [argv[-1] for argv in commands if argv[:3] == ["rex", "block", "close"]] == [split.block_id]
    assert commands[-1] == ["rex", "window", "close", "window"]


def test_rex_missing_anchor_does_not_close_previous_split(rex: ScriptedCommands, tmp_path: Path) -> None:
    # GIVEN
    pane = RexPane(rex, RexPlacement(window_id="different-window", block_id="worker"))

    # WHEN
    with pytest.raises(HandoffError):
        pane.split_pane(tmp_path, ["opencode-native"], replacing=RexSplit(block_id="review"))

    # THEN
    assert [call[0] for call in rex.calls] == [["rex", "block", "inspect", "worker", "--json"]]


def test_rex_reports_partial_enter_and_uses_plain_process_call(rex: ScriptedCommands) -> None:
    # GIVEN
    pane = RexPane(rex, RexPlacement(window_id="window", block_id="worker"))

    # WHEN
    with pytest.raises(HandoffError, match="Enter"):
        pane.send_line("one line")
    state = pane.process_state()
    exited = RexPane(rex, RexPlacement(window_id="window", block_id="review")).process_state()

    # THEN
    assert rex.calls[0][0] == ["rex", "send", "-b", "worker", "one line"]
    assert rex.calls[1][0] == ["rex", "send-key", "-b", "worker", "enter"]
    assert rex.calls[2][0] == ["rex", "block", "call", "-b", "worker", "process"]
    assert state.live and not exited.live and exited.evidence == {"last_exit": 1}


@pytest.fixture
def hc() -> HerdrScript:
    return HerdrScript()


@pytest.fixture
def herdr(hc: HerdrScript) -> ScriptedCommands:
    return ScriptedCommands(environment={}, reply=hc.reply)


@pytest.fixture
def worker(herdr: ScriptedCommands, tmp_path: Path) -> HerdrPane:
    return HerdrApp(herdr).open_pane(tmp_path, "task", ["opencode-native"])


@pytest.fixture
def rex() -> ScriptedCommands:
    return ScriptedCommands(environment={}, reply=RexScript().reply)


class HerdrScript:
    def __init__(self) -> None:
        self.terminals: dict[str, str] = {}
        self.document: dict[str, Any] = {"spaces": []}
        self.conflicts = 0
        self.clear_on_run = False
        self.version = 0
        self.next_terminal = 1

    def reply(self, argv: list[str], stdin: str | None) -> CompletedProcess[str]:
        match argv[1:]:
            case ["run", *_]:
                terminal = f"t{self.next_terminal}"
                self.next_terminal += 1
                self.terminals[terminal] = "live"
                if self.clear_on_run:
                    self.document = {"spaces": []}
                out = json.dumps({"address": terminal})
            case ["connect"]:
                assert stdin is not None
                call = json.loads(stdin.splitlines()[-1])
                out = json.dumps({"id": call["id"], **self.rpc(call["method"], call["params"])})
            case ["get", terminal, "--json"]:
                if terminal not in self.terminals:
                    return CompletedProcess(argv, 1, "", '{"error":{"kind":"not_found"}}')
                out = json.dumps({"state": self.terminals[terminal]})
            case ["kill", terminal]:
                self.terminals[terminal] = "finished"
                out = ""
            case ["rm", terminal]:
                del self.terminals[terminal]
                out = ""
            case _:
                raise AssertionError(argv)
        return CompletedProcess(argv, 0, out, "")

    def rpc(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        if method == "doc.get":
            return {"result": {"value": self.document, "version": self.version}}
        if self.conflicts:
            self.conflicts -= 1
            self.version += 1
            return {"error": "conflict"}
        assert params["version"] == self.version
        self.document = params["value"]
        self.version += 1
        return {"result": {}}


class RexScript:
    def reply(self, argv: list[str], stdin: str | None) -> CompletedProcess[str]:
        match argv[1:]:
            case ["block", "inspect", block, "--json"]:
                window = "foreign-window" if block == "foreign" else "window"
                data = {"session_id": "session", "block": {"window_id": window}}
            case ["window", "new", *_]:
                data = {"window_id": "window", "block_ids": ["worker"]}
            case ["split", *_]:
                data = {"block_ids": ["review"]}
            case ["block", "call", "-b", block, "process"]:
                data = {"last_exit": None if block == "worker" else 1}
            case ["send-key", "-b", "worker", "enter"]:
                return CompletedProcess(argv, 1, "", "could not send key")
            case ["block", "close", *_] | ["window", "close", *_] | ["send", *_]:
                data = {}
            case _:
                raise AssertionError(argv)
        return CompletedProcess(argv, 0, json.dumps(data), "")
