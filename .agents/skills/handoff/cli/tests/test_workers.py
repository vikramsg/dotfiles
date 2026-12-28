"""Worker delivery and turn results through simulated service and pane effects."""

import json
from functools import partial
from pathlib import Path

import pytest
from fakes import Clock, Pane, SessionScript
from pydantic import TypeAdapter

from models import BranchName, HandoffError
from services import OpenCode
from workers import (
    AgyFiles,
    AgyInput,
    AgyWorker,
    ExternalOpenCode,
    NativeOpenCode,
    OpenCodeInput,
    Reply,
    Timing,
    Turn,
    TurnStore,
    Watches,
)


def test_native_watch_reports_only_changed_blocks_and_persistent_queues(
    native: NativeOpenCode,
    sessions: SessionScript,
    tmp_path: Path,
) -> None:
    # GIVEN
    branch = BranchName("task")
    sessions.sessions["child"] = {"id": "child", "parentID": "worker", "time": {}, "form": [{"id": "question"}]}

    # WHEN
    first = native.watch(tmp_path, tmp_path / "handoff.py", branch)
    second = native.watch(tmp_path, tmp_path / "handoff.py", branch)
    blocked = native.notify(branch)
    repeated = native.notify(branch)
    sessions.sessions["child"]["form"] = []
    sessions.sessions["worker"]["inbox"] = [{"id": "still-queued"}]
    seen = native.notify(branch)
    queued = native.notify(branch)
    repeated_queue = native.notify(branch)
    deleted = native.unwatch()

    # THEN
    assert first == second == {"automation_id": "watch"}
    assert [result["reported"] for result in (blocked, repeated, seen, queued, repeated_queue)] == [
        True,
        False,
        False,
        True,
        False,
    ]
    assert len(sessions.prompts) == 2 and all(sid == "coordinator" for sid, _ in sessions.prompts)
    assert deleted == ["watch"] and not sessions.automations


def test_native_retries_notification_if_post_fails(native: NativeOpenCode, sessions: SessionScript) -> None:
    # GIVEN
    sessions.sessions["worker"]["permission"] = [{"id": "question"}]
    sessions.failures.add("/api/session/coordinator/prompt")

    # WHEN
    with pytest.raises(HandoffError):
        native.notify(BranchName("task"))
    sessions.failures.clear()
    sent = native.notify(BranchName("task"))

    # THEN
    assert sent == {"status": "blocked", "reported": True}
    assert len(sessions.prompts) == 1


def test_answer_finds_nested_requests_but_refuses_unrelated_or_wrong_kind(
    native: NativeOpenCode,
    sessions: SessionScript,
) -> None:
    # GIVEN
    sessions.sessions.update(
        child={"id": "child", "time": {}, "parentID": "worker", "permission": [{"id": "allow"}]},
        nested={"id": "nested", "parentID": "child", "form": [{"id": "a/b#c"}]},
        stranger={"id": "stranger", "form": [{"id": "other"}]},
    )

    # WHEN
    diagnostic = native.diagnostic()
    with pytest.raises(HandoffError):
        native.answer("other", Reply(decision="submit", message=None))
    with pytest.raises(HandoffError):
        native.answer("allow", Reply(decision="cancel", message=None))
    result = native.answer("a/b#c", Reply(decision="submit", message=None, answer={"choice": "A"}))
    allowed = native.answer("allow", Reply(decision="once", message=None))

    # THEN
    assert diagnostic["status"] == "blocked" and diagnostic["screen"] == [str(n) for n in range(10, 50)]
    assert result == {"session_id": "nested", "request_id": "a/b#c", "kind": "form", "reply": "submit"}
    assert sessions.sessions["nested"]["reply"]["payload"] == {"answer": {"choice": "A"}}
    assert sessions.sessions["nested"]["reply"]["path"].endswith("/a%2Fb%23c/reply")
    assert allowed["kind"] == "permission"
    assert "reply" not in sessions.sessions["stranger"]


def test_native_stop_interrupts_without_closing_the_pane(
    native: NativeOpenCode, pane: Pane, sessions: SessionScript
) -> None:
    # GIVEN
    sessions.active.add("worker")

    # WHEN
    stopped = native.stop()

    # THEN
    assert stopped and pane.live and "worker" not in sessions.active
    assert sessions.prompts[-1][0] == "worker"


def test_external_wait_requires_quiescence_and_persists_result(
    external: ExternalOpenCode,
    sessions: SessionScript,
    clock: Clock,
) -> None:
    # GIVEN
    message = external.send("brief")
    sessions.sessions["child"] = {"id": "child", "parentID": "worker", "time": {"busy": 1}}
    sessions.active.add("child")
    sessions.complete("worker", "intermediate")
    with pytest.raises(HandoffError):
        external.send("overlap")
    clock.events.extend(
        [
            partial(sessions.complete, "child", "child report"),
            partial(sessions.sessions["worker"].update, time={"idle": 4}),
        ]
    )

    # WHEN
    result = external.wait()
    stopped = external.stop()
    repeated = external.wait()

    # THEN
    assert result == repeated and result["kind"] == "completed"
    assert result["message_id"] == message["message_id"] and result["report"] == "intermediate"
    assert stopped is False and clock.elapsed == 1
    assert sessions.prompts == [("worker", "brief")]


def test_external_stop_cancels_queued_turn_and_allows_followup(
    external: ExternalOpenCode, sessions: SessionScript
) -> None:
    # GIVEN
    sent = external.send("queued")

    # WHEN
    external.stop()
    result = external.wait()
    next_turn = external.send("next")

    # THEN
    assert result["kind"] == "failed" and result["message_id"] == sent["message_id"]
    assert sessions.sessions["worker"]["inbox"] == [{"id": next_turn["message_id"]}]


def test_external_stop_preserves_completion_during_cancel(external: ExternalOpenCode, sessions: SessionScript) -> None:
    # GIVEN
    sent = external.send("queued brief")
    sessions.on_cancel = partial(sessions.complete, text="finished before cancellation")

    # WHEN
    stopped = external.stop()
    result = external.wait()

    # THEN
    assert not stopped
    assert result["kind"] == "completed" and result["message_id"] == sent["message_id"]
    assert result["report"] == "finished before cancellation"


def test_external_wait_reports_child_block_then_worker_exit(
    external: ExternalOpenCode, sessions: SessionScript
) -> None:
    # GIVEN
    sent = external.send("queued")
    sessions.sessions["child"] = {"id": "child", "parentID": "worker", "time": {}, "form": [{"id": "question"}]}

    # WHEN
    blocked = external.wait()
    del sessions.sessions["worker"]
    exited = external.wait()

    # THEN
    assert blocked["kind"] == "blocked" and exited["kind"] == "exited"
    assert blocked["message_id"] == exited["message_id"] == sent["message_id"]


def test_external_wait_stays_with_its_input_when_a_followup_replaces_it(
    external: ExternalOpenCode,
    sessions: SessionScript,
    clock: Clock,
) -> None:
    # GIVEN
    started = external.send("first")
    # Another waiter observes completion and a subsequent command submits the follow-up.
    clock.events = [partial(ExternalRace(external, sessions).complete_and_send, "next")]

    # WHEN
    result = external.wait()

    # THEN
    assert result["kind"] == "failed" and result["message_id"] == started["message_id"]
    assert sessions.prompts[-1] == ("worker", "next")


def test_agy_binds_the_first_conversation_and_refuses_a_switch(
    agy: AgyWorker,
    agy_state: dict[str, object],
    pane: Pane,
) -> None:
    # GIVEN
    agy_state["conversation_id"] = ""
    agy.files.state.write_text(json.dumps(agy_state))
    sent = agy.send("first")
    assert "conversation_id" not in sent
    agy.files.state.write_text(json.dumps({**agy_state, "agent_state": "reviewing", "conversation_id": "bound"}))

    # WHEN
    blocked = agy.wait()
    agy.files.state.write_text(json.dumps({**agy_state, "agent_state": "error", "conversation_id": "other"}))
    changed = agy.wait()
    with pytest.raises(HandoffError):
        agy.stop()
    agy.files.state.write_text(json.dumps({**agy_state, "conversation_id": "bound"}))
    complete = agy.wait()

    # THEN
    assert blocked["kind"] == "blocked" and changed["kind"] == "failed"
    assert complete["kind"] == "completed" and complete["report"] is None
    assert {result["handoff_message_id"] for result in (blocked, changed, complete)} == {sent["handoff_message_id"]}
    assert pane.interrupts == 0


def test_agy_ignores_stale_idle_and_tool_prose_at_the_transcript_fallback(
    agy: AgyWorker,
    agy_state: dict[str, object],
    clock: Clock,
) -> None:
    # GIVEN
    log = agy.home / ".gemini/antigravity-cli/brain/conv/.system_generated/logs/transcript.jsonl"
    log.parent.mkdir(parents=True)
    report = {"source": "MODEL", "type": "PLANNER_RESPONSE", "status": "DONE"}
    previous = json.dumps({**report, "step_index": 1, "content": "old report"})
    log.write_text(previous + "\n")
    agy.files.state.write_text(json.dumps({**agy_state, "transcript_path": "/nonexistent/old-path.jsonl"}))
    sent = agy.send("brief")
    fresh = json.dumps({**report, "step_index": 2, "content": "fresh report"})
    tool = json.dumps({**report, "step_index": 3, "content": "tool prose", "tool_calls": ["tool"]})
    clock.events = [partial(log.write_text, "\n".join([previous, fresh, tool, '{"partial":']))]

    # WHEN
    result = agy.wait()
    diagnostic = agy.diagnostic()

    # THEN
    assert clock.elapsed == 1 and result["report"] == diagnostic["report"] == "fresh report"
    assert result["handoff_message_id"] == sent["handoff_message_id"]
    assert result["transcript_path"] == str(log)


@pytest.mark.parametrize(
    "unsafe",
    [
        {"subagents": [{"name": "unverified"}]},
        {"task_count": 1},
        {"pending_input_count": 1},
        {"vim": {"mode": "INSERT"}},
    ],
)
def test_agy_stop_refuses_unsafe_interruption(
    agy: AgyWorker,
    agy_state: dict[str, object],
    pane: Pane,
    unsafe: dict[str, object],
) -> None:
    # GIVEN
    agy.send("brief")
    agy.files.state.write_text(json.dumps({**agy_state, "agent_state": "working", **unsafe}))

    # WHEN
    with pytest.raises(HandoffError):
        agy.stop()

    # THEN
    assert pane.interrupts == 0 and pane.live


def test_agy_stop_checks_for_background_work_appearing_after_ctrl_c(
    agy: AgyWorker,
    agy_state: dict[str, object],
    pane: Pane,
) -> None:
    # GIVEN
    agy.send("brief")
    agy.files.state.write_text(json.dumps({**agy_state, "agent_state": "working"}))
    pane.on_interrupt = partial(agy.files.state.write_text, json.dumps({**agy_state, "task_count": 1}))

    # WHEN
    with pytest.raises(HandoffError):
        agy.stop()
    with pytest.raises(HandoffError):
        agy.send("second")

    # THEN
    assert pane.interrupts == 1 and len(pane.sent) == 1


def test_agy_confirmed_stop_settles_wait(agy: AgyWorker, agy_state: dict[str, object], pane: Pane) -> None:
    # GIVEN
    sent = agy.send("brief")
    agy.files.state.write_text(json.dumps({**agy_state, "agent_state": "working"}))
    pane.on_interrupt = partial(agy.files.state.write_text, json.dumps(agy_state))

    # WHEN
    stopped = agy.stop()
    result = agy.wait()

    # THEN
    assert stopped and result["kind"] == "failed" and pane.interrupts == 1
    assert result["handoff_message_id"] == sent["handoff_message_id"]


def test_agy_uncertain_enter_keeps_brief_and_refuses_retry(agy: AgyWorker, pane: Pane) -> None:
    # GIVEN
    pane.on_send = partial(RefusingKeys().send)

    # WHEN
    with pytest.raises(HandoffError):
        agy.send("first")
    pane.on_send = None
    with pytest.raises(HandoffError):
        agy.send("retry")

    # THEN
    assert [path.read_text() for path in sorted(agy.files.messages.glob("*.md"))] == ["first", "retry"]
    assert len(pane.sent) == 1


def test_agy_failed_ctrl_c_allows_later_completion(
    agy: AgyWorker,
    agy_state: dict[str, object],
    pane: Pane,
    clock: Clock,
) -> None:
    # GIVEN
    agy.send("brief")
    agy.files.state.write_text(json.dumps({**agy_state, "agent_state": "working"}))
    pane.on_interrupt = RefusingKeys().send
    clock.events = [partial(agy.files.state.write_text, json.dumps(agy_state))]

    # WHEN
    with pytest.raises(HandoffError):
        agy.stop()
    result = agy.wait()

    # THEN
    assert result["kind"] == "completed" and result["report"] is None


def test_agy_first_send_waits_for_boot_and_requires_default_editor(
    agy: AgyWorker,
    agy_state: dict[str, object],
    pane: Pane,
    clock: Clock,
) -> None:
    # GIVEN
    agy.files.state.unlink()
    vim = json.dumps({**agy_state, "vim": {"mode": "NORMAL"}})
    clock.events = [partial(agy.files.state.write_text, vim)]

    # WHEN
    with pytest.raises(HandoffError):
        agy.send("do not type")
    agy.files.state.write_text(json.dumps(agy_state))
    sent = agy.send("now")

    # THEN
    assert clock.elapsed == 1 and pane.sent == [f"Read and follow {sent['message_path']}"]


@pytest.fixture
def pane() -> Pane:
    return Pane()


@pytest.fixture
def native(api: OpenCode, pane: Pane, timing: Timing, tmp_path: Path) -> NativeOpenCode:
    return NativeOpenCode(pane, timing, api, "worker", "coordinator", Watches(api, tmp_path / "task.json"))


@pytest.fixture
def external(api: OpenCode, pane: Pane, timing: Timing, tmp_path: Path) -> ExternalOpenCode:
    adapter = TypeAdapter[Turn[OpenCodeInput]](Turn[OpenCodeInput])
    return ExternalOpenCode(pane, timing, api, "worker", TurnStore(tmp_path / "turn.json", adapter))


@pytest.fixture
def agy_state() -> dict[str, object]:
    return {"agent_state": "idle", "conversation_id": "conv"}


@pytest.fixture
def agy(tmp_path: Path, pane: Pane, timing: Timing, agy_state: dict[str, object]) -> AgyWorker:
    files = AgyFiles(tmp_path)
    files.state.write_text(json.dumps(agy_state))
    adapter = TypeAdapter[Turn[AgyInput]](Turn[AgyInput])
    return AgyWorker(pane, timing, tmp_path, files, TurnStore(tmp_path / "turn.json", adapter))


class ExternalRace:
    def __init__(self, worker: ExternalOpenCode, sessions: SessionScript) -> None:
        self.worker, self.sessions = worker, sessions

    def complete_and_send(self, text: str) -> None:
        self.sessions.complete("worker", "previous result")
        self.worker.stop()
        self.worker.send(text)


class RefusingKeys:
    def send(self) -> None:
        raise HandoffError("key delivery did not complete")
