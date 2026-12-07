"""Domain parsing and turn watermarks, independent of app processes."""

import json
from datetime import date
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from pydantic import TypeAdapter, ValidationError

from models import (
    AgyCoordinator,
    AgyInitialReceipt,
    AgyLiveSnapshot,
    AgyMessage,
    AgyReceipt,
    AgyResolvedReceipt,
    AgyStartupSnapshot,
    AgyStatusSnapshot,
    AgyTranscript,
    AgyWorkerRef,
    ChildSession,
    CompletedWait,
    Environment,
    ExitedWait,
    ExternalWorker,
    FailedWait,
    Handle,
    HandoffError,
    MainSession,
    NativeWorker,
    OpenCodeCoordinator,
    OpenCodeModel,
    OpenCodeReceipt,
    OpenCodeResolvedReceipt,
    OpenCodeSessionTarget,
    OpenCodeWorkerRef,
    TrackerBoard,
    TrackerEntry,
    TrackerInvalid,
    TrackerIssue,
    TrackerUnset,
    WorkerRef,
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
    message = AgyMessage(path=Path("/handoff/task-messages/msg-1.md"), id=UUID(int=1))
    turn = (
        AgyInitialReceipt(message=message)
        if initial
        else AgyReceipt(conversation_id="conv-test", step_index=4, message=message)
    )
    evidence = {"status": "idle", **message.to_json()}
    result = {
        "completed": CompletedWait(worker=worker, report="Report", evidence=evidence),
        "failed": FailedWait(worker=worker, error="Interrupted", evidence=evidence),
        "exited": ExitedWait(worker=worker, evidence=evidence),
    }[kind]
    receipt = AgyResolvedReceipt(turn=turn, result=result)

    parsed = AgyResolvedReceipt.from_json(json.loads(json.dumps(receipt.to_json())))

    assert parsed == receipt
    assert parsed.turn.message.result_path == message.result_path


@pytest.mark.parametrize("kind", ["completed", "failed", "exited"])
def test_opencode_resolved_receipt_round_trip_preserves_input_identity(kind: str) -> None:
    worker = OpenCodeWorkerRef(session_id="ses-test")
    turn = OpenCodeReceipt(message_id="msg-test", idle=4, result_path=Path("/handoff/task.wait.results/result.json"))
    evidence = {"message_id": turn.message_id}
    result = {
        "completed": CompletedWait(worker=worker, report="Report", evidence=evidence),
        "failed": FailedWait(worker=worker, error="Interrupted", evidence=evidence),
        "exited": ExitedWait(worker=worker, evidence=evidence),
    }[kind]
    receipt = OpenCodeResolvedReceipt(turn=turn, result=result)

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


@pytest.mark.parametrize("coordinator_kind", ["opencode", "agy"])
@pytest.mark.parametrize("raw_model", [None, "claude-agent/sonnet", "claude-agent/sonnet#low"])
def test_coordinator_target_couples_parentage_and_attachment(coordinator_kind: str, raw_model: str | None) -> None:
    coordinator = (
        OpenCodeCoordinator(backend="herdr", session_id="ses-parent")
        if coordinator_kind == "opencode"
        else AgyCoordinator(backend="herdr", conversation_id="conv-parent")
    )
    model = OpenCodeModel.from_cli(raw_model) if raw_model is not None else None

    target = coordinator.opencode_target()

    if coordinator_kind == "opencode":
        assert isinstance(target, ChildSession)
        assert target.creation_payload("task") == {"title": "task", "parentID": "ses-parent"}
        assert target.attach_argv("ses-worker", model) == [
            "opencode",
            "mini",
            "--session",
            "ses-worker",
            *(["--model", raw_model] if raw_model is not None else []),
        ]
    else:
        assert isinstance(target, MainSession)
        assert target.creation_payload("task") == {"title": "task"}
        assert target.attach_argv("ses-worker", model) == ["opencode", "--session", "ses-worker"]


@pytest.mark.parametrize(
    "raw",
    [
        {"kind": "child"},
        {"kind": "main", "parent_id": "ses-parent"},
        {"kind": "invalid"},
    ],
)
def test_session_target_rejects_impossible_states(raw: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        TypeAdapter(OpenCodeSessionTarget).validate_python(raw)


@pytest.mark.parametrize("kind", ["child", "main"])
def test_session_target_round_trip(kind: str) -> None:
    raw = {"kind": kind, **({"parent_id": "ses-parent"} if kind == "child" else {})}
    adapter = TypeAdapter(OpenCodeSessionTarget)
    target = adapter.validate_python(raw)

    assert adapter.validate_json(target.model_dump_json()) == target


def test_identity_is_frozen_and_evidence_copy_preserves_the_result() -> None:
    worker = OpenCodeWorkerRef(session_id="ses-worker")
    result = CompletedWait(worker=worker, report="Report", evidence={"status": "idle"})

    with pytest.raises(ValidationError, match="frozen"):
        worker.__setattr__("session_id", "ses-other")
    copied = result.model_copy(update={"evidence": {**result.evidence, "message_id": "msg-1"}})

    assert copied.worker == worker
    assert copied.kind == result.kind == "completed"
    assert copied.report == result.report
    assert result.evidence == {"status": "idle"}
    assert copied.evidence == {"status": "idle", "message_id": "msg-1"}


def test_tagged_worker_validation_rejects_invalid_kind_and_native_ownership() -> None:
    with pytest.raises(ValidationError):
        TypeAdapter(WorkerRef).validate_python({"kind": "invalid", "session_id": "ses-worker"})
    with pytest.raises(ValidationError):
        NativeWorker.model_validate(
            {
                "coordinator": AgyCoordinator(backend="herdr", conversation_id="conv-parent"),
                "worker": OpenCodeWorkerRef(session_id="ses-worker"),
            }
        )
    with pytest.raises(ValidationError):
        OpenCodeWorkerRef.model_validate({"kind": "agy", "session_id": "ses-worker"})


@pytest.mark.parametrize(
    ("branch", "recipe", "pr", "issue", "problem"),
    [
        ("task", "continue-pr", None, None, "continue-pr needs a PR"),
        ("task", "research-pr", None, None, "research-pr needs a PR"),
        ("task", "research-issue", 4, None, "research-issue has no PR"),
        ("task", "new-change", 0, None, "pr"),
        ("task", "new-change", None, -2, "issue"),
        ("a|b", "new-change", None, None, "branch"),
        ("a`b", "new-change", None, None, "branch"),
        ("a b", "new-change", None, None, "branch"),
        ("a\nb", "new-change", None, None, "branch"),
        ("<b>", "new-change", None, None, "branch"),
        ("", "new-change", None, None, "branch"),
    ],
)
def test_tracker_entry_refuses_states_that_cannot_occur_or_cannot_render(
    branch: str, recipe: Any, pr: int | None, issue: int | None, problem: str
) -> None:
    with pytest.raises(HandoffError, match=problem):
        TrackerEntry.started(branch, recipe, pr, issue, None, date(2026, 12, 7))


def test_tracker_entry_has_no_field_for_machine_details() -> None:
    row = {"branch": "task", "recipe": "new-change", "pr": None, "issue": None, "stage": "design"}

    with pytest.raises(ValidationError, match="worktree"):
        TrackerEntry.model_validate({**row, "updated": date(2026, 12, 7), "worktree": "/home/me/task"})


@pytest.mark.parametrize("branch", ["feature/task", "fix-#12", "user.name+x", "ümlaut"])
def test_tracker_entry_accepts_git_branch_names_that_render_safely(branch: str) -> None:
    assert TrackerEntry.started(branch, "new-change", None, None, None, date(2026, 12, 7)).branch == branch


@pytest.mark.parametrize(
    ("branch", "recipe", "pr", "issue", "stage"),
    [
        ("task", "new-change", None, None, None),
        ("feature/task", "continue-pr", 7, 3, "in-review"),
        ("research-x", "research-issue", None, 12, None),
    ],
)
def test_tracker_row_round_trip(branch: str, recipe: Any, pr: int | None, issue: int | None, stage: Any) -> None:
    entry = TrackerEntry.started(branch, recipe, pr, issue, stage, date(2026, 12, 7))

    assert TrackerEntry.from_row(entry.to_row()) == entry


@pytest.mark.parametrize(
    "line",
    [
        "| `task` | new-change |  | design | 2026-12-07 |",
        "| task | new-change |  |  | design | 2026-12-07 |",
        "| `task` | new-change | 7 |  | design | 2026-12-07 |",
        "| `task` | new-change |  |  | shipping | 2026-12-07 |",
        "| `task` | new-change |  |  | design | yesterday |",
    ],
)
def test_tracker_row_refuses_rows_it_did_not_write(line: str) -> None:
    with pytest.raises(HandoffError):
        TrackerEntry.from_row(line)


@pytest.mark.parametrize(
    ("recipe", "pr", "stage"),
    [
        ("new-change", None, "design"),
        ("continue-pr", 7, "design"),
        ("research-issue", None, "research"),
        ("research-pr", 7, "research"),
    ],
)
def test_started_entry_begins_in_the_recipes_stage(recipe: Any, pr: int | None, stage: str) -> None:
    assert TrackerEntry.started("task", recipe, pr, None, None, date(2026, 12, 7)).stage == stage


def test_started_entry_takes_an_explicit_stage_and_a_pr_for_a_new_change() -> None:
    entry = TrackerEntry.started("task", "new-change", 42, None, "in-review", date(2026, 12, 7))

    assert (entry.pr, entry.stage) == (42, "in-review")


def test_updated_entry_keeps_unset_fields_and_revalidates() -> None:
    entry = TrackerEntry.started("task", "new-change", None, 3, None, date(2026, 12, 7))

    updated = entry.updated_with(None, 42, None, "in-review", date(2026, 12, 9))

    assert updated == TrackerEntry.started("task", "new-change", 42, 3, "in-review", date(2026, 12, 9))
    with pytest.raises(HandoffError, match="research-issue has no PR"):
        updated.updated_with("research-issue", None, None, None, date(2026, 12, 9))


@pytest.mark.parametrize(("pr", "issue"), [(0, None), (None, 0)])
def test_updated_entry_refuses_a_zero_reference(pr: int | None, issue: int | None) -> None:
    entry = TrackerEntry.started("task", "new-change", 4, 3, None, date(2026, 12, 7))

    with pytest.raises(HandoffError, match="greater than 0"):
        entry.updated_with(None, pr, issue, None, date(2026, 12, 9))


def test_board_without_markers_appends_the_table_after_the_issue_text() -> None:
    entry = TrackerEntry.started("task", "new-change", None, None, None, date(2026, 12, 7))

    body = TrackerBoard.from_issue_body("Active handoffs.\n\n").upsert(entry).render()

    assert body.startswith(f"Active handoffs.\n\n{TrackerBoard.START}\n")
    assert TrackerBoard.from_issue_body(body).entries == (entry,)


def test_board_keeps_text_around_the_markers_byte_for_byte() -> None:
    old = TrackerEntry.started("old", "new-change", None, None, None, date(2026, 12, 7))
    new = TrackerEntry.started("new", "new-change", None, None, None, date(2026, 12, 7))
    before = "Intro\r\nwith CRLF\r\n\r\n"
    after = "\r\n\r\n## Notes\r\n- keep me\r\n"
    body = before + TrackerBoard(before="", entries=(old,), after="").render() + after

    rendered = TrackerBoard.from_issue_body(body).upsert(new).render()

    assert rendered.startswith(before + TrackerBoard.START)
    assert rendered.endswith(TrackerBoard.END + after)
    assert TrackerBoard.from_issue_body(rendered).entries == (old, new)


def test_board_without_entries_round_trips() -> None:
    entry = TrackerEntry.started("task", "new-change", None, None, None, date(2026, 12, 7))

    board = TrackerBoard.from_issue_body("Intro").upsert(entry).remove("task")

    assert board.entries == ()
    assert TrackerBoard.from_issue_body(board.render()) == board


def test_board_upsert_replaces_in_place_and_remove_drops_only_that_branch() -> None:
    a, b, c, d = (TrackerEntry.started(branch, "new-change", None, None, None, date(2026, 12, 7)) for branch in "abcd")
    blocked = TrackerEntry.started("b", "new-change", None, None, "blocked", date(2026, 12, 8))
    board = TrackerBoard(before="", entries=(a, b, c), after="")

    replaced = board.upsert(blocked)

    assert replaced.entries == (a, blocked, c)
    assert replaced.upsert(d).entries == (a, blocked, c, d)
    assert replaced.remove("b").entries == (a, c)
    assert replaced.entry_for("b") == blocked
    assert replaced.entry_for("z") is None


@pytest.mark.parametrize(
    "inner",
    [
        "{start}\n{header}\n{separator}",
        "{header}\n{separator}\n{end}",
        "{end}\n{header}\n{separator}\n{start}",
        "{start}\n{start}\n{header}\n{separator}\n{end}",
        "{start}\n| Branch | PR |\n{end}",
        "{start}\n{header}\n{separator}\n| oops |\n{end}",
        "{start}\n{header}\n{separator}\n{row}\n{row}\n{end}",
    ],
)
def test_board_refuses_a_body_it_would_overwrite_wrongly(inner: str) -> None:
    row = TrackerEntry.started("task", "new-change", None, None, None, date(2026, 12, 7)).to_row()
    body = inner.format(
        start=TrackerBoard.START,
        end=TrackerBoard.END,
        header=TrackerBoard.HEADER,
        separator=TrackerBoard.SEPARATOR,
        row=row,
    )

    with pytest.raises(HandoffError):
        TrackerBoard.from_issue_body(body)


@pytest.mark.parametrize(
    ("variables", "content", "tracker"),
    [
        ({}, None, TrackerUnset()),
        ({}, b'{"issue": 5}', TrackerIssue(issue=5)),
        ({"HANDOFF_TRACKER_ISSUE": "9"}, b'{"issue": 5}', TrackerIssue(issue=9)),
        ({"HANDOFF_TRACKER_ISSUE": "9"}, b"\xff\xfe", TrackerIssue(issue=9)),
        ({"HANDOFF_TRACKER_ISSUE": "9"}, "directory", TrackerIssue(issue=9)),
        ({"HANDOFF_TRACKER_ISSUE": ""}, b'{"issue": 5}', TrackerIssue(issue=5)),
    ],
)
def test_environment_reads_the_tracking_issue(
    tmp_path: Path, variables: dict[str, str], content: bytes | str | None, tracker: Any
) -> None:
    tracker_file = tmp_path / "tracker.json"
    if content == "directory":
        tracker_file.mkdir()
    elif isinstance(content, bytes):
        tracker_file.write_bytes(content)

    env = Environment.from_values(Path("/c"), Path("/c/.git"), Path("/h"), Path("/cli"), variables, tracker_file)

    assert env.tracker == tracker


@pytest.mark.parametrize(
    ("variables", "content", "error"),
    [
        ({"HANDOFF_TRACKER_ISSUE": "abc"}, None, "invalid HANDOFF_TRACKER_ISSUE: "),
        ({"HANDOFF_TRACKER_ISSUE": "0"}, None, "invalid HANDOFF_TRACKER_ISSUE: "),
        ({}, b"{not json", "invalid {file}: "),
        ({}, b"\xff\xfe", "invalid {file}: "),
        ({}, b'{"issue": 5, "repo": "x"}', "invalid {file}: "),
        ({}, b"{}", "invalid {file}: "),
        ({}, "directory", "cannot read {file}: "),
    ],
)
def test_environment_keeps_an_unusable_tracking_setting_without_raising(
    tmp_path: Path, variables: dict[str, str], content: bytes | str | None, error: str
) -> None:
    tracker_file = tmp_path / "tracker.json"
    if content == "directory":
        tracker_file.mkdir()
    elif isinstance(content, bytes):
        tracker_file.write_bytes(content)

    env = Environment.from_values(Path("/c"), Path("/c/.git"), Path("/h"), Path("/cli"), variables, tracker_file)

    assert isinstance(env.tracker, TrackerInvalid)
    assert env.tracker.error.startswith(error.format(file=tracker_file))
