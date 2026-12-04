"""Behaviour tests of handoff.py, run as a subprocess against real git repositories and fake services.

The fake `hc`, `opencode`, `gh` and `rex` in `fakes/` come first on `PATH`; each keeps its state as JSON in the
world's state directory, so a test sets up a scenario by writing that JSON and checks effects by reading it.
"""

import json
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest


def test_check_refuses_when_both_backends_detected(world: World) -> None:
    result = world.run("check", env={"TERM_PROGRAM": "rex", "REX_BLOCK": "block:9"})

    assert result.returncode == 1
    assert "pass --backend" in result.stderr


def test_check_refuses_when_no_backend_detected(world: World) -> None:
    result = world.run("check", env={"HC_TERMINAL_ID": ""})

    assert result.returncode == 1
    assert "neither" in result.stderr


def test_check_uses_backend_flag_over_environment(world: World) -> None:
    result = world.run("check", "--backend", "rex", env={"TERM_PROGRAM": "rex", "REX_BLOCK": "block:9"})

    assert json.loads(result.stdout)["backend"] == "rex"


def test_check_refuses_without_a_coordinator_session(world: World) -> None:
    result = world.run("check", env={"OPENCODE_SESSION_ID": ""})

    assert result.returncode == 1
    assert "OPENCODE_SESSION_ID" in result.stderr


def test_check_refuses_a_coordinator_session_the_service_does_not_have(world: World) -> None:
    result = world.run("check", env={"OPENCODE_SESSION_ID": "ses_gone"})

    assert result.returncode == 1
    assert "ses_gone is not a session" in result.stderr


def test_open_new_branch_starts_from_fetched_origin_default_without_upstream(world: World) -> None:
    newer = world.push_commit_to_origin_main()

    world.run_ok("open", "task")

    assert world.git("rev-parse", "refs/heads/task") == newer
    assert world.git_status("rev-parse", "--abbrev-ref", "task@{upstream}") != 0


def test_open_puts_worktree_in_herdr_folder_on_branch_and_shows_one_terminal_space(world: World) -> None:
    opened = world.run_ok("open", "feature/task")

    worktree = Path(opened["worktree"])
    assert worktree == world.root / ".herdr/worktrees/checkout/feature-task"
    assert world.git("-C", str(worktree), "symbolic-ref", "HEAD") == "refs/heads/feature/task"
    session = world.state("opencode")["sessions"][opened["worker_session_id"]]
    assert session["location"] == {"directory": str(worktree)}
    assert session["parentID"] == opened["coordinator_session_id"] == "ses_coordinator"
    terminal = world.state("hc")["terminals"][opened["terminal"]]
    assert "--no-parent" in terminal["options"]
    assert terminal["cwd"] == str(worktree)
    [space] = world.state("hc")["document"]["value"]["spaces"]
    assert space["folder"] == str(worktree)
    assert space["id"] == opened["space_id"]
    assert _terminals(space["tabs"][0]["root"]) == [opened["terminal"]]


def test_open_refuses_an_existing_worktree_folder_before_creating_anything(world: World) -> None:
    (world.worktree_parent / "task").mkdir(parents=True)

    result = world.run("open", "task")

    assert result.returncode == 1
    assert f"{world.worktree_parent / 'task'} already exists" in result.stderr
    assert world.git_status("show-ref", "--verify", "--quiet", "refs/heads/task") != 0


def test_open_retries_a_herdr_document_write_that_lost_to_the_app(world: World) -> None:
    world.write_state("hc", {**world.state("hc"), "doc_set_conflicts": 1})

    opened = world.run_ok("open", "task")

    [space] = world.state("hc")["document"]["value"]["spaces"]
    assert space["id"] == opened["space_id"]


def test_open_refuses_fork_pr(world: World) -> None:
    world.push_branch_to_origin("task")
    world.write_state("gh", {"prs": {"7": world.pr("task", cross_repository=True)}})

    result = world.run("open", "--pr", "7")

    assert result.returncode == 1
    assert "fork" in result.stderr
    assert world.git_status("show-ref", "--verify", "--quiet", "refs/heads/task") != 0


def test_open_refuses_local_branch_that_drifted_from_pr_head(world: World) -> None:
    head = world.push_branch_to_origin("task")
    world.write_state("gh", {"prs": {"7": world.pr("task")}})
    world.git("branch", "task", head)
    world.commit_on("task")

    result = world.run("open", "--pr", "7")

    assert result.returncode == 1
    assert "ask which to use" in result.stderr
    assert list(world.state("opencode")["sessions"]) == ["ses_coordinator"]
    assert not world.worktree_parent.exists()


def test_open_refuses_when_origin_differs_from_pr_head(world: World) -> None:
    world.push_branch_to_origin("task")
    world.write_state("gh", {"prs": {"7": {**world.pr("task"), "headRefOid": "0" * 40}}})

    result = world.run("open", "--pr", "7")

    assert result.returncode == 1
    assert "the PR's head is" in result.stderr


def test_open_pr_tracks_the_pr_head(world: World) -> None:
    head = world.push_branch_to_origin("task")
    world.write_state("gh", {"prs": {"7": world.pr("task")}})

    opened = world.run_ok("open", "--pr", "7")

    assert opened["branch"] == "task"
    assert world.git("-C", opened["worktree"], "rev-parse", "HEAD") == head
    assert world.git("rev-parse", "--abbrev-ref", "task@{upstream}") == "origin/task"


def test_failed_move_keeps_child_but_starts_no_terminal_and_saves_no_handle(world: World) -> None:
    # GIVEN
    world.write_state("opencode", {**world.state("opencode"), "move_error": "move refused"})

    # WHEN
    result = world.run("open", "task")

    # THEN
    assert result.returncode == 1
    assert "move refused" in result.stderr
    [child_id] = [sid for sid in world.state("opencode")["sessions"] if sid != "ses_coordinator"]
    assert f"OpenCode session {child_id}" in result.stderr
    assert "branch task" in result.stderr
    child = world.state("opencode")["sessions"][child_id]
    assert child["parentID"] == "ses_coordinator"
    assert list(world.state("hc")["terminals"]) == ["t1"]
    assert not (world.common_dir / "handoff/task.json").exists()
    assert (world.worktree_parent / "task").exists()


def test_open_creates_a_missing_herdr_app_document_with_the_workers_space(world: World) -> None:
    world.write_state("hc", {**world.state("hc"), "document": {"value": None, "version": 0}})

    opened = world.run_ok("open", "task")

    [space] = world.state("hc")["document"]["value"]["spaces"]
    assert space["id"] == opened["space_id"]


def test_open_fails_on_a_herdr_app_document_it_does_not_know_and_lists_the_terminal(world: World) -> None:
    world.write_state("hc", {**world.state("hc"), "document": {"value": {"panes": []}, "version": 1}})

    result = world.run("open", "task")

    assert result.returncode == 1
    assert "shape this CLI does not know" in result.stderr
    assert world.state("hc")["document"]["value"] == {"panes": []}
    [terminal] = [t for t in world.state("hc")["terminals"] if t != "t1"]
    assert f"Herdr terminal {terminal}" in result.stderr


def test_open_rex_opens_one_tab_in_the_blocks_session(world: World) -> None:
    opened = world.run_ok("open", "task", env=world.rex_env())

    [window] = world.state("rex")["windows"].values()
    assert window["blocks"] == [opened["block_id"]]
    assert window["args"][:2] == ["-s", "session:1"]
    assert "--focus=false" in window["args"]


@pytest.mark.parametrize("backend", ["herdr", "rex"])
@pytest.mark.parametrize("model", [None, "claude-agent/sonnet", "claude-agent/sonnet#low"])
def test_open_moves_and_selects_model_before_attaching_mini(world: World, backend: str, model: str | None) -> None:
    # GIVEN
    model_args = ["--model", model] if model is not None else []
    env = {"TERM_PROGRAM": "rex", "REX_BLOCK": "block:0"} if backend == "rex" else {}

    # WHEN
    opened = world.run_ok("open", "task", "--backend", backend, *model_args, env=env)

    # THEN
    calls = world.calls()
    create = next(call for call in calls if call[:4] == ["opencode", "api", "post", "/api/session"])
    assert json.loads(create[5]) == {"title": "task", "parentID": "ses_coordinator"}
    move = next(call for call in calls if call[3:4] == [f"/api/session/{opened['worker_session_id']}/move"])
    attach = next(call for call in calls if call[:2] == ["hc", "run"] or call[:3] == ["rex", "window", "new"])
    assert calls.index(create) < calls.index(move) < calls.index(attach)
    assert json.loads(move[5]) == {"directory": opened["worktree"]}
    model_calls = [call for call in calls if call[3:4] == [f"/api/session/{opened['worker_session_id']}/model"]]
    if model is None:
        assert model_calls == []
        assert "--model" not in attach
    else:
        [model_call] = model_calls
        assert calls.index(move) < calls.index(model_call) < calls.index(attach)
        expected = {"providerID": "claude-agent", "id": "sonnet"}
        if "#" in model:
            expected["variant"] = "low"
        assert json.loads(model_call[5]) == {"model": expected}
        assert attach[-2:] == ["--model", model]
    assert attach[attach.index("--") + 2 :][:3] == ["mini", "--session", opened["worker_session_id"]]


@pytest.mark.parametrize("model", ["claude-agent/sonet", "claude-agent/sonnet#lowest"])
def test_open_refuses_a_model_opencode_does_not_offer_before_creating_anything(world: World, model: str) -> None:
    result = world.run("open", "task", "--model", model)

    assert result.returncode == 1
    assert world.git_status("show-ref", "--verify", "--quiet", "refs/heads/task") != 0
    assert list(world.state("opencode")["sessions"]) == ["ses_coordinator"]
    assert not world.worktree_parent.exists()


def test_open_reads_the_models_again_when_the_first_read_lacks_the_model(world: World) -> None:
    world.write_state("opencode", {**world.state("opencode"), "model_reads": [[]]})

    opened = world.run_ok("open", "task", "--model", "claude-agent/sonnet#low")

    reads = [call for call in world.calls() if call[2:4] == ["get", "/api/model"]]
    assert len(reads) == 2
    assert world.state("opencode")["sessions"][opened["worker_session_id"]]["model"]["variant"] == "low"


def test_open_names_the_variants_of_a_model_with_an_unknown_variant(world: World) -> None:
    result = world.run("open", "task", "--model", "claude-agent/sonnet#lowest")

    assert "['low', 'high']" in result.stderr


def test_send_posts_stdin_as_steer_prompt(world: World) -> None:
    opened = world.run_ok("open", "task")

    world.run_ok("send", "task", stdin="Brief with `code` and $VAR\n")

    [prompt] = world.state("opencode")["prompts"]
    assert prompt["session"] == opened["worker_session_id"]
    assert prompt["body"] == {"text": "Brief with `code` and $VAR\n", "delivery": "steer"}


@pytest.mark.parametrize(
    ("session", "status"),
    [
        ({}, "idle"),
        ({"inbox": [{"id": "msg_1"}]}, "queued"),
        ({"outcome": "failed"}, "failed"),
        ({"running": True, "permission": [{"id": "per_1"}]}, "blocked"),
    ],
)
def test_diagnose_reports_status(world: World, session: dict[str, Any], status: str) -> None:
    opened = world.run_ok("open", "task")
    world.update_session(opened["worker_session_id"], session)

    diagnosed = world.run_ok("diagnose", "task")

    assert diagnosed["status"] == status
    assert diagnosed["terminal_live"] is True


def test_diagnose_shows_a_subagents_pending_question(world: World) -> None:
    opened = world.run_ok("open", "task")
    world.add_subagent(opened["worker_session_id"], "ses_reviewer", {"form": [{"id": "frm_1", "title": "Which?"}]})

    diagnosed = world.run_ok("diagnose", "task")

    assert diagnosed["status"] == "blocked"
    [subagent] = diagnosed["subagents"]
    assert subagent["session_id"] == "ses_reviewer"
    assert subagent["forms"] == [{"id": "frm_1", "title": "Which?"}]


def test_watch_reports_only_blocked_changes_and_queued_that_held(world: World) -> None:
    # GIVEN
    opened = world.run_ok("open", "task")
    world.run_ok("watch", "task")

    # WHEN
    for session in (
        {"running": True},
        {"running": False, "outcome": "succeeded"},
        {"outcome": "failed"},
        {"outcome": "interrupted"},
        {"inbox": [{"id": "msg_1"}]},
        {"inbox": [{"id": "msg_1"}]},
        {"running": True, "inbox": [{"id": "msg_1"}]},
        {"running": False, "inbox": [{"id": "msg_2"}]},
        {"running": True, "inbox": [], "permission": [{"id": "per_1"}]},
        {"permission": [{"id": "per_1"}]},
        {"permission": [{"id": "per_2"}]},
        {"permission": [], "form": [{"id": "frm_1"}]},
        {"form": []},
        {"form": [{"id": "frm_1"}]},
    ):
        world.update_session(opened["worker_session_id"], session)
        world.run_watch()

    # THEN
    blocked = "HANDOFF task watch: the worker waits for an answer. `diagnose task` shows what it asks."
    queued = (
        "HANDOFF task watch: the worker is queued: messages have waited in its inbox since the last check and it is "
        "not running."
    )
    assert world.prompt_texts() == [queued, blocked, blocked, blocked, blocked]
    assert {prompt["session"] for prompt in world.state("opencode")["prompts"]} == {"ses_coordinator"}


@pytest.mark.parametrize(
    ("inboxes", "reports"),
    [
        ([["msg_1"]], 0),
        ([["msg_1"], [], ["msg_1"]], 0),
        ([["msg_1"], ["msg_1"]], 1),
        ([["msg_1"], ["msg_1"], ["msg_1"]], 1),
        ([["msg_1"], ["msg_1", "msg_2"]], 0),
        ([["msg_1"], ["msg_1", "msg_2"], ["msg_1", "msg_2"]], 1),
        ([["msg_1"], ["msg_1"], ["msg_2"], ["msg_2"]], 2),
    ],
)
def test_watch_reports_queued_only_when_the_same_inbox_was_queued_at_the_last_run(
    world: World, inboxes: list[list[str]], reports: int
) -> None:
    opened = world.run_ok("open", "task")
    world.run_ok("watch", "task")

    for inbox in inboxes:
        world.update_session(opened["worker_session_id"], {"inbox": [{"id": i} for i in inbox]})
        world.run_watch()

    assert len(world.prompt_texts()) == reports


def test_watch_reports_a_blocked_subagent_of_an_idle_worker(world: World) -> None:
    opened = world.run_ok("open", "task")
    world.run_ok("watch", "task")
    world.add_subagent(opened["worker_session_id"], "ses_reviewer", {"permission": [{"id": "per_1"}]})

    world.run_watch()
    world.run_watch()

    [text] = world.prompt_texts()
    assert "its subagent ses_reviewer (reviewer)" in text


def test_watch_skips_a_subagent_deleted_between_list_and_read(world: World) -> None:
    opened = world.run_ok("open", "task")
    world.run_ok("watch", "task")
    world.add_subagent(opened["worker_session_id"], "ses_reviewer", {"vanish_on_read": True})

    world.run_watch()

    assert len(world.state("opencode")["automations"]) == 1
    assert world.state("opencode").get("prompts") is None


def test_watch_retries_a_message_that_failed_to_post(world: World) -> None:
    opened = world.run_ok("open", "task")
    world.update_session(opened["worker_session_id"], {"inbox": [{"id": "msg_1"}]})
    world.run_ok("watch", "task")
    world.run_watch()
    opencode = world.state("opencode")
    coordinator = opencode["sessions"].pop("ses_coordinator")
    world.write_state("opencode", opencode)

    failed = world.run_watch(check=False)
    opencode = world.state("opencode")
    opencode["sessions"]["ses_coordinator"] = coordinator
    world.write_state("opencode", opencode)
    world.run_watch()

    assert failed.returncode == 1
    [text] = world.prompt_texts()
    assert "the worker is queued" in text


def test_watch_twice_keeps_one_automation(world: World) -> None:
    world.run_ok("open", "task")

    first = world.run_ok("watch", "task")
    second = world.run_ok("watch", "task")

    assert list(world.state("opencode")["automations"]) == [first["automation_id"]]
    assert second == first
    [automation] = world.state("opencode")["automations"].values()
    assert automation["sessionID"] == "ses_coordinator"
    assert automation["action"]["type"] == "shell"


@pytest.mark.parametrize("command", ["unwatch", "stop", "remove"])
def test_unwatch_stop_and_remove_delete_the_watch(world: World, command: str) -> None:
    world.run_ok("open", "task")
    world.run_ok("watch", "task")

    world.run_ok(command, "task")

    assert world.state("opencode")["automations"] == {}


def test_unwatch_twice_is_harmless(world: World) -> None:
    world.run_ok("open", "task")
    world.run_ok("watch", "task")

    world.run_ok("unwatch", "task")
    second = world.run_ok("unwatch", "task")

    assert second["deleted_watches"] == []


def test_watch_deletes_itself_when_the_handle_is_gone(world: World) -> None:
    world.run_ok("open", "task")
    world.run_ok("watch", "task")
    (world.common_dir / "handoff" / "task.json").unlink()

    world.run_watch()

    assert world.state("opencode")["automations"] == {}
    assert world.state("opencode").get("prompts") is None


def test_stop_interrupts_and_tells_the_worker_to_stay_idle(world: World) -> None:
    opened = world.run_ok("open", "task")
    world.update_session(opened["worker_session_id"], {"running": True})

    stopped = world.run_ok("stop", "task")

    assert stopped["interrupted"] is True
    [prompt] = world.state("opencode")["prompts"]
    assert prompt["session"] == opened["worker_session_id"]
    assert Path(opened["worktree"]).exists()


def test_diagnose_fails_on_an_unknown_session_outcome(world: World) -> None:
    opened = world.run_ok("open", "task")
    world.update_session(opened["worker_session_id"], {"outcome": "exploded"})

    result = world.run("diagnose", "task")

    assert result.returncode == 1
    assert "exploded" in result.stderr


def test_diagnose_reports_a_removed_herdr_terminal(world: World) -> None:
    opened = world.run_ok("open", "task")
    hc = world.state("hc")
    del hc["terminals"][opened["terminal"]]
    world.write_state("hc", hc)

    diagnosed = world.run_ok("diagnose", "task")

    assert diagnosed["terminal_live"] is False
    assert diagnosed["screen"] == []
    assert diagnosed["status"] == "idle"


def test_remove_ignores_an_origin_branch_whose_name_only_ends_with_the_branch(world: World) -> None:
    world.push_branch_to_origin("team/task")
    opened = world.run_ok("open", "task")

    removed = world.run_ok("remove", "task")

    assert removed["branch_deleted"] == "task"
    assert not Path(opened["worktree"]).exists()


def test_remove_copies_notes_and_removes_everything(world: World) -> None:
    opened = world.run_ok("open", "task")
    worktree = Path(opened["worktree"])
    world.git("-C", str(worktree), "push", "--quiet", "origin", "task")
    world.git("-C", str(world.origin), "branch", "-D", "task")
    _write(worktree / ".agents/plans/task.md", "plan")
    _write(worktree / ".agents/implementation-notes/task.md", "notes")
    _write(world.checkout / ".agents/plans/task.md", "plan")
    world.add_subagent(opened["worker_session_id"], "ses_reviewer", {})

    removed = world.run_ok("remove", "task")

    assert removed["copied_notes"] == [".agents/implementation-notes/task.md"]
    assert removed["identical_notes"] == [".agents/plans/task.md"]
    assert (world.checkout / ".agents/implementation-notes/task.md").read_text() == "notes"
    assert not worktree.exists()
    assert world.state("hc")["document"]["value"]["spaces"] == []
    assert opened["terminal"] not in world.state("hc")["terminals"]
    assert world.git_status("show-ref", "--verify", "--quiet", "refs/heads/task") != 0
    assert world.git_status("show-ref", "--verify", "--quiet", "refs/remotes/origin/task") != 0
    assert world.run("diagnose", "task").returncode == 1
    assert removed["session_deleted"] == opened["worker_session_id"]
    assert list(world.state("opencode")["sessions"]) == ["ses_coordinator"]


def test_remove_closes_the_rex_tab(world: World) -> None:
    world.run_ok("open", "task", env=world.rex_env())

    world.run_ok("remove", "task", env=world.rex_env())

    assert world.state("rex")["windows"] == {}


def test_remove_interrupts_a_running_worker_and_its_running_subagents_before_the_checks(world: World) -> None:
    # GIVEN
    opened = world.run_ok("open", "task")
    worker = opened["worker_session_id"]
    world.update_session(worker, {"running": True})
    world.add_subagent(worker, "ses_reviewer", {"running": True})
    world.add_subagent(worker, "ses_idle", {})

    # WHEN
    removed = world.run_ok("remove", "task")

    # THEN
    assert removed["interrupted"] == ["ses_reviewer", worker]
    calls = world.calls()
    stops = [i for i, call in enumerate(calls) if call[3:4] and call[3].endswith(("/interrupt", "/wait"))]
    assert [calls[i][3] for i in stops] == [
        "/api/session/ses_reviewer/interrupt",
        "/api/experimental/session/ses_reviewer/wait",
        f"/api/session/{worker}/interrupt",
        f"/api/experimental/session/{worker}/wait",
    ]
    lost_commits_check = next(i for i, call in enumerate(calls) if call[:3] == ["gh", "pr", "list"])
    assert max(stops) < lost_commits_check
    assert world.state("opencode").get("prompts") is None
    assert not Path(opened["worktree"]).exists()


def test_remove_refused_after_the_interrupt_leaves_the_worker_as_stop_does(world: World) -> None:
    # GIVEN
    opened = world.run_ok("open", "task")
    world.run_ok("watch", "task")
    # An idle worker whose subagent's cancellation report wakes it.
    world.add_subagent(opened["worker_session_id"], "ses_reviewer", {"running": True})
    world.commit_in(Path(opened["worktree"]))

    # WHEN
    result = world.run("remove", "task")

    # THEN
    assert result.returncode == 1
    sessions = world.state("opencode")["sessions"]
    assert not sessions[opened["worker_session_id"]]["running"]
    assert not sessions["ses_reviewer"]["running"]
    assert world.state("opencode")["automations"] == {}
    assert Path(opened["worktree"]).exists()
    assert world.git_status("show-ref", "--verify", "--quiet", "refs/heads/task") == 0
    assert world.state("hc")["terminals"][opened["terminal"]]["state"] == "live"
    assert opened["worker_session_id"] in world.state("opencode")["sessions"]


def test_remove_refuses_a_rex_tab_with_another_block(world: World) -> None:
    opened = world.run_ok("open", "task", env=world.rex_env())
    rex = world.state("rex")
    rex["windows"][opened["window_id"]]["blocks"].append("block:shell")
    world.write_state("rex", rex)

    result = world.run("remove", "task", env=world.rex_env())

    assert result.returncode == 1
    assert "block:shell" in result.stderr
    assert opened["window_id"] in world.state("rex")["windows"]
    assert Path(opened["worktree"]).exists()


def test_remove_refuses_a_herdr_space_with_another_terminal(world: World) -> None:
    opened = world.run_ok("open", "task")
    hc = world.state("hc")
    [space] = hc["document"]["value"]["spaces"]
    column = space["tabs"][0]["root"]["children"][0]
    column["children"].append({"id": "p2", "type": "block", "content": {"terminal": "t1"}, "size": {"weight": 1.0}})
    world.write_state("hc", hc)

    result = world.run("remove", "task")

    assert result.returncode == 1
    assert "t1" in result.stderr
    assert world.state("hc")["terminals"][opened["terminal"]]["state"] == "live"


def test_remove_refuses_a_herdr_space_with_a_layout_node_it_does_not_know(world: World) -> None:
    opened = world.run_ok("open", "task")
    hc = world.state("hc")
    [space] = hc["document"]["value"]["spaces"]
    column = space["tabs"][0]["root"]["children"][0]
    column["children"].append({"id": "p2", "type": "block", "content": {"browser": "https://example.com"}})
    world.write_state("hc", hc)

    result = world.run("remove", "task")

    assert result.returncode == 1
    assert "shape this CLI does not know" in json.loads(result.stderr)["error"]
    assert Path(opened["worktree"]).exists()


def test_remove_accepts_merged_pr_at_branch_head(world: World) -> None:
    opened = world.run_ok("open", "task")
    tip = world.commit_in(Path(opened["worktree"]))
    world.write_state("gh", {"prs": {"7": {"headRefName": "task", "state": "MERGED", "headRefOid": tip}}})

    world.run_ok("remove", "task")

    assert not Path(opened["worktree"]).exists()


def test_remove_copies_a_differing_note_under_the_first_free_name_with_the_branch(world: World) -> None:
    opened = world.run_ok("open", "feature/task")
    _write(Path(opened["worktree"]) / ".agents/plans/task.md", "worker's plan")
    _write(world.checkout / ".agents/plans/task.md", "another plan")
    _write(world.checkout / ".agents/plans/task.feature-task.md", "a third plan")

    removed = world.run_ok("remove", "feature/task")

    assert removed["renamed_notes"] == {".agents/plans/task.md": ".agents/plans/task.feature-task-2.md"}
    assert (world.checkout / ".agents/plans/task.feature-task-2.md").read_text() == "worker's plan"
    assert (world.checkout / ".agents/plans/task.md").read_text() == "another plan"
    assert (world.checkout / ".agents/plans/task.feature-task.md").read_text() == "a third plan"


def test_remove_refuses_unpushed_commits(world: World) -> None:
    opened = world.run_ok("open", "task")
    world.commit_in(Path(opened["worktree"]))

    result = world.run("remove", "task")

    assert result.returncode == 1
    assert "not on origin/main" in result.stderr
    assert Path(opened["worktree"]).exists()


def test_remove_refuses_uncommitted_changes_without_force(world: World) -> None:
    opened = world.run_ok("open", "task")
    _write(Path(opened["worktree"]) / "README.md", "edited")

    refused = world.run("remove", "task")
    world.run_ok("remove", "task", "--force")

    assert refused.returncode == 1
    assert "changes or untracked files" in refused.stderr
    assert not Path(opened["worktree"]).exists()


def test_remove_copies_every_note_under_agents_but_not_skill_caches(world: World) -> None:
    opened = world.run_ok("open", "task")
    worktree = Path(opened["worktree"])
    _write(worktree / ".agents/research/topic.md", "findings")
    _write(worktree / ".agents/skills/tool/__pycache__/tool.pyc", "cache")

    removed = world.run_ok("remove", "task")

    assert removed["copied_notes"] == [".agents/research/topic.md"]
    assert (world.checkout / ".agents/research/topic.md").read_text() == "findings"
    assert not (world.checkout / ".agents/skills").exists()


@dataclass(frozen=True)
class World:
    """A repository with a bare `origin`, a checkout of it, and the fakes' state directory."""

    root: Path
    origin: Path
    checkout: Path
    state_dir: Path

    @property
    def worktree_parent(self) -> Path:
        return self.root / ".herdr" / "worktrees" / self.checkout.name

    @property
    def common_dir(self) -> Path:
        return self.checkout / ".git"

    def rex_env(self) -> dict[str, str]:
        """Variables of a coordinator in a Rex block."""
        return {"HC_TERMINAL_ID": "", "TERM_PROGRAM": "rex", "REX_BLOCK": "block:0"}

    def env(self, overrides: dict[str, str] | None = None) -> dict[str, str]:
        fakes = Path(__file__).parent / "fakes"
        env = {
            "PATH": f"{fakes}:{os.environ['PATH']}",
            "HOME": str(self.root),
            "FAKE_STATE": str(self.state_dir),
            "HC_TERMINAL_ID": "t1",
            "OPENCODE_SESSION_ID": "ses_coordinator",
            "GIT_CONFIG_GLOBAL": str(self.root / "gitconfig"),
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_AUTHOR_NAME": "Test",
            "GIT_AUTHOR_EMAIL": "test@example.com",
            "GIT_COMMITTER_NAME": "Test",
            "GIT_COMMITTER_EMAIL": "test@example.com",
        }
        # The fakes run through uv, which keeps its cache and Pythons under the real HOME, not the test's.
        env["UV_CACHE_DIR"] = os.environ.get("UV_CACHE_DIR", str(Path.home() / ".cache" / "uv"))
        env["UV_PYTHON_INSTALL_DIR"] = os.environ.get(
            "UV_PYTHON_INSTALL_DIR", str(Path.home() / ".local" / "share" / "uv" / "python")
        )
        return {**env, **(overrides or {})}

    def run(
        self, *args: str, stdin: str | None = None, env: dict[str, str] | None = None
    ) -> subprocess.CompletedProcess[str]:
        script = Path(__file__).parents[1] / "handoff.py"
        return subprocess.run(
            [sys.executable, str(script), *args],
            cwd=self.checkout,
            env=self.env(env),
            input=stdin,
            capture_output=True,
            text=True,
            check=False,
        )

    def run_ok(self, *args: str, stdin: str | None = None, env: dict[str, str] | None = None) -> Any:
        result = self.run(*args, stdin=stdin, env=env)
        assert result.returncode == 0, result.stderr
        return json.loads(result.stdout)

    def run_watch(self, check: bool = True) -> subprocess.CompletedProcess[str]:
        """Run the watch automation's shell command once, as OpenCode would."""
        [automation] = self.state("opencode")["automations"].values()
        result = subprocess.run(
            ["bash", "-c", automation["action"]["command"]], env=self.env(), capture_output=True, text=True
        )
        assert not check or result.returncode == 0, result.stderr
        return result

    def git(self, *args: str) -> str:
        return subprocess.run(
            ["git", "-C", str(self.checkout), *args], env=self.env(), capture_output=True, text=True, check=True
        ).stdout.strip()

    def git_status(self, *args: str) -> int:
        return subprocess.run(["git", "-C", str(self.checkout), *args], env=self.env(), capture_output=True).returncode

    def state(self, name: str) -> Any:
        return json.loads((self.state_dir / f"{name}.json").read_text())

    def calls(self) -> list[list[str]]:
        """Read the fake executables' calls in order."""
        return [json.loads(line) for line in (self.state_dir / "calls.jsonl").read_text().splitlines()]

    def prompt_texts(self) -> list[str]:
        return [prompt["body"]["text"] for prompt in self.state("opencode").get("prompts", [])]

    def write_state(self, name: str, state: dict[str, Any]) -> None:
        (self.state_dir / f"{name}.json").write_text(json.dumps(state))

    def update_session(self, session_id: str, fields: dict[str, Any]) -> None:
        opencode = self.state("opencode")
        opencode["sessions"][session_id].update(fields)
        self.write_state("opencode", opencode)

    def add_subagent(self, parent_id: str, session_id: str, fields: dict[str, Any]) -> None:
        opencode = self.state("opencode")
        opencode["sessions"][session_id] = {
            "title": "reviewer",
            "parentID": parent_id,
            "time": {"created": 2},
            **fields,
        }
        self.write_state("opencode", opencode)

    def pr(self, branch: str, cross_repository: bool = False) -> dict[str, Any]:
        return {
            "headRefName": branch,
            "headRefOid": self.git("ls-remote", "origin", f"refs/heads/{branch}").split()[0],
            "isCrossRepository": cross_repository,
            "state": "OPEN",
        }

    def commit_in(self, directory: Path) -> str:
        _write(directory / "change.txt", os.urandom(8).hex())
        subprocess.run(["git", "-C", str(directory), "add", "change.txt"], env=self.env(), check=True)
        subprocess.run(["git", "-C", str(directory), "commit", "--quiet", "-m", "change"], env=self.env(), check=True)
        return subprocess.run(
            ["git", "-C", str(directory), "rev-parse", "HEAD"],
            env=self.env(),
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()

    def commit_on(self, branch: str) -> None:
        self.git("switch", "--quiet", branch)
        self.commit_in(self.checkout)
        self.git("switch", "--quiet", "main")

    def push_branch_to_origin(self, branch: str) -> str:
        self.git("switch", "--quiet", "-c", branch)
        head = self.commit_in(self.checkout)
        self.git("push", "--quiet", "origin", branch)
        self.git("switch", "--quiet", "main")
        self.git("branch", "-D", branch)
        self.git("branch", "-dr", f"origin/{branch}")
        return head

    def push_commit_to_origin_main(self) -> str:
        other = self.root / "other"
        subprocess.run(["git", "clone", "--quiet", str(self.origin), str(other)], env=self.env(), check=True)
        head = self.commit_in(other)
        subprocess.run(["git", "-C", str(other), "push", "--quiet", "origin", "main"], env=self.env(), check=True)
        return head


@pytest.fixture
def world(tmp_path: Path) -> World:
    world = World(
        root=tmp_path,
        origin=tmp_path / "origin.git",
        checkout=tmp_path / "checkout",
        state_dir=tmp_path / "state",
    )
    (tmp_path / "gitconfig").write_text("")
    world.state_dir.mkdir()
    env = world.env()
    subprocess.run(["git", "init", "--quiet", "--bare", "-b", "main", str(world.origin)], env=env, check=True)
    subprocess.run(["git", "clone", "--quiet", str(world.origin), str(world.checkout)], env=env, check=True)
    _write(world.checkout / ".gitignore", ".agents/*\n!.agents/skills/\n__pycache__\n")
    _write(world.checkout / "README.md", "repository")
    world.git("add", ".")
    world.git("commit", "--quiet", "-m", "initial")
    world.git("push", "--quiet", "origin", "main")
    world.write_state(
        "opencode",
        {
            "models": [
                {"providerID": "claude-agent", "id": "sonnet", "variants": [{"id": "low"}, {"id": "high"}]},
            ],
            "sessions": {
                "ses_coordinator": {
                    "title": "coordinator",
                    "location": {"directory": str(world.checkout)},
                    "time": {"created": 1},
                }
            },
        },
    )
    world.write_state(
        "hc",
        {
            "terminals": {"t1": {"argv": ["opencode"], "state": "live"}},
            "document": {"value": {"spaces": []}, "version": 1},
        },
    )
    return world


def _terminals(node: dict[str, Any]) -> list[str]:
    if node["type"] == "block":
        return [node["content"]["terminal"]]
    return [terminal for child in node["children"] for terminal in _terminals(child)]


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
