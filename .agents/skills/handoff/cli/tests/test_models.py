"""Domain parsing and turn watermarks, independent of app processes."""

import json
from pathlib import Path
from typing import Any

import pytest

from models import (
    AgyLiveSnapshot,
    AgyStartupSnapshot,
    AgyStatusSnapshot,
    AgyTranscript,
    AgyWorkerRef,
    ExternalWorker,
    Handle,
    HandoffError,
    NativeWorker,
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
