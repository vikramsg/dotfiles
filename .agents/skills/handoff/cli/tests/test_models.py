"""Domain parsing and turn watermarks, independent of app processes."""

import json
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest

from models import (
    AgyInitialReceipt,
    AgyLiveSnapshot,
    AgyMessage,
    AgyReceipt,
    AgyResolvedReceipt,
    AgyStartupSnapshot,
    AgyStatusSnapshot,
    AgyTranscript,
    AgyWorkerRef,
    CompletedWait,
    ExitedWait,
    ExternalWorker,
    FailedWait,
    Handle,
    HandoffError,
    NativeWorker,
    OpenCodeReceipt,
    OpenCodeResolvedReceipt,
    OpenCodeWorkerRef,
)


@pytest.mark.parametrize(
    "placement", [{"herdr": {"terminal": "t1", "space_id": "s1"}}, {"rex": {"window_id": "w1", "block_id": "b1"}}]
)
def test_legacy_handle_round_trip(placement: dict[str, Any]) -> None:
    raw = {
        "branch": "task",
        "worktree": "/work/task",
        "worker_session_id": "ses-worker",
        "coordinator_session_id": "ses-parent",
        **placement,
    }

    handle = Handle.from_json(raw)

    assert isinstance(handle.ownership, NativeWorker)
    assert handle.to_json() == raw


@pytest.mark.parametrize(
    "worker",
    [
        {"kind": "opencode", "session_id": "ses-worker"},
        AgyWorkerRef.for_handle(Path("/repo/.git/handoff/task.json")).to_json(),
    ],
)
def test_mixed_handle_round_trip(worker: dict[str, Any]) -> None:
    raw = {
        "branch": "task",
        "worktree": "/work/task",
        "coordinator": {"kind": "agy", "conversation_id": "conv-parent"},
        "worker": worker,
        "rex": {"window_id": "w1", "block_id": "b1"},
    }
    handle = Handle.from_json(raw)

    assert isinstance(handle.ownership, ExternalWorker)
    assert handle.to_json() == raw


def test_transcript_watermark_excludes_tool_prose_and_incomplete_rows() -> None:
    rows = [
        {"step_index": 1, "source": "MODEL", "type": "PLANNER_RESPONSE", "status": "DONE", "content": "report"},
        {
            "step_index": 2,
            "source": "MODEL",
            "type": "PLANNER_RESPONSE",
            "status": "DONE",
            "content": "tool",
            "tool_calls": [{"name": "read"}],
        },
        {"step_index": 3, "source": "MODEL", "type": "PLANNER_RESPONSE", "status": "RUNNING", "content": "partial"},
    ]
    transcript = AgyTranscript.from_text(Path("/log"), "\n".join(map(json.dumps, rows)) + '\n{"step_index":')

    assert transcript.watermark == 3
    assert transcript.report_after(-1) == "report"
    assert transcript.report_after(1) is None


def test_agy_state_rejects_unknown_state() -> None:
    with pytest.raises(HandoffError, match="unknown agent_state"):
        AgyLiveSnapshot.from_json({"conversation_id": "conv", "agent_state": "invented"}, Path("/home"))


def test_agy_defaults_omitted_confirmation_and_queue_fields() -> None:
    snapshot = AgyStatusSnapshot.from_json({"conversation_id": "conv", "agent_state": "idle"}, Path("/home"))

    assert isinstance(snapshot, AgyLiveSnapshot)
    assert snapshot.status() == "idle"
    assert snapshot.tool_confirmation_pending is False
    assert snapshot.pending_input_count == 0


@pytest.mark.parametrize("state", ["initializing", "authenticating", "idle"])
def test_agy_pre_conversation_startup_is_a_distinct_snapshot(state: str) -> None:
    snapshot = AgyStatusSnapshot.from_json({"conversation_id": "", "agent_state": state}, Path("/home"))

    assert isinstance(snapshot, AgyStartupSnapshot)
    assert snapshot.status() == ("idle" if state == "idle" else "booting")


@pytest.mark.parametrize(
    "row",
    [
        {"content": "no step"},
        {"step_index": True},
        {"step_index": 1, "source": "MODEL", "type": "PLANNER_RESPONSE", "status": "DONE", "content": ["bad"]},
    ],
)
def test_transcript_rejects_malformed_domain_values(row: dict[str, Any]) -> None:
    with pytest.raises(HandoffError):
        AgyTranscript.from_text(Path("/log"), json.dumps(row) + "\n")


@pytest.mark.parametrize("initial", [True, False])
@pytest.mark.parametrize("kind", ["completed", "failed", "exited"])
def test_resolved_receipt_round_trip_preserves_input_identity(initial: bool, kind: str) -> None:
    worker = AgyWorkerRef.for_handle(Path("/handoff/task.json"))
    message = AgyMessage(Path("/handoff/task-messages/msg-1.md"), UUID(int=1))
    turn = AgyInitialReceipt(message) if initial else AgyReceipt("conv-test", 4, message)
    evidence = {"status": "idle", **message.to_json()}
    result = {
        "completed": CompletedWait(worker, "Report", evidence),
        "failed": FailedWait(worker, "Interrupted", evidence),
        "exited": ExitedWait(worker, evidence),
    }[kind]
    receipt = AgyResolvedReceipt(turn, result)

    parsed = AgyResolvedReceipt.from_json(json.loads(json.dumps(receipt.to_json())))

    assert parsed == receipt
    assert parsed.turn.message.result_path == message.result_path


@pytest.mark.parametrize("kind", ["completed", "failed", "exited"])
def test_opencode_resolved_receipt_round_trip_preserves_input_identity(kind: str) -> None:
    worker = OpenCodeWorkerRef("ses-test")
    turn = OpenCodeReceipt("msg-test", 4, Path("/handoff/task.wait.results/result.json"))
    evidence = {"message_id": turn.message_id}
    result = {
        "completed": CompletedWait(worker, "Report", evidence),
        "failed": FailedWait(worker, "Interrupted", evidence),
        "exited": ExitedWait(worker, evidence),
    }[kind]
    receipt = OpenCodeResolvedReceipt(turn, result)

    parsed = OpenCodeResolvedReceipt.from_json(json.loads(json.dumps(receipt.to_json())))

    assert parsed == receipt


@pytest.mark.parametrize("child", [{"status": "running"}, {}, {"status": "completed"}])
def test_agy_idle_parent_is_not_idle_until_subagent_quiescence(child: dict[str, Any]) -> None:
    snapshot = AgyStatusSnapshot.from_json(
        {"conversation_id": "conv-test", "agent_state": "idle", "subagents": [child]}, Path("/home")
    )

    assert snapshot.status() == ("idle" if child.get("status") == "completed" else "running")


def test_agy_background_tasks_prevent_idle() -> None:
    snapshot = AgyStatusSnapshot.from_json(
        {"conversation_id": "conv-test", "agent_state": "idle", "task_count": 1}, Path("/home")
    )
    assert snapshot.status() == "running"


@pytest.mark.parametrize("mode", ["NORMAL", "INSERT", "VISUAL", "VISUAL LINE"])
def test_agy_parses_modal_editor_state(mode: str) -> None:
    snapshot = AgyStatusSnapshot.from_json(
        {"conversation_id": "conv-test", "agent_state": "idle", "vim": {"mode": mode}}, Path("/home")
    )
    assert snapshot.editor_mode == mode


@pytest.mark.parametrize("vim", [None, "NORMAL", {}, {"mode": "invented"}])
def test_agy_rejects_invalid_modal_editor_state(vim: object) -> None:
    with pytest.raises(HandoffError, match="supported editor mode"):
        AgyStatusSnapshot.from_json({"conversation_id": "conv-test", "agent_state": "idle", "vim": vim}, Path("/home"))
