"""Boot, transcript and turn transitions with explicit app and clock dependencies."""

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal, override
from uuid import UUID

import pytest
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from models import (
    AgyInitialReceipt,
    AgyLiveSnapshot,
    AgyMessage,
    AgyReceipt,
    AgyResolvedReceipt,
    AgyWorkerRef,
    BlockedWait,
    ChildSession,
    CompletedWait,
    ExitedPane,
    ExitedWait,
    FailedWait,
    FrozenModel,
    HandoffError,
    HandoffFiles,
    HerdrPlacement,
    LivePane,
    MainSession,
    OpenCodeModel,
    OpenCodeWorkerRef,
    PaneState,
)
from processes import Commands
from workers import AgyWorker, OpenCodeLaunch, OpenCodeWorker, WaitTiming, write_receipt


class Clock(BaseModel):
    model_config = ConfigDict(validate_assignment=True, extra="forbid")

    events: list[Callable[[], object]] = Field(default_factory=list)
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


class FakePane(BaseModel):
    model_config = ConfigDict(validate_assignment=True, extra="forbid")

    placement: HerdrPlacement = Field(default_factory=lambda: HerdrPlacement(terminal="t-test", space_id="s-test"))
    state: PaneState = Field(default_factory=lambda: LivePane(evidence={}))
    sent: list[str] = Field(default_factory=list)
    interrupts: int = 0
    on_interrupt: Callable[[], object] | None = None
    on_send: Callable[[str], object] | None = None

    def send_line(self, text: str) -> None:
        self.sent.append(text)
        if self.on_send is not None:
            self.on_send(text)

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
        self.state = ExitedPane(evidence={})


class WorkerWorld(FrozenModel):
    worker: AgyWorker
    app: FakePane
    clock: Clock
    receipt: Path
    home: Path

    @classmethod
    def create(cls, path: Path) -> WorkerWorld:
        ref = AgyWorkerRef.for_handle(path / "task.json")
        ref.settings_path.parent.mkdir(parents=True, exist_ok=True)
        clock, app = Clock(), FakePane()
        worker = AgyWorker(ref=ref, home=path, app=app, timing=WaitTiming(pause=clock.pause, now=clock.now))
        return cls(
            worker=worker,
            app=app,
            clock=clock,
            receipt=HandoffFiles(handle_path=path / "task.json").receipt_path,
            home=path,
        )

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
    resolved = world.worker.current_receipt(world.receipt)
    assert isinstance(resolved, AgyResolvedReceipt)
    assert isinstance(resolved.turn, AgyReceipt)
    assert resolved.turn.conversation_id == "conv-test"
    assert resolved.turn.step_index == -1
    assert world.clock.pauses == 4


@pytest.mark.parametrize("failure", ["timeout", "exit", "error", "blocked"])
def test_agy_first_send_reports_boot_timeout_or_exit(tmp_path: Path, failure: str) -> None:
    world = WorkerWorld.create(tmp_path)
    if failure == "exit":
        world.app.state = ExitedPane(evidence={"code": 1})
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
    write_receipt(
        world.receipt,
        AgyReceipt(
            conversation_id="conv-test", step_index=1, message=AgyMessage(path=tmp_path / "manual.md", id=UUID(int=1))
        ),
    )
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
    write_receipt(
        world.receipt,
        AgyReceipt(
            conversation_id="conv-test", step_index=1, message=AgyMessage(path=tmp_path / "manual.md", id=UUID(int=1))
        ),
    )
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
    world.worker.wait(world.receipt)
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
    world.report(1, "first report")
    world.worker.wait(world.receipt)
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
    world.worker.wait(world.receipt)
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


def test_agy_pending_receipt_blocks_followup_despite_stale_idle(tmp_path: Path) -> None:
    world = WorkerWorld.create(tmp_path)
    world.state()
    reserved = []
    world.app.on_send = lambda _: reserved.append(world.worker.current_receipt(world.receipt))
    first = world.worker.send("first", world.receipt)

    with pytest.raises(HandoffError, match="previous agy handoff turn is pending"):
        world.worker.send("overlapping", world.receipt)

    assert len(world.app.sent) == 1
    assert isinstance(reserved[0], AgyReceipt)
    assert reserved[0].message.path == Path(first["message_path"])
    assert json.loads(world.receipt.read_text())["message_path"] == first["message_path"]


def test_stale_idle_stop_does_not_release_pending_turn(tmp_path: Path) -> None:
    world = WorkerWorld.create(tmp_path)
    world.state()
    world.worker.send("first", world.receipt)

    with pytest.raises(HandoffError, match="handoff turn is still pending"):
        world.worker.stop(world.receipt)

    assert world.app.interrupts == 0
    assert isinstance(world.worker.current_receipt(world.receipt), AgyReceipt)


def test_confirmed_stop_resolves_wait_without_sampled_activity(tmp_path: Path) -> None:
    world = WorkerWorld.create(tmp_path)
    world.state()
    world.worker.send("first", world.receipt)
    world.state("working")
    world.app.on_interrupt = lambda: world.state("idle")

    assert world.worker.stop(world.receipt)["interrupted"] is True
    result = world.worker.wait(world.receipt)

    assert isinstance(result, FailedWait)
    assert result.error == "agy turn interrupted by stop"
    assert world.clock.pauses == 0


def test_old_wait_is_pinned_after_stop_and_immediate_followup(tmp_path: Path) -> None:
    world = WorkerWorld.create(tmp_path)
    world.state(conversation_id="")
    first = world.worker.send("first", world.receipt)
    world.state("working")
    world.app.on_interrupt = lambda: world.state("idle")
    later = []

    def stop_and_send() -> None:
        world.worker.stop(world.receipt)
        later.append(world.worker.send("second", world.receipt))

    world.clock.events = [stop_and_send]
    result = world.worker.wait(world.receipt)

    assert isinstance(result, FailedWait)
    assert result.error == "agy turn interrupted by stop"
    assert json.loads(world.receipt.read_text())["message_path"] == later[0]["message_path"]
    assert later[0]["message_path"] != first["message_path"]
    assert len(world.app.sent) == 2


def test_first_resolved_result_wins_and_repeated_wait_is_stable(tmp_path: Path) -> None:
    world = WorkerWorld.create(tmp_path)
    world.state()
    world.worker.send("first", world.receipt)
    turn = world.worker.current_receipt(world.receipt)
    assert isinstance(turn, AgyReceipt)
    first = world.worker.resolve(
        turn, CompletedWait(worker=world.worker.ref, report="report", evidence={"status": "idle"})
    )

    late = world.worker.resolve(turn, FailedWait(worker=world.worker.ref, error="late interruption", evidence={}))

    assert late == first
    assert world.worker.wait(world.receipt) == first
    assert {path for path in world.worker.ref.messages_path.iterdir()} == {turn.message.path, turn.message.result_path}


def test_wait_returns_exit_after_owned_message_files_are_removed(tmp_path: Path) -> None:
    world = WorkerWorld.create(tmp_path)
    world.state()
    world.worker.send("first", world.receipt)
    world.state("working")

    def remove_files() -> None:
        world.app.close()
        world.worker.cleanup()
        world.receipt.unlink()

    world.clock.events = [remove_files]
    result = world.worker.wait(world.receipt)

    assert isinstance(result, ExitedWait)
    assert not world.worker.ref.messages_path.exists()


def test_wait_before_first_input_returns_unbound_idle_snapshot(tmp_path: Path) -> None:
    world = WorkerWorld.create(tmp_path)
    world.state(conversation_id="")

    result = world.worker.wait(world.receipt)

    assert isinstance(result, CompletedWait)
    assert result.report is None
    assert world.clock.pauses == 0


@pytest.mark.parametrize("conversation_id", ["", "conv-test"])
def test_blocked_wait_leaves_receipt_pending_for_user_answer(tmp_path: Path, conversation_id: str) -> None:
    world = WorkerWorld.create(tmp_path)
    world.state(conversation_id=conversation_id)
    sent = world.worker.send("first", world.receipt)
    world.state("reviewing", conversation_id=conversation_id)

    result = world.worker.wait(world.receipt)

    assert isinstance(result, BlockedWait)
    assert result.evidence["handoff_message_id"] == sent["handoff_message_id"]
    assert not isinstance(world.worker.current_receipt(world.receipt), AgyResolvedReceipt)
    with pytest.raises(HandoffError, match="previous agy handoff turn is pending"):
        world.worker.send("second", world.receipt)
    world.state()
    world.report(1, "Answered")
    completed = world.worker.wait(world.receipt)
    assert isinstance(completed, CompletedWait)
    assert completed.report == "Answered"


def test_uncertain_submission_keeps_reserved_turn_and_refuses_retry(tmp_path: Path) -> None:
    world = WorkerWorld.create(tmp_path)
    world.state()

    def failed_enter(_: str) -> None:
        raise HandoffError("Enter failed")

    world.app.on_send = failed_enter
    with pytest.raises(HandoffError, match="Enter failed"):
        world.worker.send("first", world.receipt)
    turn = world.worker.current_receipt(world.receipt)
    assert isinstance(turn, AgyReceipt)

    with pytest.raises(HandoffError, match="previous agy handoff turn is pending"):
        world.worker.send("retry", world.receipt)

    assert world.worker.current_receipt(world.receipt) == turn
    assert len(world.app.sent) == 1


def test_stop_does_not_resolve_from_another_conversations_report(tmp_path: Path) -> None:
    world = WorkerWorld.create(tmp_path)
    world.state()
    world.worker.send("first", world.receipt)
    report = world.report(1, "Unrelated report")
    world.state(conversation_id="other", transcript_path=str(report))

    with pytest.raises(HandoffError, match="conversation changed since send"):
        world.worker.stop(world.receipt)

    assert isinstance(world.worker.current_receipt(world.receipt), AgyReceipt)
    assert world.app.interrupts == 0


def test_another_conversations_failure_does_not_resolve_receipt(tmp_path: Path) -> None:
    world = WorkerWorld.create(tmp_path)
    world.state()
    sent = world.worker.send("first", world.receipt)
    world.state("error", conversation_id="other")

    result = world.worker.wait(world.receipt)

    assert isinstance(result, FailedWait)
    assert result.error == "agy conversation changed since send"
    assert result.evidence["handoff_message_id"] == sent["handoff_message_id"]
    assert isinstance(world.worker.current_receipt(world.receipt), AgyReceipt)


def test_queue_appearing_during_stop_does_not_resolve_pending_turn(tmp_path: Path) -> None:
    world = WorkerWorld.create(tmp_path)
    world.state()
    world.worker.send("first", world.receipt)
    world.state("working")
    world.app.on_interrupt = lambda: world.state("idle", pending_input_count=1)

    with pytest.raises(HandoffError, match="clear them in its pane"):
        world.worker.stop(world.receipt)

    assert isinstance(world.worker.current_receipt(world.receipt), AgyReceipt)
    world.state("working", pending_input_count=0)
    world.app.on_interrupt = lambda: world.state("idle")
    world.worker.stop(world.receipt)
    world.worker.send("second", world.receipt)
    assert len(world.app.sent) == 2


def test_initial_conversation_binding_survives_blocked_wait_and_switch(tmp_path: Path) -> None:
    world = WorkerWorld.create(tmp_path)
    world.state(conversation_id="")
    world.worker.send("first", world.receipt)
    pointer = world.receipt.read_text()
    world.state("reviewing")

    blocked = world.worker.wait(world.receipt)
    bound = world.worker.current_receipt(world.receipt)

    assert isinstance(blocked, BlockedWait)
    assert isinstance(bound, AgyReceipt)
    assert bound.conversation_id == "conv-test"
    assert world.receipt.read_text() == pointer
    other_log = world.report(1, "Unrelated report").rename(tmp_path / "other.jsonl")
    world.state("idle", conversation_id="other", transcript_path=str(other_log))
    changed = world.worker.wait(world.receipt)
    assert isinstance(changed, FailedWait)
    assert changed.error == "agy conversation changed since send"
    with pytest.raises(HandoffError, match="conversation changed since send"):
        world.worker.stop(world.receipt)
    assert world.worker.current_receipt(world.receipt) == bound
    assert world.app.interrupts == 0

    world.state()
    world.report(1, "Original report")
    completed = world.worker.wait(world.receipt)
    assert isinstance(completed, CompletedWait)
    assert completed.report == "Original report"


def test_initial_binding_first_observation_wins(tmp_path: Path) -> None:
    world = WorkerWorld.create(tmp_path)
    world.state(conversation_id="")
    world.worker.send("first", world.receipt)
    initial = world.worker.current_receipt(world.receipt)
    assert isinstance(initial, AgyInitialReceipt)
    world.state("working")
    first_snapshot = world.worker.snapshot()
    assert isinstance(first_snapshot, AgyLiveSnapshot)
    bound = world.worker.bind(initial, first_snapshot)
    world.state("working", conversation_id="other")
    later_snapshot = world.worker.snapshot()
    assert isinstance(later_snapshot, AgyLiveSnapshot)

    assert world.worker.bind(initial, later_snapshot) == bound
    assert bound.message.binding_path.is_file()


def test_stop_persists_initial_binding_before_interruption(tmp_path: Path) -> None:
    world = WorkerWorld.create(tmp_path)
    world.state(conversation_id="")
    world.worker.send("first", world.receipt)
    world.state("working")

    def switch_conversation() -> None:
        world.state("idle", conversation_id="other")

    world.app.on_interrupt = switch_conversation
    with pytest.raises(HandoffError, match="conversation changed since send"):
        world.worker.stop(world.receipt)

    bound = world.worker.current_receipt(world.receipt)
    assert isinstance(bound, AgyReceipt)
    assert bound.conversation_id == "conv-test"


class FakeOpenCodeCommands(Commands):
    state: dict[str, Any] = Field(
        default_factory=lambda: {
            "id": "ses-test",
            "time": {"idle": 0},
            "running": False,
            "inbox": [],
            "messages": [],
            "sent": [],
            "children": [],
        }
    )

    @override
    def api(self, method: str, path: str, body: dict[str, Any] | None = None) -> Any:
        root = "/api/session/ses-test"
        if method == "get":
            if path == "/api/session/active":
                active = {"ses-test": {}} if self.state["running"] else {}
                active.update({child["id"]: {} for child in self.state["children"] if child.get("running")})
                return {"data": active}
            if path.startswith("/api/session?parentID="):
                return {"data": self.state["children"]}
            for child in self.state["children"]:
                child_root = f"/api/session/{child['id']}"
                if path == child_root:
                    return {"data": child}
                if path in (child_root + "/permission", child_root + "/form", child_root + "/inbox"):
                    return {"data": child.get(path.rsplit("/", 1)[1], [])}
            if path == root:
                return {"data": self.state}
            if path in (root + "/permission", root + "/form"):
                return {"data": []}
            if path == root + "/inbox":
                return {"data": self.state["inbox"]}
            if path.startswith(root + "/message?"):
                return {"data": self.state["messages"]}
        elif method == "delete" and path.startswith(root + "/inbox/"):
            message_id = path.rsplit("/", 1)[1]
            self.state["inbox"] = [item for item in self.state["inbox"] if item["id"] != message_id]
            return None
        elif method == "post":
            if path == root + "/prompt":
                self.state["sent"].append(body)
                message_id = f"msg-{len(self.state['sent'])}"
                self.state["running"] = True
                self.state["time"] = {"busy": self.state["time"].get("idle", 0) + 1}
                self.state["inbox"] = [{"id": message_id}]
                return {"data": {"id": message_id}}
            if path == root + "/interrupt":
                interrupted = self.state["running"]
                if "finish_on_interrupt" in self.state:
                    self.complete(self.state.pop("finish_on_interrupt"))
                    interrupted = False
                elif interrupted:
                    self.state["running"] = False
                    self.state["outcome"] = "interrupted"
                    self.state["time"] = {"idle": self.state["time"].get("busy", 0) + 1}
                return {"interrupted": interrupted}
            if path == "/api/experimental/session/ses-test/wait":
                return None
        raise AssertionError(f"unexpected {method} {path}")

    def complete(self, text: str) -> None:
        self.state["running"] = False
        self.state["inbox"] = []
        self.state["outcome"] = "succeeded"
        self.state["time"] = {"idle": self.state["time"].get("busy", 0) + 1}
        self.state["messages"] = [
            {
                "time": {"completed": 1},
                "finish": "stop",
                "content": [{"type": "text", "text": text}],
            }
        ]


def test_opencode_old_wait_is_pinned_through_stop_and_immediate_followup(tmp_path: Path) -> None:
    commands, clock = FakeOpenCodeCommands(environment={}), Clock()
    worker = OpenCodeWorker(
        commands=commands,
        ref=OpenCodeWorkerRef(session_id="ses-test"),
        timing=WaitTiming(pause=clock.pause, now=clock.now),
    )
    receipt = tmp_path / "task.wait.json"
    first = worker.send("A", receipt)
    later = []

    def stop_and_complete_followup() -> None:
        worker.stop(receipt)
        later.append(worker.send("B", receipt))
        commands.complete("B report")

    clock.events = [stop_and_complete_followup]
    old = worker.wait(receipt)
    new = worker.wait(receipt)

    assert isinstance(old, FailedWait)
    assert old.evidence["message_id"] == first["message_id"]
    assert isinstance(new, CompletedWait)
    assert new.report == "B report"
    assert new.evidence["message_id"] == later[0]["message_id"]
    assert len(commands.state["sent"]) == 2


def test_external_opencode_refuses_overlap_and_repeats_its_completed_result(tmp_path: Path) -> None:
    commands, clock = FakeOpenCodeCommands(environment={}), Clock()
    worker = OpenCodeWorker(
        commands=commands,
        ref=OpenCodeWorkerRef(session_id="ses-test"),
        timing=WaitTiming(pause=clock.pause, now=clock.now),
    )
    receipt = tmp_path / "task.wait.json"
    worker.send("A", receipt)
    pointer = receipt.read_text()
    with pytest.raises(HandoffError, match="previous OpenCode handoff turn is pending"):
        worker.send("B", receipt)
    assert receipt.read_text() == pointer
    assert len(commands.state["sent"]) == 1
    commands.complete("A report")
    first = worker.wait(receipt)
    commands.complete("Unrelated later report")
    assert worker.wait(receipt) == first


def test_external_opencode_stop_cancels_undelivered_input(tmp_path: Path) -> None:
    commands, clock = FakeOpenCodeCommands(environment={}), Clock()
    worker = OpenCodeWorker(
        commands=commands,
        ref=OpenCodeWorkerRef(session_id="ses-test"),
        timing=WaitTiming(pause=clock.pause, now=clock.now),
    )
    receipt = tmp_path / "task.wait.json"
    worker.send("A", receipt)
    commands.state["running"] = False

    worker.stop(receipt)

    assert commands.state["inbox"] == []
    assert isinstance(worker.wait(receipt), FailedWait)


@pytest.mark.parametrize("completion", ["before_stop", "during_interrupt"])
def test_opencode_stop_preserves_success_completed_before_interruption(tmp_path: Path, completion: str) -> None:
    commands, clock = FakeOpenCodeCommands(environment={}), Clock()
    worker = OpenCodeWorker(
        commands=commands,
        ref=OpenCodeWorkerRef(session_id="ses-test"),
        timing=WaitTiming(pause=clock.pause, now=clock.now),
    )
    receipt = tmp_path / "task.wait.json"
    worker.send("A", receipt)
    if completion == "before_stop":
        commands.complete("A report")
    else:
        commands.state["finish_on_interrupt"] = "A report"

    assert worker.stop(receipt)["interrupted"] is False
    result = worker.wait(receipt)

    assert isinstance(result, CompletedWait)
    assert result.report == "A report"


def test_opencode_wait_keeps_intermediate_reply_pending_through_subagent_continuation(tmp_path: Path) -> None:
    commands, clock = FakeOpenCodeCommands(environment={}), Clock()
    worker = OpenCodeWorker(
        commands=commands,
        ref=OpenCodeWorkerRef(session_id="ses-test"),
        timing=WaitTiming(pause=clock.pause, now=clock.now),
    )
    receipt = tmp_path / "task.wait.json"
    worker.send("A", receipt)
    commands.complete("Intermediate reply")
    child = {"id": "ses-child", "time": {"idle": 0}, "running": True, "inbox": []}
    commands.state["children"] = [child]

    def queue_parent_continuation() -> None:
        commands.state["inbox"] = [{"id": "child-report"}]

    def resume_parent() -> None:
        commands.state.update(running=True, inbox=[], time={"busy": 10, "idle": 2})

    clock.events = [
        lambda: child.update(running=False, inbox=[{"id": "queued-child-work"}]),
        lambda: child.update(running=False, inbox=[], time={"idle": 5}),
        queue_parent_continuation,
        resume_parent,
        lambda: commands.complete("Final reply after review"),
    ]

    result = worker.wait(receipt)

    assert isinstance(result, CompletedWait)
    assert result.report == "Final reply after review"
    assert clock.pauses == 5


def test_agy_stop_transition_precedes_keys_and_prevents_concurrent_completion(tmp_path: Path) -> None:
    world = WorkerWorld.create(tmp_path)
    world.state()
    world.worker.send("A", world.receipt)
    turn = world.worker.current_receipt(world.receipt)
    assert isinstance(turn, AgyReceipt)
    world.state("working")
    world.worker.observe_activity(turn, {"status": "running"})
    observed = []
    world.clock.events = [
        lambda: world.worker.resolve(
            turn, FailedWait(worker=world.worker.ref, error="agy turn interrupted by stop", evidence={})
        )
    ]

    def wait_between_key_and_stop_result() -> None:
        assert world.worker.stopping_for(turn) is not None
        world.state("idle")
        observed.append(world.worker.wait(world.receipt))

    world.app.on_interrupt = wait_between_key_and_stop_result

    assert world.worker.stop(world.receipt)["interrupted"] is True
    assert isinstance(observed[0], FailedWait)
    assert observed[0].error == "agy turn interrupted by stop"
    assert world.worker.wait(world.receipt) == observed[0]


def test_agy_pending_stop_keeps_blocked_observation_reactive(tmp_path: Path) -> None:
    world = WorkerWorld.create(tmp_path)
    world.state()
    world.worker.send("A", world.receipt)
    turn = world.worker.current_receipt(world.receipt)
    assert isinstance(turn, AgyReceipt)
    world.worker.observe_activity(turn, {"status": "running"})
    world.worker.begin_stop(turn, {"status": "running"})
    world.clock.events = [lambda: world.state("reviewing")]

    result = world.worker.wait(world.receipt)

    assert isinstance(result, BlockedWait)
    assert not isinstance(world.worker.current_receipt(world.receipt), AgyResolvedReceipt)


@pytest.mark.parametrize("existing_request", [False, True])
def test_failed_agy_interrupt_cleans_only_its_newly_owned_request(tmp_path: Path, existing_request: bool) -> None:
    world = WorkerWorld.create(tmp_path)
    world.state()
    world.worker.send("A", world.receipt)
    turn = world.worker.current_receipt(world.receipt)
    assert isinstance(turn, AgyReceipt)
    world.state("working")
    if existing_request:
        world.worker.begin_stop(turn, {"status": "running"})

    def failed_key() -> None:
        assert world.worker.stopping_for(turn) is not None
        raise HandoffError("key dispatch failed")

    world.app.on_interrupt = failed_key

    with pytest.raises(HandoffError, match="key dispatch failed"):
        world.worker.stop(world.receipt)

    assert (world.worker.stopping_for(turn) is not None) == existing_request
    assert not isinstance(world.worker.current_receipt(world.receipt), AgyResolvedReceipt)


@pytest.mark.parametrize("conversation_id", ["", "conv-test"])
@pytest.mark.parametrize("settle", ["wait", "stop"])
def test_agy_cancelled_block_settles_across_wait_processes(tmp_path: Path, conversation_id: str, settle: str) -> None:
    world = WorkerWorld.create(tmp_path)
    world.state(conversation_id=conversation_id)
    world.worker.send("A", world.receipt)
    world.state("reviewing", conversation_id=conversation_id)
    assert isinstance(world.worker.wait(world.receipt), BlockedWait)
    world.state("idle", conversation_id=conversation_id)
    if settle == "stop":
        world.worker.stop(world.receipt)

    result = world.worker.wait(world.receipt)

    assert isinstance(result, CompletedWait)
    assert result.report is None
    assert world.clock.pauses == 0
    world.worker.send("B", world.receipt)
    assert len(world.app.sent) == 2


@pytest.mark.parametrize("initial", [True, False])
@pytest.mark.parametrize("state", ["idle", "working", "reviewing", "error", "initializing"])
def test_bound_conversation_cannot_reset_to_an_empty_identity(tmp_path: Path, initial: bool, state: str) -> None:
    world = WorkerWorld.create(tmp_path)
    world.state(conversation_id="" if initial else "conv-test")
    world.worker.send("A", world.receipt)
    world.state("reviewing")
    assert isinstance(world.worker.wait(world.receipt), BlockedWait)
    bound = world.worker.current_receipt(world.receipt)
    world.state(state, conversation_id="")

    result = world.worker.wait(world.receipt)

    assert isinstance(result, FailedWait)
    assert result.error == "agy conversation changed since send"
    with pytest.raises(HandoffError, match="conversation changed since send"):
        world.worker.stop(world.receipt)
    assert world.worker.current_receipt(world.receipt) == bound
    with pytest.raises(HandoffError, match="handoff turn is pending"):
        world.worker.send("B", world.receipt)
    assert len(world.app.sent) == 1


@pytest.mark.parametrize("initial_pending", [0, 1])
def test_existing_wait_reuses_activity_after_queued_input_is_cleared(tmp_path: Path, initial_pending: int) -> None:
    world = WorkerWorld.create(tmp_path)
    world.state()
    world.worker.send("A", world.receipt)
    world.state("working", pending_input_count=initial_pending)
    world.clock.events = [
        lambda: world.state("idle", pending_input_count=1),
        lambda: world.state("idle", pending_input_count=0),
    ]

    result = world.worker.wait(world.receipt)

    assert isinstance(result, CompletedWait)
    assert result.report is None
    assert world.clock.pauses == 2


@pytest.mark.parametrize(
    "background",
    [
        {"subagents": [{"name": "reviewer", "status": "running"}]},
        {"subagents": [{"name": "reviewer"}]},
        {"task_count": 1},
    ],
)
def test_agy_stop_refuses_unconfirmed_background_work(tmp_path: Path, background: dict[str, Any]) -> None:
    world = WorkerWorld.create(tmp_path)
    world.state()
    world.worker.send("A", world.receipt)
    world.state("idle", **background)

    with pytest.raises(HandoffError, match="subagents/background tasks"):
        world.worker.stop(world.receipt)

    assert world.app.interrupts == 0
    assert not isinstance(world.worker.current_receipt(world.receipt), AgyResolvedReceipt)
    world.state("working", subagents=[{"name": "reviewer", "status": "completed"}], task_count=0)
    world.app.on_interrupt = lambda: world.state("idle", subagents=[{"status": "completed"}])
    assert world.worker.stop(world.receipt)["interrupted"] is True


@pytest.mark.parametrize("mode", ["NORMAL", "INSERT", "VISUAL", "VISUAL LINE"])
def test_agy_vim_delivery_refuses_before_reservation_or_typing(tmp_path: Path, mode: str) -> None:
    world = WorkerWorld.create(tmp_path)
    world.state(vim={"mode": mode})

    with pytest.raises(HandoffError, match="agy Vim mode"):
        world.worker.send("A", world.receipt)

    assert world.app.sent == []
    assert not world.receipt.exists()
    assert (world.worker.ref.messages_path / "msg-1.md").read_text() == "A"
    world.state()
    world.worker.send("A again", world.receipt)
    assert len(world.app.sent) == 1


def test_agy_vim_interruption_refuses_without_sending_editor_keys(tmp_path: Path) -> None:
    world = WorkerWorld.create(tmp_path)
    world.state()
    world.worker.send("A", world.receipt)
    world.state("working", vim={"mode": "NORMAL"})

    with pytest.raises(HandoffError, match="Vim mode prevents verified interruption"):
        world.worker.stop(world.receipt)

    assert world.app.interrupts == 0
    assert not isinstance(world.worker.current_receipt(world.receipt), AgyResolvedReceipt)


def test_initial_activity_can_settle_as_conversation_identity_appears(tmp_path: Path) -> None:
    world = WorkerWorld.create(tmp_path)
    world.state(conversation_id="")
    world.worker.send("A", world.receipt)
    world.state("working", conversation_id="")
    world.clock.events = [lambda: world.state("idle")]

    result = world.worker.wait(world.receipt)

    assert isinstance(result, CompletedWait)
    assert result.report is None
    assert world.clock.pauses == 1


class LaunchCommands(Commands):
    calls: list[tuple[str, str, dict[str, Any] | None]] = Field(default_factory=list)
    fail_at: Literal["move", "model"] | None = None

    @override
    def api(self, method: str, path: str, body: dict[str, Any] | None = None) -> Any:
        self.calls.append((method, path, body))
        if path == "/api/session" and method == "post":
            return {"data": {"id": "ses-worker"}}
        if method == "post" and path in ("/api/session/ses-worker/move", "/api/session/ses-worker/model"):
            if path.endswith(f"/{self.fail_at}"):
                raise HandoffError("preparation refused")
            return None
        raise AssertionError(f"unexpected {method} {path}")


@pytest.mark.parametrize("child", [False, True])
@pytest.mark.parametrize("raw_model", [None, "claude-agent/sonnet", "claude-agent/sonnet#low"])
def test_opencode_prepare_orders_effects_before_target_attachment(child: bool, raw_model: str | None) -> None:
    commands = LaunchCommands(environment={})
    target = ChildSession(parent_id="ses-parent") if child else MainSession()
    model = OpenCodeModel.from_cli(raw_model) if raw_model is not None else None
    launch = OpenCodeLaunch(commands=commands, target=target, model=model)
    created: list[str] = []

    prepared = launch.prepare(Path("/work/task"), "task", Path("/handoff/task.json"), created)

    expected_calls = [
        ("post", "/api/session", target.creation_payload("task")),
        ("post", "/api/session/ses-worker/move", {"directory": "/work/task"}),
    ]
    if model is not None:
        expected_calls.append(("post", "/api/session/ses-worker/model", {"model": model.to_ref()}))
    assert commands.calls == expected_calls
    assert created == ["OpenCode session ses-worker"]
    assert prepared.ref == OpenCodeWorkerRef(session_id="ses-worker")
    assert prepared.argv == target.attach_argv("ses-worker", model)


@pytest.mark.parametrize("child", [False, True])
@pytest.mark.parametrize("fail_at", ["move", "model"])
def test_opencode_prepare_failure_retains_created_session_evidence(
    child: bool, fail_at: Literal["move", "model"]
) -> None:
    commands = LaunchCommands(environment={}, fail_at=fail_at)
    launch = OpenCodeLaunch(
        commands=commands,
        target=ChildSession(parent_id="ses-parent") if child else MainSession(),
        model=OpenCodeModel.from_cli("claude-agent/sonnet#low"),
    )
    created: list[str] = []

    with pytest.raises(HandoffError, match="preparation refused"):
        launch.prepare(Path("/work/task"), "task", Path("/handoff/task.json"), created)

    assert created == ["OpenCode session ses-worker"]
    assert commands.calls[-1][1] == f"/api/session/ses-worker/{fail_at}"


def test_agy_runtime_remains_frozen_without_serializing_the_pane(tmp_path: Path) -> None:
    world = WorkerWorld.create(tmp_path)

    assert world.worker.app is world.app
    assert "app" not in world.worker.model_dump()
    with pytest.raises(ValidationError, match="frozen"):
        world.worker.__setattr__("home", tmp_path / "other")
    with pytest.raises(ValidationError, match="extra"):
        AgyWorker.model_validate({**dict(world.worker), "unknown": True})
