"""Domain parsing and turn watermarks, independent of app processes."""

import json
from datetime import date
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest

from models import (
    AgyCoordinator,
    AgyInitialReceipt,
    AgyLiveSnapshot,
    AgyMessage,
    AgyModel,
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
    FormSubmit,
    Handle,
    HandoffError,
    HandoffFiles,
    MainSession,
    NativeWorker,
    OpenCodeCoordinator,
    OpenCodeModel,
    OpenCodeReceipt,
    OpenCodeResolvedReceipt,
    OpenCodeSnapshot,
    OpenCodeWorkerRef,
    SessionState,
    TrackerBoard,
    TrackerEntry,
    TrackerInvalid,
    TrackerIssue,
    TrackerUnset,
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


@pytest.mark.parametrize("state", ["initializing", "idle"])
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


@pytest.mark.parametrize(("initial", "kind"), [(True, "completed"), (False, "exited")])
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


def test_opencode_resolved_receipt_round_trip_preserves_input_identity() -> None:
    worker = OpenCodeWorkerRef(session_id="ses-test")
    turn = OpenCodeReceipt(message_id="msg-test", idle=4, result_path=Path("/handoff/task.wait.results/result.json"))
    result = FailedWait(worker=worker, error="Interrupted", evidence={"message_id": turn.message_id})
    receipt = OpenCodeResolvedReceipt(turn=turn, result=result)

    parsed = OpenCodeResolvedReceipt.from_json(json.loads(json.dumps(receipt.to_json())))

    assert parsed == receipt


def test_agy_parses_modal_editor_state() -> None:
    snapshot = AgyStatusSnapshot.from_json(
        {"conversation_id": "conv-test", "agent_state": "idle", "vim": {"mode": "VISUAL LINE"}}, Path("/home")
    )
    assert snapshot.editor_mode == "VISUAL LINE"


@pytest.mark.parametrize("vim", ["NORMAL", {"mode": "invented"}])
def test_agy_rejects_invalid_modal_editor_state(vim: object) -> None:
    with pytest.raises(HandoffError, match="supported editor mode"):
        AgyStatusSnapshot.from_json({"conversation_id": "conv-test", "agent_state": "idle", "vim": vim}, Path("/home"))


@pytest.mark.parametrize(
    ("coordinator_kind", "raw_model"),
    [("opencode", None), ("opencode", "claude-agent/sonnet#low"), ("agy", "claude-agent/sonnet#low")],
)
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
            "opencode-native",
            "mini",
            "--session",
            "ses-worker",
            *(["--model", raw_model] if raw_model is not None else []),
        ]
    else:
        assert isinstance(target, MainSession)
        assert target.creation_payload("task") == {"title": "task"}
        assert target.attach_argv("ses-worker", model) == ["opencode-native", "--session", "ses-worker"]


@pytest.mark.parametrize(
    ("branch", "recipe", "pr", "issue", "problem"),
    [
        ("task", "continue-pr", None, None, "continue-pr needs a PR"),
        ("task", "research-issue", 4, None, "research-issue has no PR"),
        ("a|b", "new-change", None, None, "branch"),
    ],
)
def test_tracker_entry_refuses_states_that_cannot_occur_or_cannot_render(
    branch: str, recipe: Any, pr: int | None, issue: int | None, problem: str
) -> None:
    with pytest.raises(HandoffError, match=problem):
        TrackerEntry.started(branch, recipe, pr, issue, None, date(2026, 12, 7))


@pytest.mark.parametrize("branch", ["feature/task", "ümlaut"])
def test_tracker_entry_accepts_git_branch_names_that_render_safely(branch: str) -> None:
    assert TrackerEntry.started(branch, "new-change", None, None, None, date(2026, 12, 7)).branch == branch


@pytest.mark.parametrize(
    ("branch", "recipe", "pr", "issue", "stage"),
    [
        ("task", "new-change", None, None, None),
        ("feature/task", "continue-pr", 7, 3, "in-review"),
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
        "| `task` | new-change |  |  | shipping | 2026-12-07 |",
    ],
)
def test_tracker_row_refuses_rows_it_did_not_write(line: str) -> None:
    with pytest.raises(HandoffError):
        TrackerEntry.from_row(line)


@pytest.mark.parametrize(
    ("recipe", "pr", "stage"),
    [
        ("new-change", None, "design"),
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
        "{end}\n{header}\n{separator}\n{start}",
        "{start}\n| Branch | PR |\n{end}",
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
        ({}, b"{not json", "invalid {file}: "),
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


@pytest.mark.parametrize(
    ("payload", "status"),
    [
        ({"agent_state": "reviewing"}, "blocked"),
        ({"agent_state": "working", "subagents": [{"tool_confirmation_pending": True}]}, "blocked"),
        ({"agent_state": "idle", "pending_input_count": 1}, "queued"),
        ({"agent_state": "idle", "subagents": [{}]}, "running"),
        ({"agent_state": "idle", "subagents": [{"status": "completed"}]}, "idle"),
        ({"agent_state": "error"}, "failed"),
        ({"agent_state": "tool_use"}, "running"),
    ],
)
def test_agy_status(payload: dict[str, Any], status: str) -> None:
    assert AgyStatusSnapshot.from_json({"conversation_id": "conv-test", **payload}, Path("/home")).status() == status


@pytest.mark.parametrize(
    ("fields", "status"),
    [
        ({"running": True, "forms": [{"id": "frm_1"}]}, "blocked"),
        ({"running": True}, "running"),
        ({"inbox": ["msg_1"]}, "queued"),
        ({"outcome": "interrupted"}, "interrupted"),
        ({"outcome": "succeeded"}, "idle"),
    ],
)
def test_opencode_session_status(fields: dict[str, Any], status: str) -> None:
    state = SessionState.model_validate(
        {
            "session_id": "ses_1",
            "title": "",
            "running": False,
            "outcome": None,
            "time": {},
            "permissions": [],
            "forms": [],
            "inbox": [],
            **fields,
        }
    )

    assert state.status() == status


def test_opencode_session_refuses_an_unknown_outcome() -> None:
    with pytest.raises(HandoffError, match="exploded"):
        SessionState.from_api({"id": "ses_1", "time": {}, "outcome": "exploded"}, {}, [], [], [])


@pytest.mark.parametrize(
    ("time", "completed"),
    [({"busy": 5, "idle": 10}, True), ({"busy": 5, "idle": 1}, False), ({"busy": 12, "idle": 10}, False)],
)
def test_opencode_turn_completes_only_once_idle_after_the_send_and_after_its_last_busy(
    time: dict[str, int], completed: bool
) -> None:
    state = SessionState.from_api({"id": "ses_1", "time": time, "outcome": "succeeded"}, {}, [], [], [])

    assert (state.completed_outcome_since(1) == "succeeded") is completed


@pytest.mark.parametrize(
    ("inboxes", "reports"),
    [
        ([["msg_1"], ["msg_1"]], 1),
        ([["msg_1"], ["msg_1"], ["msg_1"]], 1),
        ([["msg_1"], ["msg_1", "msg_2"]], 0),
    ],
)
def test_watch_reports_a_queue_once_it_held_since_the_last_run(inboxes: list[list[str]], reports: int) -> None:
    previous, messages = None, []
    for inbox in inboxes:
        worker = SessionState.from_api({"id": "ses_1", "time": {}}, {}, [], [], [{"id": i} for i in inbox])
        step = OpenCodeSnapshot(worker=worker, subagents=[]).watch_step("task", previous)
        previous = step.keep
        messages += [step.message] if step.message is not None else []

    assert len(messages) == reports


@pytest.mark.parametrize("requested", ["claude-sonnet-5-5", "Claude"])
def test_agy_model_must_be_an_exact_id_from_the_inventory(requested: str) -> None:
    with pytest.raises(HandoffError, match="exact ID"):
        AgyModel.from_inventory(requested, "claude-sonnet-5-5-high  Claude Sonnet\n")


@pytest.mark.parametrize(
    ("variables", "flag", "backend"),
    [({"HC_TERMINAL_ID": "t1", "TERM_PROGRAM": "rex", "REX_BLOCK": "block:9"}, "rex", "rex"), ({}, "herdr", "herdr")],
)
def test_backend_flag_overrides_detection(variables: dict[str, str], flag: Any, backend: str) -> None:
    env = Environment.from_values(Path("/c"), Path("/c/.git"), Path("/h"), Path("/cli"), variables)

    assert env.backend(flag) == backend


@pytest.mark.parametrize("variables", [{"HC_TERMINAL_ID": "t1", "TERM_PROGRAM": "rex", "REX_BLOCK": "block:9"}, {}])
def test_backend_detection_refuses_both_or_neither(variables: dict[str, str]) -> None:
    env = Environment.from_values(Path("/c"), Path("/c/.git"), Path("/h"), Path("/cli"), variables)

    with pytest.raises(HandoffError, match="pass --backend"):
        env.backend(None)


@pytest.mark.parametrize(
    "other", ["task.agy-settings", "task.agy-state", "task.wait", "task.wait.results/other", "task-messages/msg-1"]
)
def test_a_workers_own_files_never_take_another_branchs_handle_path(other: str) -> None:
    env = Environment.from_values(Path("/c"), Path("/c/.git"), Path("/h"), Path("/cli"), {})
    handle = env.handle_path("task")
    ref = AgyWorkerRef.for_handle(handle)
    files = HandoffFiles(handle_path=handle)
    owned = [ref.settings_path, ref.state_path, ref.statusline_path, ref.messages_path, files.receipt_path]
    owned.append(files.receipt_path.with_suffix(".results"))

    assert all(env.handle_path(other) != path and not env.handle_path(other).is_relative_to(path) for path in owned)


@pytest.mark.parametrize("text", ["", "not json", '["a"]', '"a"'])
def test_a_form_answer_must_be_a_json_object(text: str) -> None:
    with pytest.raises(HandoffError, match="form answer on stdin"):
        FormSubmit.from_text(text)
