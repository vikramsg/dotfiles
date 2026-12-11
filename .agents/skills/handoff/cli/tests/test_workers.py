"""Boot, transcript and turn transitions with explicit app and clock dependencies."""

import json
import subprocess
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from fake_services import Clock, FakeAgy, FakeOpenCode, FakePane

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
    MainSession,
    OpenCodeModel,
    OpenCodeWorkerRef,
)
from workers import AgyLaunch, AgyWorker, OpenCodeLaunch, OpenCodeWorker, WaitTiming, write_receipt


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


@pytest.mark.parametrize("failure", ["timeout", "exit", "blocked"])
def test_agy_first_send_reports_boot_timeout_or_exit(tmp_path: Path, failure: str) -> None:
    world = WorkerWorld.create(tmp_path)
    if failure == "exit":
        world.app.state = ExitedPane(evidence={"code": 1})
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
    [{"agent_state": "working"}, {"agent_state": "idle", "pending_input_count": 1}],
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


@pytest.mark.parametrize(
    ("appearing", "refusal"),
    [
        ({"pending_input_count": 1}, "clear them in its pane"),
        ({"subagents": [{"status": "running"}]}, "subagents/background tasks"),
    ],
)
def test_agy_interrupt_refuses_work_appearing_while_settling(
    tmp_path: Path, appearing: dict[str, Any], refusal: str
) -> None:
    world = WorkerWorld.create(tmp_path)
    world.state("working")
    world.app.on_interrupt = lambda: world.state("idle", **appearing)

    with pytest.raises(HandoffError, match=refusal):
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


@pytest.fixture
def opencode() -> FakeOpenCode:
    return FakeOpenCode(calls=[], sessions={"ses-test": {"id": "ses-test", "time": {"idle": 0}}})


@pytest.fixture
def opencode_worker(opencode: FakeOpenCode, clock: Clock) -> OpenCodeWorker:
    return OpenCodeWorker(
        opencode=opencode,
        ref=OpenCodeWorkerRef(session_id="ses-test"),
        timing=WaitTiming(pause=clock.pause, now=clock.now),
    )


def test_opencode_old_wait_is_pinned_through_stop_and_immediate_followup(
    tmp_path: Path, opencode: FakeOpenCode, opencode_worker: OpenCodeWorker, clock: Clock
) -> None:
    receipt = tmp_path / "task.wait.json"
    first = opencode_worker.send("A", receipt)
    later = []

    def stop_and_complete_followup() -> None:
        opencode_worker.stop(receipt)
        later.append(opencode_worker.send("B", receipt))
        opencode.complete("ses-test", "B report")

    clock.events = [stop_and_complete_followup]
    old = opencode_worker.wait(receipt)
    new = opencode_worker.wait(receipt)

    assert isinstance(old, FailedWait)
    assert old.evidence["message_id"] == first["message_id"]
    assert isinstance(new, CompletedWait)
    assert new.report == "B report"
    assert new.evidence["message_id"] == later[0]["message_id"]
    assert len(opencode.prompts) == 2


def test_external_opencode_refuses_overlap_and_repeats_its_completed_result(
    tmp_path: Path, opencode: FakeOpenCode, opencode_worker: OpenCodeWorker
) -> None:
    receipt = tmp_path / "task.wait.json"
    opencode_worker.send("A", receipt)
    pointer = receipt.read_text()
    with pytest.raises(HandoffError, match="previous OpenCode handoff turn is pending"):
        opencode_worker.send("B", receipt)
    assert receipt.read_text() == pointer
    assert len(opencode.prompts) == 1
    opencode.complete("ses-test", "A report")
    first = opencode_worker.wait(receipt)
    opencode.complete("ses-test", "Unrelated later report")
    assert opencode_worker.wait(receipt) == first


def test_external_opencode_stop_cancels_undelivered_input(
    tmp_path: Path, opencode: FakeOpenCode, opencode_worker: OpenCodeWorker
) -> None:
    receipt = tmp_path / "task.wait.json"
    opencode_worker.send("A", receipt)
    opencode.sessions["ses-test"]["running"] = False

    opencode_worker.stop(receipt)

    assert opencode.sessions["ses-test"]["inbox"] == []
    assert isinstance(opencode_worker.wait(receipt), FailedWait)


@pytest.mark.parametrize("completion", ["before_stop", "during_interrupt"])
def test_opencode_stop_preserves_success_completed_before_interruption(
    tmp_path: Path, opencode: FakeOpenCode, opencode_worker: OpenCodeWorker, completion: str
) -> None:
    receipt = tmp_path / "task.wait.json"
    opencode_worker.send("A", receipt)
    if completion == "before_stop":
        opencode.complete("ses-test", "A report")
    else:

        def finish_instead(session_id: str) -> bool:
            opencode.complete(session_id, "A report")
            return False

        opencode.on_interrupt = finish_instead

    assert opencode_worker.stop(receipt)["interrupted"] is False
    result = opencode_worker.wait(receipt)

    assert isinstance(result, CompletedWait)
    assert result.report == "A report"


def test_opencode_wait_keeps_intermediate_reply_pending_through_subagent_continuation(
    tmp_path: Path, opencode: FakeOpenCode, opencode_worker: OpenCodeWorker, clock: Clock
) -> None:
    receipt = tmp_path / "task.wait.json"
    opencode_worker.send("A", receipt)
    opencode.complete("ses-test", "Intermediate reply")
    child = {"id": "ses-child", "parentID": "ses-test", "time": {"idle": 0}, "running": True, "inbox": []}
    opencode.sessions["ses-child"] = child
    worker = opencode.sessions["ses-test"]
    clock.events = [
        lambda: child.update(running=False, inbox=[{"id": "queued-child-work"}]),
        lambda: child.update(running=False, inbox=[], time={"idle": 5}),
        lambda: worker.update(inbox=[{"id": "child-report"}]),
        lambda: worker.update(running=True, inbox=[], time={"busy": 10, "idle": 2}),
        lambda: opencode.complete("ses-test", "Final reply after review"),
    ]

    result = opencode_worker.wait(receipt)

    assert isinstance(result, CompletedWait)
    assert result.report == "Final reply after review"
    assert clock.pauses == 5


def test_opencode_wait_returns_a_subagents_question_without_waiting(
    tmp_path: Path, opencode: FakeOpenCode, opencode_worker: OpenCodeWorker, clock: Clock
) -> None:
    opencode.sessions["ses-child"] = {
        "id": "ses-child",
        "parentID": "ses-test",
        "time": {},
        "running": True,
        "permission": [{"id": "per_1"}],
    }

    result = opencode_worker.wait(tmp_path / "task.wait.json")

    assert isinstance(result, BlockedWait)
    assert "per_1" in json.dumps(result.evidence)
    assert clock.pauses == 0


@pytest.mark.parametrize(("session", "result"), [({"outcome": "failed"}, FailedWait), (None, ExitedWait)])
def test_opencode_wait_returns_a_failed_or_missing_session(
    tmp_path: Path,
    opencode: FakeOpenCode,
    opencode_worker: OpenCodeWorker,
    session: dict[str, Any] | None,
    result: type,
) -> None:
    if session is None:
        del opencode.sessions["ses-test"]
    else:
        opencode.sessions["ses-test"].update(session)

    assert isinstance(opencode_worker.wait(tmp_path / "task.wait.json"), result)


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
@pytest.mark.parametrize("state", ["idle", "working"])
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


def test_existing_wait_reuses_activity_after_queued_input_is_cleared(tmp_path: Path) -> None:
    world = WorkerWorld.create(tmp_path)
    world.state()
    world.worker.send("A", world.receipt)
    world.state("working", pending_input_count=1)
    world.clock.events = [
        lambda: world.state("idle", pending_input_count=1),
        lambda: world.state("idle", pending_input_count=0),
    ]

    result = world.worker.wait(world.receipt)

    assert isinstance(result, CompletedWait)
    assert result.report is None
    assert world.clock.pauses == 2


def test_agy_stop_refuses_unconfirmed_background_work(tmp_path: Path) -> None:
    world = WorkerWorld.create(tmp_path)
    world.state()
    world.worker.send("A", world.receipt)
    world.state("idle", subagents=[{"name": "reviewer"}])

    with pytest.raises(HandoffError, match="subagents/background tasks"):
        world.worker.stop(world.receipt)

    assert world.app.interrupts == 0
    assert not isinstance(world.worker.current_receipt(world.receipt), AgyResolvedReceipt)
    world.state("working", subagents=[{"name": "reviewer", "status": "completed"}], task_count=0)
    world.app.on_interrupt = lambda: world.state("idle", subagents=[{"status": "completed"}])
    assert world.worker.stop(world.receipt)["interrupted"] is True


def test_agy_vim_delivery_refuses_before_reservation_or_typing(tmp_path: Path) -> None:
    world = WorkerWorld.create(tmp_path)
    world.state(vim={"mode": "NORMAL"})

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


def test_wait_agy_resolves_its_conversations_error_as_failed(tmp_path: Path) -> None:
    world = WorkerWorld.create(tmp_path)
    world.state()
    world.worker.send("A", world.receipt)
    world.state("error")

    result = world.worker.wait(world.receipt)

    assert isinstance(result, FailedWait)
    assert isinstance(world.worker.current_receipt(world.receipt), AgyResolvedReceipt)


@pytest.mark.parametrize("raw_model", [None, "claude-agent/sonnet#low"])
def test_opencode_prepare_orders_effects_before_target_attachment(raw_model: str | None) -> None:
    opencode = FakeOpenCode(calls=[])
    target = ChildSession(parent_id="ses-parent")
    model = OpenCodeModel.from_cli(raw_model) if raw_model is not None else None
    created: list[str] = []

    prepared = OpenCodeLaunch(opencode=opencode, target=target, model=model).prepare(
        Path("/work/task"), "task", Path("/handoff/task.json"), created
    )

    expected_calls: list[tuple[Any, ...]] = [
        ("opencode", "create_session", target.creation_payload("task")),
        ("opencode", "move_session", "ses_1", Path("/work/task")),
    ]
    if model is not None:
        expected_calls.append(("opencode", "select_model", "ses_1", model.to_ref()))
    assert opencode.calls == expected_calls
    assert created == ["OpenCode session ses_1"]
    assert prepared.ref == OpenCodeWorkerRef(session_id="ses_1")
    assert prepared.argv == target.attach_argv("ses_1", model)


@pytest.mark.parametrize("failing", ["move_session", "select_model"])
def test_opencode_prepare_failure_retains_created_session_evidence(failing: str) -> None:
    opencode = FakeOpenCode(calls=[], failures={failing: "preparation refused"})
    launch = OpenCodeLaunch(
        opencode=opencode, target=MainSession(), model=OpenCodeModel.from_cli("claude-agent/sonnet#low")
    )
    created: list[str] = []

    with pytest.raises(HandoffError, match="preparation refused"):
        launch.prepare(Path("/work/task"), "task", Path("/handoff/task.json"), created)

    assert created == ["OpenCode session ses_1"]
    assert opencode.calls[-1][1] == failing


def test_opencode_launch_reads_the_models_again_when_the_first_read_lacks_the_model() -> None:
    offered = [{"providerID": "claude-agent", "id": "sonnet", "variants": [{"id": "low"}]}]
    opencode = FakeOpenCode(calls=[], offered=offered, model_reads=[[]])

    launch = OpenCodeLaunch.validated(opencode, MainSession(), "claude-agent/sonnet#low")

    assert launch.model == OpenCodeModel.from_cli("claude-agent/sonnet#low")
    assert opencode.calls == [("opencode", "models"), ("opencode", "models")]


@pytest.fixture
def agy_settings(tmp_path: Path) -> Path:
    path = tmp_path / ".gemini/antigravity-cli/settings.json"
    path.parent.mkdir(parents=True)
    return path


def test_agy_overlay_without_an_enabled_delegate_trusts_the_worktree_and_mirrors_silently(
    tmp_path: Path, agy_settings: Path
) -> None:
    original = json.dumps(
        {"privateAccount": {"token": "private"}, "statusLine": {"enabled": False, "command": "exit 8"}}
    )
    agy_settings.write_text(original)

    prepared = AgyLaunch.validated(FakeAgy(calls=[]), tmp_path, None).prepare(
        tmp_path / "worktree", "task", tmp_path / "handoff/task.json", []
    )

    ref = AgyWorkerRef.for_handle(tmp_path / "handoff/task.json")
    overlay = json.loads(ref.settings_path.read_text())
    assert set(overlay) == {"trustedWorkspaces", "statusLine"}
    assert overlay["trustedWorkspaces"] == [str(tmp_path / "worktree")]
    assert overlay["statusLine"]["stack_with_default"] is True
    assert prepared.argv == ["agy", "--mode", "auto", "--settings", str(ref.settings_path)]
    mirrored = subprocess.run(
        [ref.statusline_path], input='{"agent_state":"idle"}\n', text=True, capture_output=True, check=True
    )
    assert mirrored.stdout == ""
    assert json.loads(ref.state_path.read_text()) == {"agent_state": "idle"}
    assert agy_settings.read_text() == original


def test_agy_statusline_publishes_the_state_before_running_the_delegate(tmp_path: Path, agy_settings: Path) -> None:
    ref = AgyWorkerRef.for_handle(tmp_path / "handoff/task.json")
    script = tmp_path / "delegate with spaces.sh"
    script.write_text(f"#!/bin/sh\ntest -s '{ref.state_path}' || exit 8\ncat\n")
    agy_settings.write_text(json.dumps({"statusLine": {"command": f"/bin/sh '{script}'"}}))
    AgyLaunch.validated(FakeAgy(calls=[]), tmp_path, None).prepare(tmp_path, "task", tmp_path / "handoff/task.json", [])
    payload = '{"conversation_id":"conv-test","arbitrary":"$value`code`"}\n\n'

    result = subprocess.run(
        ["/bin/sh", ref.statusline_path], input=payload, env={"PATH": "/usr/bin:/bin"}, text=True, capture_output=True
    )

    assert result.stdout == payload
    assert ref.state_path.read_text() == payload
    assert json.loads(ref.settings_path.read_text())["statusLine"]["stack_with_default"] is False
    assert [path.name for path in ref.state_path.parent.iterdir() if path.name.startswith(ref.state_path.name)] == [
        ref.state_path.name
    ]


def test_failing_statusline_delegate_does_not_fail_state_publication(tmp_path: Path, agy_settings: Path) -> None:
    ref = AgyWorkerRef.for_handle(tmp_path / "handoff/task.json")
    agy_settings.write_text(json.dumps({"statusLine": {"command": "printf rendered; exit 1"}}))
    AgyLaunch.validated(FakeAgy(calls=[]), tmp_path, None).prepare(tmp_path, "task", tmp_path / "handoff/task.json", [])

    result = subprocess.run(
        ["/bin/sh", ref.statusline_path], input='{"agent_state":"working"}', text=True, capture_output=True
    )

    assert (result.returncode, result.stdout) == (0, "rendered")
    assert ref.state_path.read_text() == '{"agent_state":"working"}'


@pytest.mark.parametrize("settings", ["{", "[]", '{"statusLine":{"command":["sh"]}}'])
def test_invalid_agy_settings_refuse_and_stay_unchanged(tmp_path: Path, agy_settings: Path, settings: str) -> None:
    agy_settings.write_text(settings)

    with pytest.raises(HandoffError, match=str(agy_settings)):
        AgyLaunch.validated(FakeAgy(calls=[]), tmp_path, None)

    assert agy_settings.read_text() == settings
