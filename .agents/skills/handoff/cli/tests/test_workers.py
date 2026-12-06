"""Boot, transcript and turn transitions with explicit app and clock dependencies."""

import json
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest

from models import (
    AgyLiveSnapshot,
    AgyReceipt,
    AgyWorkerRef,
    CompletedWait,
    ExitedPane,
    HandoffError,
    HerdrPlacement,
    LivePane,
    PaneState,
)
from workers import AgyWorker, WaitTiming, write_receipt


@dataclass
class Clock:
    events: list[Callable[[], object]] = field(default_factory=list)
    seconds: float = 0
    pauses: int = 0

    def now(self) -> float:
        return self.seconds

    def pause(self, seconds: float) -> None:
        self.seconds += seconds
        self.pauses += 1
        if self.events:
            self.events.pop(0)()
        if self.pauses > 20:
            raise AssertionError("wait did not finish after scripted transitions")


@dataclass
class FakePane:
    placement: HerdrPlacement = field(default_factory=lambda: HerdrPlacement("t-test", "s-test"))
    state: PaneState = field(default_factory=lambda: LivePane({}))
    sent: list[str] = field(default_factory=list)
    interrupts: int = 0
    on_interrupt: Callable[[], object] | None = None

    def send_line(self, text: str) -> None:
        self.sent.append(text)

    def interrupt_pane(self) -> None:
        self.interrupts += 1
        if self.on_interrupt is not None:
            self.on_interrupt()

    def capture(self) -> str:
        return ""

    def process_state(self) -> PaneState:
        return self.state

    def diagnostic_fields(self) -> dict[str, Any]:
        return {}

    def other_panes(self) -> list[str]:
        return []

    def close(self) -> None:
        self.state = ExitedPane({})


@dataclass
class WorkerWorld:
    worker: AgyWorker
    app: FakePane
    clock: Clock
    receipt: Path
    home: Path

    @classmethod
    def create(cls, path: Path) -> WorkerWorld:
        ref = AgyWorkerRef.for_handle(path / "task.json")
        clock, app = Clock(), FakePane()
        worker = AgyWorker(ref, path, app, WaitTiming(clock.pause, clock.now))
        return cls(worker, app, clock, path / "task.wait.json", path)

    def state(self, agent_state: str = "idle", **fields: object) -> None:
        self.worker.ref.state_path.write_text(
            json.dumps(
                {
                    "conversation_id": "conv-test",
                    "agent_state": agent_state,
                    "tool_confirmation_pending": False,
                    "subagents": [],
                    **fields,
                }
            )
        )

    def report(self, step: int, text: str) -> Path:
        path = self.home / ".gemini/antigravity-cli/brain/conv-test/.system_generated/logs/transcript.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a") as stream:
            stream.write(
                json.dumps(
                    {
                        "step_index": step,
                        "source": "MODEL",
                        "type": "PLANNER_RESPONSE",
                        "status": "DONE",
                        "content": text,
                    }
                )
                + "\n"
            )
        return path


def test_agy_first_send_waits_for_boot_idle(tmp_path: Path) -> None:
    world = WorkerWorld.create(tmp_path)
    world.clock.events = [lambda: world.state("working"), lambda: world.state("idle")]

    result = world.worker.send("brief", world.receipt)

    assert world.clock.pauses == 2
    assert world.app.sent == [f"Read and follow {result['message_path']}"]
    assert Path(result["message_path"]).read_text() == "brief"


def test_agy_first_send_binds_receipt_when_conversation_starts(tmp_path: Path) -> None:
    world = WorkerWorld.create(tmp_path)
    world.state("initializing", conversation_id="")
    world.clock.events = [
        lambda: world.state("authenticating", conversation_id=""),
        lambda: world.state("idle", conversation_id=""),
    ]

    sent = world.worker.send("first brief", world.receipt)

    assert "conversation_id" not in sent
    assert json.loads(world.receipt.read_text())["kind"] == "agy-initial"
    world.clock.events = [
        lambda: world.state("working"),
        lambda: (world.report(0, "First report"), world.state("idle")),
    ]
    result = world.worker.wait(world.receipt)
    assert isinstance(result, CompletedWait)
    assert result.report == "First report"
    assert json.loads(world.receipt.read_text()) == {
        "kind": "agy",
        "conversation_id": "conv-test",
        "step_index": -1,
    }
    assert world.clock.pauses == 4


@pytest.mark.parametrize("failure", ["timeout", "exit", "error", "blocked"])
def test_agy_first_send_reports_boot_timeout_or_exit(tmp_path: Path, failure: str) -> None:
    world = WorkerWorld.create(tmp_path)
    if failure == "exit":
        world.app.state = ExitedPane({"code": 1})
    elif failure == "error":
        world.state("error")
    elif failure == "blocked":
        world.state("reviewing")

    with pytest.raises(HandoffError, match="kept message"):
        world.worker.send("brief", world.receipt)

    assert world.app.sent == []
    assert not world.receipt.exists()
    assert (world.worker.ref.messages_path / "msg-1.md").read_text() == "brief"
    if failure == "timeout":
        assert world.clock.seconds == 15


def test_agy_transcript_prefers_reported_path_and_falls_back(tmp_path: Path) -> None:
    world = WorkerWorld.create(tmp_path)
    fallback = world.report(1, "fallback")
    reported = tmp_path / "reported.jsonl"
    reported.write_text(fallback.read_text().replace("fallback", "reported"))
    world.state(transcript_path=str(reported))
    snapshot = world.worker.snapshot()
    assert isinstance(snapshot, AgyLiveSnapshot)
    transcript = world.worker.transcript(snapshot)
    assert transcript is not None and transcript.path == reported
    world.state(transcript_path="~/.gemini/antigravity/brain/conv-test/.system_generated/logs/transcript.jsonl")
    snapshot = world.worker.snapshot()
    assert isinstance(snapshot, AgyLiveSnapshot)
    transcript = world.worker.transcript(snapshot)
    assert transcript is not None and transcript.path == fallback
    assert transcript.report_after(-1) == "fallback"


def test_wait_agy_does_not_return_pre_send_idle(tmp_path: Path) -> None:
    world = WorkerWorld.create(tmp_path)
    world.state()
    world.report(1, "old")
    write_receipt(world.receipt, AgyReceipt("conv-test", 1))
    world.clock.events = [
        lambda: world.state("idle"),
        lambda: world.state("idle"),
        lambda: world.report(2, "new"),
    ]

    result = world.worker.wait(world.receipt)

    assert isinstance(result, CompletedWait)
    assert result.report == "new"
    assert world.clock.pauses == 3


def test_wait_agy_returns_when_activity_stops_without_final_report(tmp_path: Path) -> None:
    world = WorkerWorld.create(tmp_path)
    world.state("working")
    world.report(1, "old")
    write_receipt(world.receipt, AgyReceipt("conv-test", 1))
    world.clock.events = [lambda: world.state("idle")]

    result = world.worker.wait(world.receipt)

    assert isinstance(result, CompletedWait)
    assert result.report is None
    assert world.clock.pauses == 1


def test_agy_followup_uses_next_message_and_new_receipt(tmp_path: Path) -> None:
    world = WorkerWorld.create(tmp_path)
    world.state()
    world.worker.send("first", world.receipt)
    world.report(2, "first result")
    world.worker.send("second", world.receipt)
    receipt = json.loads(world.receipt.read_text())
    assert receipt["step_index"] == 2
    assert len(world.app.sent) == 2
    assert world.clock.pauses == 0
    world.clock.events = [lambda: world.report(3, "second result")]

    result = world.worker.wait(world.receipt)

    assert isinstance(result, CompletedWait)
    assert result.report == "second result"


@pytest.mark.parametrize(
    "fields",
    [
        {"agent_state": "working"},
        {"agent_state": "tool_use"},
        {"agent_state": "idle", "pending_input_count": 1},
        {"agent_state": "working", "pending_input_count": 1},
    ],
)
def test_agy_followup_requires_idle_without_queued_input(tmp_path: Path, fields: dict[str, Any]) -> None:
    world = WorkerWorld.create(tmp_path)
    world.state()
    world.worker.send("first", world.receipt)
    receipt = world.receipt.read_text()
    world.state(**fields)

    with pytest.raises(HandoffError, match="delivery requires idle"):
        world.worker.send("follow-up", world.receipt)

    assert len(world.app.sent) == 1
    assert world.receipt.read_text() == receipt
    assert (world.worker.ref.messages_path / "msg-2.md").read_text() == "follow-up"
    assert world.clock.pauses == 0


def test_agy_idle_followup_cannot_return_preceding_report_when_stopped(tmp_path: Path) -> None:
    world = WorkerWorld.create(tmp_path)
    world.state()
    world.worker.send("first", world.receipt)
    world.state("working")
    with pytest.raises(HandoffError):
        world.worker.send("too early", world.receipt)
    world.report(2, "Preceding report")
    world.state()
    world.worker.send("idle follow-up", world.receipt)
    assert json.loads(world.receipt.read_text())["step_index"] == 2
    world.clock.events = [lambda: world.state("working"), lambda: world.state("idle")]

    result = world.worker.wait(world.receipt)

    assert isinstance(result, CompletedWait)
    assert result.report is None
    assert len(world.app.sent) == 2
    assert world.clock.pauses == 2


def test_agy_interrupt_refuses_queue_appearing_while_settling(tmp_path: Path) -> None:
    world = WorkerWorld.create(tmp_path)
    world.state("working")
    world.app.on_interrupt = lambda: world.state("idle", pending_input_count=1)

    with pytest.raises(HandoffError, match="clear them in its pane"):
        world.worker.interrupt()

    assert world.app.interrupts == 1
    assert world.clock.pauses == 0


def test_wait_without_new_send_is_repeatable(tmp_path: Path) -> None:
    world = WorkerWorld.create(tmp_path)
    world.state()
    world.report(1, "report")

    first = world.worker.wait(world.receipt)
    second = world.worker.wait(world.receipt)

    assert first == second
    assert world.clock.pauses == 0
