"""Herdr layout and teardown and Rex windows, with `hc` and `rex` answered in-process."""

import json
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
from fake_services import ScriptedCommands

from apps import HerdrApp, HerdrPane, RexApp, RexPane
from models import ExitedPane, HandoffError, HerdrPlacement, LivePane, RexPlacement, SplitDirection


@dataclass
class Hc:
    """Terminals and the `herdr-app` document; `conflicts` writes by the app land between a read and a write."""

    terminals: dict[str, str] = field(default_factory=dict)
    value: Any = None
    version: int = 1
    conflicts: int = 0
    conflicting_value: Any = None

    def reply(self, argv: list[str], stdin: str | None) -> subprocess.CompletedProcess[str]:
        match argv[1:]:
            case ["run", *_]:
                address = f"t{len(self.terminals) + 1}"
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


@pytest.mark.parametrize(("direction", "indices"), [("right", (1, 0)), ("down", (0, 1))])
def test_herdr_splits_beside_the_worker_and_closes_only_the_split(
    hc: Hc, hc_commands: ScriptedCommands, space: HerdrPlacement, direction: SplitDirection, indices: tuple[int, ...]
) -> None:
    hc.value["selected_space_id"] = "sp-other"
    hc.value["spaces"][1]["tabs"][0]["focused_block_id"] = "worker"
    hc.conflicts = 1
    before = json.loads(json.dumps(hc.value))
    pane = HerdrPane(commands=hc_commands, placement=space)
    worktree = Path("/work/a task")

    split_id = pane.split_pane(worktree, ["top", "--flag"], direction=direction)

    assert hc_commands.calls[0][0] == [
        "hc",
        "run",
        "--json",
        "--bg",
        "--no-parent",
        "--cwd",
        str(worktree),
        "--",
        "top",
        "--flag",
    ]
    assert hc.value["selected_space_id"] == "sp-other"
    assert hc.value["spaces"][0] == before["spaces"][0]
    worker_tab, other_tab = hc.value["spaces"][1]["tabs"]
    assert other_tab == before["spaces"][1]["tabs"][1]
    assert worker_tab["focused_block_id"] == "worker"
    split = worker_tab["root"]
    for index in indices:
        split = split["children"][index]
    assert split["content"] == {"terminal": split_id}
    assert hc.terminals[split_id] == "live"

    pane.close_split(split_id)
    pane.close_split(split_id)

    assert hc.value == before
    assert set(hc.terminals) == {"t-worker", "t-shell", "t-coordinator"}


def test_herdr_wraps_a_worker_that_is_the_tab_root(hc: Hc, hc_commands: ScriptedCommands) -> None:
    hc.terminals["t-worker"] = "live"
    worker = {"id": "p-worker", "type": "block", "content": {"terminal": "t-worker"}}
    document: dict[str, Any] = {"spaces": [{"id": "sp-worker", "tabs": [{"id": "tab-worker", "root": worker}]}]}
    hc.value = document
    pane = HerdrPane(commands=hc_commands, placement=HerdrPlacement(terminal="t-worker", space_id="sp-worker"))

    split_id = pane.split_pane(Path("/work/task"), ["top"], direction="down")

    [tab] = hc.value["spaces"][0]["tabs"]
    anchor, split = tab["root"]["children"]
    assert tab["root"]["type"] == "column"
    assert tab["id"] == "tab-worker"
    assert anchor == worker
    assert split["content"] == {"terminal": split_id}


def test_herdr_failed_split_insertion_does_not_leave_a_terminal(hc: Hc, hc_commands: ScriptedCommands) -> None:
    pane = HerdrPane(commands=hc_commands, placement=HerdrPlacement(terminal="t-missing", space_id="sp-missing"))

    with pytest.raises(HandoffError, match="t-missing"):
        pane.split_pane(Path("/work/task"), ["top"])

    assert hc.terminals == {}
    assert hc.value is None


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


@pytest.mark.parametrize(
    ("direction", "where", "program", "executable"),
    [("right", "right", "top", "/opt/bin/top"), ("down", "below", "./bin/run", "/work/task/bin/run")],
)
def test_rex_splits_in_the_workers_session_without_focus(
    direction: SplitDirection, where: str, program: str, executable: str
) -> None:
    commands = ScriptedCommands(
        environment={},
        reply=lambda argv, _: subprocess.CompletedProcess(
            argv,
            0,
            '{"session_id":"session:1"}' if argv[1] == "block" else '{"block_ids":["block:new","block:worker"]}',
            "",
        ),
    )
    pane = RexPane(commands=commands, placement=RexPlacement(window_id="window:2", block_id="block:worker"))

    split_id = pane.split_pane(Path("/work/task"), [program, "--", "arg with spaces"], direction=direction)

    assert split_id == "block:new"
    assert [argv for argv, _, _ in commands.calls] == [
        ["rex", "block", "inspect", "block:worker", "--json"],
        [
            "rex",
            "split",
            "-s",
            "session:1",
            "-b",
            "block:worker",
            f"--split={where}",
            "--cwd",
            "/work/task",
            "--focus=false",
            "--shell=none",
            "--json",
            "--",
            executable,
            "--",
            "arg with spaces",
        ],
    ]


@pytest.mark.parametrize(("returncode", "stderr"), [(0, ""), (3, "block target not found")])
def test_rex_closes_only_the_requested_split_in_the_workers_session(returncode: int, stderr: str) -> None:
    commands = ScriptedCommands(
        environment={},
        reply=lambda argv, _: (
            subprocess.CompletedProcess(argv, 0, '{"session_id":"session:1"}', "")
            if argv[2] == "inspect"
            else subprocess.CompletedProcess(argv, returncode, "", stderr)
        ),
    )
    pane = RexPane(commands=commands, placement=RexPlacement(window_id="window:2", block_id="block:worker"))

    pane.close_split("block:split")

    assert [argv for argv, _, _ in commands.calls] == [
        ["rex", "block", "inspect", "block:worker", "--json"],
        ["rex", "block", "close", "-s", "session:1", "block:split"],
    ]


def test_rex_split_close_propagates_a_server_error() -> None:
    commands = ScriptedCommands(
        environment={},
        reply=lambda argv, _: (
            subprocess.CompletedProcess(argv, 0, '{"session_id":"session:1"}', "")
            if argv[2] == "inspect"
            else subprocess.CompletedProcess(argv, 1, "", "connection refused")
        ),
    )
    pane = RexPane(commands=commands, placement=RexPlacement(window_id="window:2", block_id="block:worker"))

    with pytest.raises(HandoffError, match="connection refused"):
        pane.close_split("block:split")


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
