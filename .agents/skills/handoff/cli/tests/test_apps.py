"""Herdr layout and teardown and Rex windows, with `hc` and `rex` answered in-process."""

import json
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
from fake_services import ScriptedCommands

from apps import HerdrApp, HerdrPane, RexApp, RexPane
from models import ExitedPane, HandoffError, HerdrPlacement, LivePane, RexPlacement, RexSplit


@dataclass
class Hc:
    """Terminals and the `herdr-app` document; `conflicts` writes by the app land between a read and a write."""

    terminals: dict[str, str] = field(default_factory=dict)
    value: Any = None
    version: int = 1
    conflicts: int = 0
    conflicting_value: Any = None
    next_terminal: int = 1

    def reply(self, argv: list[str], stdin: str | None) -> subprocess.CompletedProcess[str]:
        match argv[1:]:
            case ["run", *_]:
                address = f"t{self.next_terminal}"
                self.next_terminal += 1
                self.terminals[address] = "live"
                return self.completed(json.dumps({"address": address}))
            case ["connect"]:
                calls = [json.loads(line) for line in (stdin or "").splitlines()]
                return self.completed("\n".join(json.dumps({"id": call["id"], **self.rpc(call)}) for call in calls))
            case ["get", terminal, "--json"]:
                if terminal not in self.terminals:
                    return self.not_found()
                return self.completed(json.dumps({"state": self.terminals[terminal]}))
            case ["read", terminal, *_]:
                return self.completed("screen") if terminal in self.terminals else self.not_found()
            case ["kill", terminal]:
                if terminal not in self.terminals:
                    return self.not_found()
                self.terminals[terminal] = "finished"
                return self.completed("")
            case ["rm", terminal]:
                if self.terminals.pop(terminal, None) is None:
                    return self.not_found()
                return self.completed("")
        raise AssertionError(f"unexpected {argv}")

    @staticmethod
    def completed(stdout: str) -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess([], 0, stdout, "")

    @staticmethod
    def not_found() -> subprocess.CompletedProcess[str]:
        return subprocess.CompletedProcess([], 3, "", '{"error":{"kind":"not_found"}}')

    def rpc(self, call: dict[str, Any]) -> dict[str, Any]:
        match call["method"]:
            case "hello":
                return {"result": {}}
            case "doc.get":
                return {"result": {"value": self.value, "version": self.version}}
            case "doc.set":
                if self.conflicts:
                    self.conflicts -= 1
                    self.version += 1
                    if self.conflicting_value is not None:
                        self.value = self.conflicting_value
                if call["params"]["version"] != self.version:
                    return {"error": {"kind": "conflict"}}
                self.value, self.version = call["params"]["value"], self.version + 1
                return {"result": {}}
        raise AssertionError(f"unexpected {call}")


@pytest.fixture
def hc() -> Hc:
    return Hc()


@pytest.fixture
def hc_commands(hc: Hc) -> ScriptedCommands:
    return ScriptedCommands(environment={}, reply=hc.reply)


@pytest.fixture
def space(hc: Hc) -> HerdrPlacement:
    """The worker's space with a second tab, a mod block and a terminal that core no longer has, next to another."""
    hc.terminals.update({"t-worker": "live", "t-shell": "live", "t-coordinator": "live"})
    hc.value = {
        "spaces": [
            {"id": "sp-other", "tabs": [{"root": {"type": "block", "content": {"terminal": "t-coordinator"}}}]},
            {
                "id": "sp-worker",
                "tabs": [
                    {
                        "root": {
                            "type": "row",
                            "children": [
                                {
                                    "type": "column",
                                    "children": [
                                        {"type": "block", "content": {"terminal": "t-worker"}},
                                        {"type": "block", "content": {"mod": "gitview"}},
                                    ],
                                }
                            ],
                        }
                    },
                    {
                        "root": {
                            "type": "column",
                            "children": [
                                {"type": "block", "content": {"terminal": "t-shell"}},
                                {"type": "block", "content": {"terminal": "vm-us/t-gone"}},
                            ],
                        }
                    },
                ],
            },
        ]
    }
    return HerdrPlacement(terminal="t-worker", space_id="sp-worker")


def test_herdr_open_creates_a_missing_document_with_one_space_for_the_worker(
    hc: Hc, hc_commands: ScriptedCommands
) -> None:
    pane = HerdrApp(commands=hc_commands).open_pane(Path("/work/task"), "task", ["opencode", "mini"])

    [space] = hc.value["spaces"]
    assert space["id"] == pane.placement.space_id
    assert space["folder"] == "/work/task"
    [tab] = space["tabs"]
    assert tab["root"]["children"][0]["children"][0]["content"] == {"terminal": pane.placement.terminal}
    run = hc_commands.calls[0][0]
    assert run[:2] == ["hc", "run"] and "--no-parent" in run
    assert run[run.index("--cwd") + 1] == "/work/task"


def test_herdr_open_retries_a_write_that_lost_to_the_app(hc: Hc, hc_commands: ScriptedCommands) -> None:
    hc.value, hc.conflicts = {"spaces": []}, 1

    pane = HerdrApp(commands=hc_commands).open_pane(Path("/work/task"), "task", ["opencode"])

    assert [space["id"] for space in hc.value["spaces"]] == [pane.placement.space_id]


def test_herdr_open_on_a_document_it_does_not_know_keeps_and_names_the_terminal(
    hc: Hc, hc_commands: ScriptedCommands
) -> None:
    hc.value = {"panes": []}

    with pytest.raises(HandoffError, match="shape this CLI does not know") as refused:
        HerdrApp(commands=hc_commands).open_pane(Path("/work/task"), "task", ["opencode"])

    assert hc.value == {"panes": []}
    assert hc.terminals == {"t1": "live"}
    assert "kept Herdr terminal t1" in str(refused.value)


def test_herdr_close_removes_the_space_then_every_terminal_it_held(
    hc: Hc, hc_commands: ScriptedCommands, space: HerdrPlacement
) -> None:
    HerdrPane(commands=hc_commands, placement=space).close()

    assert [space["id"] for space in hc.value["spaces"]] == ["sp-other"]
    assert hc.terminals == {"t-coordinator": "live"}
    commands = [argv for argv, _, _ in hc_commands.calls]
    assert [argv for argv in commands if argv[1] in ("kill", "rm")] == [
        ["hc", command, terminal] for terminal in ["t-worker", "t-shell", "vm-us/t-gone"] for command in ("kill", "rm")
    ]
    last_write = max(i for i, argv in enumerate(commands) if argv == ["hc", "connect"])
    assert last_write < commands.index(["hc", "kill", "t-worker"])


def test_herdr_close_closes_the_worker_terminal_without_its_space(hc: Hc, hc_commands: ScriptedCommands) -> None:
    hc.terminals["t-worker"] = "live"
    hc.value = {"spaces": []}

    HerdrPane(commands=hc_commands, placement=HerdrPlacement(terminal="t-worker", space_id="sp-gone")).close()

    assert hc.terminals == {}


def test_herdr_close_takes_terminals_only_from_the_snapshot_its_write_won(
    hc: Hc, hc_commands: ScriptedCommands, space: HerdrPlacement
) -> None:
    hc.terminals["t-new"] = "live"
    winning = json.loads(json.dumps(hc.value))
    winning["spaces"][1]["tabs"][1]["root"]["children"][0]["content"]["terminal"] = "t-new"
    hc.conflicts, hc.conflicting_value = 1, winning

    HerdrPane(commands=hc_commands, placement=space).close()

    assert hc.terminals == {"t-shell": "live", "t-coordinator": "live"}


def test_herdr_close_keeps_every_terminal_when_its_write_keeps_losing(
    hc: Hc, hc_commands: ScriptedCommands, space: HerdrPlacement
) -> None:
    before = dict(hc.terminals)
    hc.conflicts = 5

    with pytest.raises(HandoffError, match="kept losing"):
        HerdrPane(commands=hc_commands, placement=space).close()

    assert hc.terminals == before


def test_herdr_close_refuses_a_layout_node_it_does_not_know(
    hc: Hc, hc_commands: ScriptedCommands, space: HerdrPlacement
) -> None:
    hc.value["spaces"][1]["tabs"][1]["root"]["children"].append({"type": "block", "content": {"browser": "https://x"}})
    before = json.loads(json.dumps(hc.value))

    with pytest.raises(HandoffError, match="shape this CLI does not know"):
        HerdrPane(commands=hc_commands, placement=space).close()

    assert hc.value == before
    assert "finished" not in hc.terminals.values()


def test_herdr_pane_of_a_missing_terminal_is_exited_with_an_empty_screen(hc_commands: ScriptedCommands) -> None:
    pane = HerdrPane(commands=hc_commands, placement=HerdrPlacement(terminal="t-gone", space_id="sp"))

    assert isinstance(pane.process_state(), ExitedPane)
    assert pane.capture() == ""


def test_herdr_split_replaces_the_old_terminal_and_preserves_the_rest_of_the_layout(
    hc: Hc, hc_commands: ScriptedCommands, space: HerdrPlacement
) -> None:
    worker = HerdrPane(commands=hc_commands, placement=space)
    before = json.loads(json.dumps(hc.value))
    worktree = Path("/work/task")

    first = worker.split_pane(worktree, ["opencode-native"])
    replacement = worker.split_pane(worktree, ["opencode-native"], replacing=first)

    saved_space = hc.value["spaces"][1]
    [row, mod] = saved_space["tabs"][0]["root"]["children"][0]["children"]
    assert row["type"] == "row"
    assert [block["content"]["terminal"] for block in row["children"]] == [space.terminal, replacement.terminal]
    assert mod["content"] == {"mod": "gitview"}
    assert saved_space["tabs"][1] == before["spaces"][1]["tabs"][1]
    assert hc.value["spaces"][0] == before["spaces"][0]
    assert first.terminal not in hc.terminals
    assert worker.split_is_live(replacement)
    assert {argv[0] for argv, _, _ in hc_commands.calls} == {"hc"}

    worker.close_split(replacement)

    assert replacement.terminal not in hc.terminals
    assert hc.value == before


def test_herdr_missing_anchor_does_not_start_a_split_in_another_space(
    hc: Hc, hc_commands: ScriptedCommands, space: HerdrPlacement
) -> None:
    worker = HerdrPane(commands=hc_commands, placement=space)
    worktree = Path("/work/task")
    split = worker.split_pane(worktree, ["opencode-native"])
    row = hc.value["spaces"][1]["tabs"][0]["root"]["children"][0]["children"][0]
    anchor = row["children"].pop(0)
    hc.value["spaces"][0]["tabs"].append({"root": anchor})
    before = json.loads(json.dumps(hc.value))
    hc_commands.calls.clear()

    with pytest.raises(HandoffError, match="not live in Herdr space"):
        worker.split_pane(worktree, ["opencode-native"], replacing=split)

    assert hc.value == before
    assert not any(argv[1] in ("run", "kill", "rm") for argv, _, _ in hc_commands.calls)
    assert hc.terminals[space.terminal] == "live"
    assert hc.terminals[split.terminal] == "live"


def test_herdr_missing_executable_leaves_the_previous_split_alive(
    hc: Hc, hc_commands: ScriptedCommands, space: HerdrPlacement
) -> None:
    worker = HerdrPane(commands=hc_commands, placement=space)
    worktree = Path("/work/task")
    split = worker.split_pane(worktree, ["opencode-native"])
    before = json.loads(json.dumps(hc.value))
    hc_commands.missing_executables.add("missing")
    hc_commands.calls.clear()

    with pytest.raises(HandoffError, match="missing is not on PATH"):
        worker.split_pane(worktree, ["missing"], replacing=split)

    assert hc.value == before
    assert hc.terminals[split.terminal] == "live"
    assert not any(argv[1] in ("run", "kill", "rm") for argv, _, _ in hc_commands.calls)


def test_herdr_reaps_new_terminal_when_a_concurrent_edit_removes_the_worker(
    hc: Hc, hc_commands: ScriptedCommands, space: HerdrPlacement
) -> None:
    hc.conflicts = 1
    hc.conflicting_value = {"spaces": [hc.value["spaces"][0]]}
    worker = HerdrPane(commands=hc_commands, placement=space)
    before = dict(hc.terminals)

    with pytest.raises(HandoffError, match="not live in Herdr space"):
        worker.split_pane(Path("/work/task"), ["opencode-native"])

    assert hc.terminals == before
    assert hc.value == hc.conflicting_value
    assert [argv[1] for argv, _, _ in hc_commands.calls if argv[1] in ("run", "kill", "rm")] == ["run", "kill", "rm"]


def test_herdr_close_split_leaves_a_pane_in_another_space_alone(
    hc: Hc, hc_commands: ScriptedCommands, space: HerdrPlacement
) -> None:
    worker = HerdrPane(commands=hc_commands, placement=space)
    split = worker.split_pane(Path("/work/task"), ["opencode-native"])
    column = hc.value["spaces"][1]["tabs"][0]["root"]["children"][0]
    row = column["children"][0]
    anchor, moved = row["children"]
    column["children"][0] = anchor
    hc.value["spaces"][0]["tabs"].append({"root": moved})
    before = json.loads(json.dumps(hc.value))
    hc_commands.calls.clear()

    worker.close_split(split)

    assert hc.value == before
    assert hc.terminals[split.terminal] == "live"
    assert [argv[1] for argv, _, _ in hc_commands.calls] == ["connect"]


def test_rex_opens_the_worker_in_the_coordinator_blocks_session_without_focus() -> None:
    commands = ScriptedCommands(
        environment={},
        reply=lambda argv, _: subprocess.CompletedProcess(
            argv,
            0,
            json.dumps({"session_id": "session:1"})
            if argv[1] == "block"
            else json.dumps({"window_id": "window:2", "block_ids": ["block:2"]}),
            "",
        ),
    )

    pane = RexApp(commands=commands, coordinator_block="block:0").open_pane(
        Path("/work/task"), "task", ["opencode", "mini", "--session", "ses_1"]
    )

    assert pane.placement == RexPlacement(window_id="window:2", block_id="block:2")
    assert [argv for argv, _, _ in commands.calls] == [
        ["rex", "block", "inspect", "block:0", "--json"],
        [
            *["rex", "window", "new", "-s", "session:1", "task", "--cwd", "/work/task", "--focus=false"],
            *["--keep-open", "--shell", "none", "--json", "--", "/opt/bin/opencode", "mini", "--session", "ses_1"],
        ],
    ]


def test_rex_refuses_to_open_outside_a_rex_block() -> None:
    commands = ScriptedCommands(environment={}, reply=lambda argv, _: subprocess.CompletedProcess(argv, 0, "", ""))

    with pytest.raises(HandoffError, match="REX_BLOCK is not set"):
        RexApp(commands=commands, coordinator_block=None).open_pane(Path("/work/task"), "task", ["opencode"])

    assert commands.calls == []


@dataclass
class RexBlocks:
    windows: dict[str, str] = field(
        default_factory=lambda: {"block:worker": "window:worker", "block:other": "window:other"}
    )
    next_split: int = 1

    def reply(self, argv: list[str], _: str | None) -> subprocess.CompletedProcess[str]:
        match argv[1:]:
            case ["block", "inspect", block_id, "--json"]:
                window = self.windows.get(block_id)
                if window is None:
                    return subprocess.CompletedProcess(argv, 1, "", "block not_found")
                data = {"session_id": "session:worker", "block": {"window_id": window}}
            case ["block", "call", "-b", block_id, "process"]:
                assert block_id in self.windows
                data = {"last_exit": None}
            case ["block", "close", "-s", "session:worker", "-w", window, block_id]:
                assert self.windows.pop(block_id) == window
                data = {}
            case ["split", "-s", "session:worker", "-b", block_id, *_]:
                split = f"block:split-{self.next_split}"
                self.next_split += 1
                self.windows[split] = self.windows[block_id]
                data = {"block_ids": [split]}
            case _:
                raise AssertionError(f"unexpected {argv}")
        return subprocess.CompletedProcess(argv, 0, json.dumps(data), "")


@pytest.fixture
def rex_blocks() -> RexBlocks:
    return RexBlocks()


@pytest.fixture
def rex_commands(rex_blocks: RexBlocks) -> ScriptedCommands:
    return ScriptedCommands(environment={}, reply=rex_blocks.reply)


@pytest.fixture
def rex_worker(rex_commands: ScriptedCommands) -> RexPane:
    return RexPane(commands=rex_commands, placement=RexPlacement(window_id="window:worker", block_id="block:worker"))


def test_rex_split_replaces_only_its_block_and_runs_to_the_right_without_focus(
    rex_worker: RexPane, rex_blocks: RexBlocks, rex_commands: ScriptedCommands
) -> None:
    worktree = Path("/work/task")
    argv = ["opencode-native", "--session", "ses_review"]
    first = rex_worker.split_pane(worktree, argv)
    second = rex_worker.split_pane(worktree, argv, replacing=first)

    assert rex_blocks.windows == {
        "block:worker": "window:worker",
        "block:other": "window:other",
        second.block_id: "window:worker",
    }
    assert rex_worker.split_is_live(second)
    expected = [
        "rex",
        "split",
        "-s",
        "session:worker",
        "-b",
        "block:worker",
        "--split=right",
        "--focus=false",
        "--keep-open",
        "--cwd",
        str(worktree),
        "--shell",
        "none",
        "--json",
        "--",
        "/opt/bin/opencode-native",
        "--session",
        "ses_review",
    ]
    splits = [command for command, _, _ in rex_commands.calls if command[1] == "split"]
    assert splits == [expected, expected]


def test_rex_missing_anchor_leaves_the_previous_split_alive(
    rex_worker: RexPane, rex_blocks: RexBlocks, rex_commands: ScriptedCommands
) -> None:
    worktree = Path("/work/task")
    first = rex_worker.split_pane(worktree, ["opencode-native"])
    del rex_blocks.windows["block:worker"]
    before = dict(rex_blocks.windows)
    rex_commands.calls.clear()

    with pytest.raises(HandoffError, match="not live in Rex window"):
        rex_worker.split_pane(worktree, ["opencode-native"], replacing=first)

    assert rex_blocks.windows == before
    assert not any(argv[1] == "split" for argv, _, _ in rex_commands.calls)


def test_rex_missing_executable_leaves_the_previous_split_alive(
    rex_worker: RexPane, rex_blocks: RexBlocks, rex_commands: ScriptedCommands
) -> None:
    worktree = Path("/work/task")
    split = rex_worker.split_pane(worktree, ["opencode-native"])
    before = dict(rex_blocks.windows)
    rex_commands.missing_executables.add("missing")
    rex_commands.calls.clear()

    with pytest.raises(HandoffError, match="missing is not on PATH"):
        rex_worker.split_pane(worktree, ["missing"], replacing=split)

    assert rex_blocks.windows == before
    assert not any(argv[1] == "split" for argv, _, _ in rex_commands.calls)


def test_rex_close_split_leaves_blocks_in_other_windows_alone(rex_worker: RexPane, rex_blocks: RexBlocks) -> None:
    rex_worker.close_split(RexSplit(block_id="block:other"))

    assert "block:other" in rex_blocks.windows


def test_rex_send_reports_text_typed_without_a_confirmed_enter() -> None:
    commands = ScriptedCommands(
        environment={},
        reply=lambda argv, _: subprocess.CompletedProcess(argv, 1 if argv[-1] == "enter" else 0, "", "refused"),
    )

    with pytest.raises(HandoffError, match="Enter was not confirmed; do not retry"):
        RexPane(commands=commands, placement=RexPlacement(window_id="w", block_id="b")).send_line("Read and follow x")

    assert [argv[-1] for argv, _, _ in commands.calls] == ["Read and follow x", "enter"]


@pytest.mark.parametrize(
    ("returncode", "stdout", "stderr", "state"),
    [
        (0, '{"last_exit": null}', "", LivePane),
        (0, '{"last_exit": {"code": 1}}', "", ExitedPane),
        (1, "", "block not_found", ExitedPane),
    ],
)
def test_rex_process_state(returncode: int, stdout: str, stderr: str, state: type) -> None:
    commands = ScriptedCommands(
        environment={}, reply=lambda argv, _: subprocess.CompletedProcess(argv, returncode, stdout, stderr)
    )

    pane = RexPane(commands=commands, placement=RexPlacement(window_id="w", block_id="b"))

    assert isinstance(pane.process_state(), state)
