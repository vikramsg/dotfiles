"""Behaviour tests of handoff.py, run as a subprocess against real git repositories and fake services.

The fake `hc`, `opencode`, `gh` and `rex` in `fakes/` come first on `PATH`; each keeps its state as JSON in the
world's state directory, so a test sets up a scenario by writing that JSON and checks effects by reading it.
"""

import json
import os
import subprocess
import sys
from datetime import date
from pathlib import Path
from typing import Any

import pytest

import actions
from models import Environment, FrozenModel, HandoffFiles, TrackerBoard
from processes import Commands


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

    world.run_ok("open", "--recipe", "new-change", "task")

    assert world.git("rev-parse", "refs/heads/task") == newer
    assert world.git_status("rev-parse", "--abbrev-ref", "task@{upstream}") != 0


def test_open_puts_worktree_in_herdr_folder_on_branch_and_shows_one_terminal_space(world: World) -> None:
    opened = world.run_ok("open", "--recipe", "new-change", "feature/task")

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

    result = world.run("open", "--recipe", "new-change", "task")

    assert result.returncode == 1
    assert f"{world.worktree_parent / 'task'} already exists" in result.stderr
    assert world.git_status("show-ref", "--verify", "--quiet", "refs/heads/task") != 0


def test_open_retries_a_herdr_document_write_that_lost_to_the_app(world: World) -> None:
    world.write_state("hc", {**world.state("hc"), "doc_set_conflicts": 1})

    opened = world.run_ok("open", "--recipe", "new-change", "task")

    [space] = world.state("hc")["document"]["value"]["spaces"]
    assert space["id"] == opened["space_id"]


def test_open_refuses_fork_pr(world: World) -> None:
    world.push_branch_to_origin("task")
    world.write_state("gh", {"prs": {"7": world.pr("task", cross_repository=True)}})

    result = world.run("open", "--pr", "7", "--recipe", "continue-pr")

    assert result.returncode == 1
    assert "fork" in result.stderr
    assert world.git_status("show-ref", "--verify", "--quiet", "refs/heads/task") != 0


def test_open_refuses_local_branch_that_drifted_from_pr_head(world: World) -> None:
    head = world.push_branch_to_origin("task")
    world.write_state("gh", {"prs": {"7": world.pr("task")}})
    world.git("branch", "task", head)
    world.commit_on("task")

    result = world.run("open", "--pr", "7", "--recipe", "continue-pr")

    assert result.returncode == 1
    assert "ask which to use" in result.stderr
    assert list(world.state("opencode")["sessions"]) == ["ses_coordinator"]
    assert not world.worktree_parent.exists()


def test_open_refuses_when_origin_differs_from_pr_head(world: World) -> None:
    world.push_branch_to_origin("task")
    world.write_state("gh", {"prs": {"7": {**world.pr("task"), "headRefOid": "0" * 40}}})

    result = world.run("open", "--pr", "7", "--recipe", "continue-pr")

    assert result.returncode == 1
    assert "the PR's head is" in result.stderr


def test_open_pr_tracks_the_pr_head(world: World) -> None:
    head = world.push_branch_to_origin("task")
    world.write_state("gh", {"prs": {"7": world.pr("task")}})

    opened = world.run_ok("open", "--pr", "7", "--recipe", "continue-pr")

    assert opened["branch"] == "task"
    assert world.git("-C", opened["worktree"], "rev-parse", "HEAD") == head
    assert world.git("rev-parse", "--abbrev-ref", "task@{upstream}") == "origin/task"


def test_failed_move_keeps_child_but_starts_no_terminal_and_saves_no_handle(world: World) -> None:
    # GIVEN
    world.write_state("opencode", {**world.state("opencode"), "move_error": "move refused"})

    # WHEN
    result = world.run("open", "--recipe", "new-change", "task")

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

    opened = world.run_ok("open", "--recipe", "new-change", "task")

    [space] = world.state("hc")["document"]["value"]["spaces"]
    assert space["id"] == opened["space_id"]


def test_open_fails_on_a_herdr_app_document_it_does_not_know_and_lists_the_terminal(world: World) -> None:
    world.write_state("hc", {**world.state("hc"), "document": {"value": {"panes": []}, "version": 1}})

    result = world.run("open", "--recipe", "new-change", "task")

    assert result.returncode == 1
    assert "shape this CLI does not know" in result.stderr
    assert world.state("hc")["document"]["value"] == {"panes": []}
    [terminal] = [t for t in world.state("hc")["terminals"] if t != "t1"]
    assert f"Herdr terminal {terminal}" in result.stderr


def test_open_rex_opens_one_tab_in_the_blocks_session(world: World) -> None:
    opened = world.run_ok("open", "--recipe", "new-change", "task", env=world.rex_env())

    [window] = world.state("rex")["windows"].values()
    assert window["blocks"] == [opened["block_id"]]
    assert window["args"][:2] == ["-s", "session:1"]
    assert "--focus=false" in window["args"]


@pytest.mark.parametrize("backend", ["herdr", "rex"])
@pytest.mark.parametrize("model", [None, "claude-agent/sonnet", "claude-agent/sonnet#low"])
@pytest.mark.parametrize("coordinator", ["opencode", "agy"])
def test_open_moves_and_selects_model_before_attaching(
    world: World, backend: str, model: str | None, coordinator: str
) -> None:
    # GIVEN
    model_args = ["--model", model] if model is not None else []
    env = world.agy_env(backend) if coordinator == "agy" else world.rex_env() if backend == "rex" else {}

    # WHEN
    opened = world.run_ok("open", "--recipe", "new-change", "task", "--backend", backend, *model_args, env=env)

    # THEN
    calls = world.calls()
    create = next(call for call in calls if call[:4] == ["opencode", "api", "post", "/api/session"])
    expected_body = {"title": "task", **({"parentID": "ses_coordinator"} if coordinator == "opencode" else {})}
    assert json.loads(create[5]) == expected_body
    move = next(call for call in calls if call[3:4] == [f"/api/session/{opened['worker_session_id']}/move"])
    attach = next(call for call in calls if call[:2] == ["hc", "run"] or call[:3] == ["rex", "window", "new"])
    assert calls.index(create) < calls.index(move) < calls.index(attach)
    assert json.loads(move[5]) == {"directory": opened["worktree"]}
    model_calls = [call for call in calls if call[3:4] == [f"/api/session/{opened['worker_session_id']}/model"]]
    expected_model = None
    if model is None:
        assert model_calls == []
        assert "--model" not in attach
    else:
        [model_call] = model_calls
        assert calls.index(move) < calls.index(model_call) < calls.index(attach)
        expected = {"providerID": "claude-agent", "id": "sonnet"}
        if "#" in model:
            expected["variant"] = "low"
        expected_model = expected
        assert json.loads(model_call[5]) == {"model": expected}
    worker_args = attach[attach.index("--") + 2 :]
    expected_args = ["--session", opened["worker_session_id"]]
    if coordinator == "opencode":
        expected_args = ["mini", *expected_args, *model_args]
    assert worker_args == expected_args
    [attachment] = world.state("opencode")["attachments"]
    assert attachment == {
        "session_id": opened["worker_session_id"],
        "interface": "mini" if coordinator == "opencode" else "full",
        "model": expected_model,
    }


@pytest.mark.parametrize("model", ["claude-agent/sonet", "claude-agent/sonnet#lowest"])
def test_open_refuses_a_model_opencode_does_not_offer_before_creating_anything(world: World, model: str) -> None:
    result = world.run("open", "--recipe", "new-change", "task", "--model", model)

    assert result.returncode == 1
    assert world.git_status("show-ref", "--verify", "--quiet", "refs/heads/task") != 0
    assert list(world.state("opencode")["sessions"]) == ["ses_coordinator"]
    assert not world.worktree_parent.exists()


def test_open_reads_the_models_again_when_the_first_read_lacks_the_model(world: World) -> None:
    world.write_state("opencode", {**world.state("opencode"), "model_reads": [[]]})

    opened = world.run_ok("open", "--recipe", "new-change", "task", "--model", "claude-agent/sonnet#low")

    reads = [call for call in world.calls() if call[2:4] == ["get", "/api/model"]]
    assert len(reads) == 2
    assert world.state("opencode")["sessions"][opened["worker_session_id"]]["model"]["variant"] == "low"


def test_open_names_the_variants_of_a_model_with_an_unknown_variant(world: World) -> None:
    result = world.run("open", "--recipe", "new-change", "task", "--model", "claude-agent/sonnet#lowest")

    assert "['low', 'high']" in result.stderr


def test_send_posts_stdin_as_steer_prompt(world: World) -> None:
    opened = world.run_ok("open", "--recipe", "new-change", "task")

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
    opened = world.run_ok("open", "--recipe", "new-change", "task")
    world.update_session(opened["worker_session_id"], session)

    diagnosed = world.run_ok("diagnose", "task")

    assert diagnosed["status"] == status
    assert diagnosed["terminal_live"] is True


def test_diagnose_shows_a_subagents_pending_question(world: World) -> None:
    opened = world.run_ok("open", "--recipe", "new-change", "task")
    world.add_subagent(opened["worker_session_id"], "ses_reviewer", {"form": [{"id": "frm_1", "title": "Which?"}]})

    diagnosed = world.run_ok("diagnose", "task")

    assert diagnosed["status"] == "blocked"
    [subagent] = diagnosed["subagents"]
    assert subagent["session_id"] == "ses_reviewer"
    assert subagent["forms"] == [{"id": "frm_1", "title": "Which?"}]


def test_watch_reports_only_blocked_changes_and_queued_that_held(world: World) -> None:
    # GIVEN
    opened = world.run_ok("open", "--recipe", "new-change", "task")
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
    opened = world.run_ok("open", "--recipe", "new-change", "task")
    world.run_ok("watch", "task")

    for inbox in inboxes:
        world.update_session(opened["worker_session_id"], {"inbox": [{"id": i} for i in inbox]})
        world.run_watch()

    assert len(world.prompt_texts()) == reports


def test_watch_reports_a_blocked_subagent_of_an_idle_worker(world: World) -> None:
    opened = world.run_ok("open", "--recipe", "new-change", "task")
    world.run_ok("watch", "task")
    world.add_subagent(opened["worker_session_id"], "ses_reviewer", {"permission": [{"id": "per_1"}]})

    world.run_watch()
    world.run_watch()

    [text] = world.prompt_texts()
    assert "its subagent ses_reviewer (reviewer)" in text


def test_watch_skips_a_subagent_deleted_between_list_and_read(world: World) -> None:
    opened = world.run_ok("open", "--recipe", "new-change", "task")
    world.run_ok("watch", "task")
    world.add_subagent(opened["worker_session_id"], "ses_reviewer", {"vanish_on_read": True})

    world.run_watch()

    assert len(world.state("opencode")["automations"]) == 1
    assert world.state("opencode").get("prompts") is None


def test_watch_retries_a_message_that_failed_to_post(world: World) -> None:
    opened = world.run_ok("open", "--recipe", "new-change", "task")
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
    world.run_ok("open", "--recipe", "new-change", "task")

    first = world.run_ok("watch", "task")
    second = world.run_ok("watch", "task")

    assert list(world.state("opencode")["automations"]) == [first["automation_id"]]
    assert second == first
    [automation] = world.state("opencode")["automations"].values()
    assert automation["sessionID"] == "ses_coordinator"
    assert automation["action"]["type"] == "shell"


@pytest.mark.parametrize("command", ["unwatch", "stop", "remove"])
def test_unwatch_stop_and_remove_delete_the_watch(world: World, command: str) -> None:
    world.run_ok("open", "--recipe", "new-change", "task")
    world.run_ok("watch", "task")

    world.run_ok(command, "task")

    assert world.state("opencode")["automations"] == {}


def test_unwatch_twice_is_harmless(world: World) -> None:
    world.run_ok("open", "--recipe", "new-change", "task")
    world.run_ok("watch", "task")

    world.run_ok("unwatch", "task")
    second = world.run_ok("unwatch", "task")

    assert second["deleted_watches"] == []


def test_watch_deletes_itself_when_the_handle_is_gone(world: World) -> None:
    world.run_ok("open", "--recipe", "new-change", "task")
    world.run_ok("watch", "task")
    (world.common_dir / "handoff" / "task.json").unlink()

    world.run_watch()

    assert world.state("opencode")["automations"] == {}
    assert world.state("opencode").get("prompts") is None


def test_stop_interrupts_and_tells_the_worker_to_stay_idle(world: World) -> None:
    opened = world.run_ok("open", "--recipe", "new-change", "task")
    world.update_session(opened["worker_session_id"], {"running": True})

    stopped = world.run_ok("stop", "task")

    assert stopped["interrupted"] is True
    [prompt] = world.state("opencode")["prompts"]
    assert prompt["session"] == opened["worker_session_id"]
    assert Path(opened["worktree"]).exists()


def test_diagnose_fails_on_an_unknown_session_outcome(world: World) -> None:
    opened = world.run_ok("open", "--recipe", "new-change", "task")
    world.update_session(opened["worker_session_id"], {"outcome": "exploded"})

    result = world.run("diagnose", "task")

    assert result.returncode == 1
    assert "exploded" in result.stderr


def test_diagnose_reports_a_removed_herdr_terminal(world: World) -> None:
    opened = world.run_ok("open", "--recipe", "new-change", "task")
    hc = world.state("hc")
    del hc["terminals"][opened["terminal"]]
    world.write_state("hc", hc)

    diagnosed = world.run_ok("diagnose", "task")

    assert diagnosed["terminal_live"] is False
    assert diagnosed["screen"] == []
    assert diagnosed["status"] == "idle"


def test_remove_ignores_an_origin_branch_whose_name_only_ends_with_the_branch(world: World) -> None:
    world.push_branch_to_origin("team/task")
    opened = world.run_ok("open", "--recipe", "new-change", "task")

    removed = world.run_ok("remove", "task")

    assert removed["branch_deleted"] == "task"
    assert not Path(opened["worktree"]).exists()


def test_remove_copies_notes_and_removes_everything(world: World) -> None:
    opened = world.run_ok("open", "--recipe", "new-change", "task")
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
    worker = opened["worker_session_id"]
    assert removed["session_kept"] == worker
    assert removed["session_directory"] == str(world.checkout)
    sessions = world.state("opencode")["sessions"]
    assert sessions[worker]["location"] == {"directory": str(world.checkout)}
    assert sessions["ses_reviewer"]["location"] == {"directory": str(world.checkout)}
    calls = world.calls()
    # The last move: `open` moved the session into the worktree.
    move = max(i for i, call in enumerate(calls) if call[2:4] == ["post", f"/api/session/{worker}/move"])
    assert json.loads(calls[move][5]) == {"directory": str(world.checkout)}
    # The pane closes right before `git worktree remove`, which the fakes do not record.
    first_kill = next(i for i, call in enumerate(calls) if call[:2] == ["hc", "kill"])
    assert move < first_kill
    assert not any(call[:3] == ["opencode", "api", "delete"] and call[3].startswith("/api/session/") for call in calls)


def test_remove_closes_the_rex_tab(world: World) -> None:
    world.run_ok("open", "--recipe", "new-change", "task", env=world.rex_env())

    world.run_ok("remove", "task", env=world.rex_env())

    assert world.state("rex")["windows"] == {}


def test_remove_interrupts_a_running_worker_and_its_running_subagents_before_the_checks(world: World) -> None:
    # GIVEN
    opened = world.run_ok("open", "--recipe", "new-change", "task")
    worker = opened["worker_session_id"]
    world.update_session(worker, {"running": True})
    world.add_subagent(worker, "ses_idle", {})
    # An idle subagent that its running subagent's cancellation report wakes.
    world.add_subagent(worker, "ses_reviewer", {})
    world.add_subagent("ses_reviewer", "ses_nested", {"running": True})

    # WHEN
    removed = world.run_ok("remove", "task")

    # THEN
    assert removed["interrupted"] == ["ses_nested", "ses_reviewer", worker]
    sessions = world.state("opencode")["sessions"]
    assert not any(sessions[session_id]["running"] for session_id in ("ses_nested", "ses_reviewer", worker))
    calls = world.calls()
    stops = [i for i, call in enumerate(calls) if call[3:4] and call[3].endswith(("/interrupt", "/wait"))]
    assert [calls[i][3] for i in stops] == [
        "/api/session/ses_nested/interrupt",
        "/api/experimental/session/ses_nested/wait",
        "/api/session/ses_idle/interrupt",
        "/api/experimental/session/ses_idle/wait",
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
    opened = world.run_ok("open", "--recipe", "new-change", "task")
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


def test_remove_refused_when_the_session_cannot_move_keeps_the_worktree(world: World) -> None:
    # GIVEN
    opened = world.run_ok("open", "--recipe", "new-change", "task")
    worktree = Path(opened["worktree"])
    _write(worktree / ".agents/plans/task.md", "plan")
    world.write_state("opencode", {**world.state("opencode"), "move_error": "move refused"})

    # WHEN
    result = world.run("remove", "task")

    # THEN
    assert result.returncode == 1
    assert "move refused" in result.stderr
    assert worktree.exists()
    assert world.git_status("show-ref", "--verify", "--quiet", "refs/heads/task") == 0
    assert (world.common_dir / "handoff/task.json").exists()
    assert world.state("hc")["terminals"][opened["terminal"]]["state"] == "live"
    assert not (world.checkout / ".agents/plans/task.md").exists()
    assert opened["worker_session_id"] in world.state("opencode")["sessions"]


@pytest.mark.parametrize("worker", ["opencode", "agy"])
def test_remove_closes_a_rex_tab_with_extra_panes(world: World, worker: str) -> None:
    env = world.agy_env("rex") if worker == "agy" else world.rex_env()
    opened = world.run_ok("open", "--recipe", "new-change", "task", "--worker", worker, env=env)
    world.add_extra_panes(opened)
    rex = world.state("rex")
    other_window = {"blocks": ["block:0"], "argv": ["opencode"]}
    rex["windows"]["window:coordinator"] = other_window
    world.write_state("rex", rex)

    removed = world.run_ok("remove", "task", env=env)

    assert world.state("rex")["windows"] == {"window:coordinator": other_window}
    assert [call for call in world.calls() if call[:3] == ["rex", "window", "close"]] == [
        ["rex", "window", "close", opened["window_id"]]
    ]
    assert not Path(opened["worktree"]).exists()
    assert world.git_status("show-ref", "--verify", "--quiet", "refs/heads/task") != 0
    assert not (world.common_dir / "handoff/task.json").exists()
    if worker == "opencode":
        assert removed["session_kept"] == opened["worker_session_id"]
        session = world.state("opencode")["sessions"][opened["worker_session_id"]]
        assert session["location"] == {"directory": str(world.checkout)}
    else:
        assert not world.task_files.directory.exists()


@pytest.mark.parametrize("worker", ["opencode", "agy"])
def test_remove_closes_a_herdr_space_and_all_its_terminals(world: World, worker: str) -> None:
    env = world.agy_env() if worker == "agy" else {}
    opened = world.run_ok("open", "--recipe", "new-change", "task", "--worker", worker, env=env)
    extra = world.add_extra_panes(opened)
    hc = world.state("hc")
    other_space = {"id": "coordinator-space", "tabs": [{"root": {"type": "block", "content": {"terminal": "t1"}}}]}
    hc["document"]["value"]["spaces"].append(other_space)
    coordinator = hc["terminals"]["t1"]
    world.write_state("hc", hc)

    removed = world.run_ok("remove", "task", env=env)

    assert world.state("hc")["document"]["value"]["spaces"] == [other_space]
    assert world.state("hc")["terminals"] == {"t1": coordinator}
    calls = world.calls()
    teardown = [call for call in calls if call[:2] in (["hc", "kill"], ["hc", "rm"])]
    assert teardown == [
        ["hc", command, terminal] for terminal in [opened["terminal"], *extra] for command in ("kill", "rm")
    ]
    last_write = max(i for i, call in enumerate(calls) if call == ["hc", "connect"])
    first_kill = next(i for i, call in enumerate(calls) if call[:2] == ["hc", "kill"])
    assert last_write < first_kill
    assert not Path(opened["worktree"]).exists()
    assert world.git_status("show-ref", "--verify", "--quiet", "refs/heads/task") != 0
    assert not (world.common_dir / "handoff/task.json").exists()
    if worker == "opencode":
        assert removed["session_kept"] == opened["worker_session_id"]
        session = world.state("opencode")["sessions"][opened["worker_session_id"]]
        assert session["location"] == {"directory": str(world.checkout)}
    else:
        assert not world.task_files.directory.exists()


@pytest.mark.parametrize("layout", ["worker_absent", "space_absent", "extra_missing"])
def test_remove_cleans_herdr_terminals_missing_from_the_layout_or_core(world: World, layout: str) -> None:
    opened = world.run_ok("open", "--recipe", "new-change", "task")
    hc = world.state("hc")
    [space] = hc["document"]["value"]["spaces"]
    if layout == "space_absent":
        hc["document"]["value"]["spaces"] = []
    else:
        space["tabs"][0]["root"] = {"type": "block", "content": {"terminal": "t-extra"}}
        if layout == "worker_absent":
            hc["terminals"]["t-extra"] = {"argv": ["sh"], "state": "live"}
    world.write_state("hc", hc)

    world.run_ok("remove", "task")

    assert list(world.state("hc")["terminals"]) == ["t1"]
    assert world.state("hc")["document"]["value"]["spaces"] == []
    assert not Path(opened["worktree"]).exists()


def test_remove_herdr_terminals_come_only_from_the_winning_document_snapshot(world: World) -> None:
    opened = world.run_ok("open", "--recipe", "new-change", "task")
    hc = world.state("hc")
    [space] = hc["document"]["value"]["spaces"]
    column = space["tabs"][0]["root"]["children"][0]
    column["children"].append({"type": "block", "content": {"terminal": "t-old"}})
    winning = json.loads(json.dumps(hc["document"]["value"]))
    winning["spaces"][0]["tabs"][0]["root"]["children"][0]["children"][-1]["content"]["terminal"] = "t-new"
    old = {"argv": ["sh"], "state": "live"}
    hc["terminals"].update({"t-old": old, "t-new": {"argv": ["sh"], "state": "live"}})
    hc.update({"doc_set_conflicts": 1, "doc_set_values": [winning]})
    world.write_state("hc", hc)

    world.run_ok("remove", "task")

    assert world.state("hc")["document"]["value"]["spaces"] == []
    assert world.state("hc")["terminals"] == {"t1": hc["terminals"]["t1"], "t-old": old}
    assert [call for call in world.calls() if call[:2] in (["hc", "kill"], ["hc", "rm"])] == [
        ["hc", command, terminal] for terminal in [opened["terminal"], "t-new"] for command in ("kill", "rm")
    ]


def test_remove_failed_herdr_document_write_leaves_terminals_running(world: World) -> None:
    opened = world.run_ok("open", "--recipe", "new-change", "task")
    world.add_extra_panes(opened)
    hc = world.state("hc")
    world.write_state("hc", {**hc, "doc_set_conflicts": 5})

    result = world.run("remove", "task")

    assert result.returncode == 1
    assert "doc.set herdr-app kept losing" in result.stderr
    assert world.state("hc")["terminals"] == hc["terminals"]
    assert world.state("hc")["document"]["value"] == hc["document"]["value"]
    assert not any(call[:2] in (["hc", "kill"], ["hc", "rm"]) for call in world.calls())
    assert Path(opened["worktree"]).is_dir()
    assert (world.common_dir / "handoff/task.json").is_file()


def test_remove_closes_a_herdr_space_with_mod_blocks(world: World) -> None:
    opened = world.run_ok("open", "--recipe", "new-change", "task")
    extra = world.add_extra_panes(opened)
    hc = world.state("hc")
    [space] = hc["document"]["value"]["spaces"]
    column = space["tabs"][0]["root"]["children"][0]
    column["children"] += [
        {"id": "p2", "type": "block", "content": {"mod": "gitview-diff", "props": {"tab": "tb1"}}},
        {"id": "p3", "type": "block", "content": {"mod": "gitview"}},
    ]
    world.write_state("hc", hc)

    world.run_ok("remove", "task")

    assert world.state("hc")["document"]["value"]["spaces"] == []
    assert [call for call in world.calls() if call[:2] in (["hc", "kill"], ["hc", "rm"])] == [
        ["hc", command, terminal] for terminal in [opened["terminal"], *extra] for command in ("kill", "rm")
    ]
    assert not Path(opened["worktree"]).exists()


@pytest.mark.parametrize(
    "content",
    [{"browser": "https://example.com"}, {"mod": 7}, {"mod": "gitview", "terminal": 7}],
)
def test_remove_refuses_a_herdr_space_with_a_layout_node_it_does_not_know(
    world: World, content: dict[str, Any]
) -> None:
    opened = world.run_ok("open", "--recipe", "new-change", "task")
    hc = world.state("hc")
    [space] = hc["document"]["value"]["spaces"]
    column = space["tabs"][0]["root"]["children"][0]
    column["children"].append({"id": "p2", "type": "block", "content": content})
    world.write_state("hc", hc)

    result = world.run("remove", "task")

    assert result.returncode == 1
    assert "shape this CLI does not know" in json.loads(result.stderr)["error"]
    assert Path(opened["worktree"]).exists()
    assert world.state("hc")["terminals"] == hc["terminals"]
    assert world.state("hc")["document"]["value"] == hc["document"]["value"]
    assert not any(call[:2] in (["hc", "kill"], ["hc", "rm"]) for call in world.calls())


def test_remove_accepts_merged_pr_at_branch_head(world: World) -> None:
    opened = world.run_ok("open", "--recipe", "new-change", "task")
    tip = world.commit_in(Path(opened["worktree"]))
    world.write_state("gh", {"prs": {"7": {"headRefName": "task", "state": "MERGED", "headRefOid": tip}}})

    world.run_ok("remove", "task")

    assert not Path(opened["worktree"]).exists()


def test_remove_copies_a_differing_note_under_the_first_free_name_with_the_branch(world: World) -> None:
    opened = world.run_ok("open", "--recipe", "new-change", "feature/task")
    _write(Path(opened["worktree"]) / ".agents/plans/task.md", "worker's plan")
    _write(world.checkout / ".agents/plans/task.md", "another plan")
    _write(world.checkout / ".agents/plans/task.feature-task.md", "a third plan")

    removed = world.run_ok("remove", "feature/task")

    assert removed["renamed_notes"] == {".agents/plans/task.md": ".agents/plans/task.feature-task-2.md"}
    assert (world.checkout / ".agents/plans/task.feature-task-2.md").read_text() == "worker's plan"
    assert (world.checkout / ".agents/plans/task.md").read_text() == "another plan"
    assert (world.checkout / ".agents/plans/task.feature-task.md").read_text() == "a third plan"


def test_remove_refuses_unpushed_commits(world: World) -> None:
    opened = world.run_ok("open", "--recipe", "new-change", "task")
    world.commit_in(Path(opened["worktree"]))

    result = world.run("remove", "task")

    assert result.returncode == 1
    assert "not on origin/main" in result.stderr
    assert Path(opened["worktree"]).exists()


def test_remove_refuses_uncommitted_changes_without_force(world: World) -> None:
    opened = world.run_ok("open", "--recipe", "new-change", "task")
    _write(Path(opened["worktree"]) / "README.md", "edited")

    refused = world.run("remove", "task")
    world.run_ok("remove", "task", "--force")

    assert refused.returncode == 1
    assert "changes or untracked files" in refused.stderr
    assert not Path(opened["worktree"]).exists()


def test_remove_copies_every_note_under_agents_but_not_skill_caches(world: World) -> None:
    opened = world.run_ok("open", "--recipe", "new-change", "task")
    worktree = Path(opened["worktree"])
    _write(worktree / ".agents/research/topic.md", "findings")
    _write(worktree / ".agents/skills/tool/__pycache__/tool.pyc", "cache")

    removed = world.run_ok("remove", "task")

    assert removed["copied_notes"] == [".agents/research/topic.md"]
    assert (world.checkout / ".agents/research/topic.md").read_text() == "findings"
    assert not (world.checkout / ".agents/skills").exists()


class World(FrozenModel):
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

    def agy_env(self, backend: str = "herdr") -> dict[str, str]:
        return {
            **(self.rex_env() if backend == "rex" else {}),
            "OPENCODE_SESSION_ID": "",
            "ANTIGRAVITY_CONVERSATION_ID": "conv-coordinator",
        }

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
            timeout=30,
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

    @property
    def task_files(self) -> HandoffFiles:
        return HandoffFiles(handle_path=self.common_dir / "handoff/task.json")

    def calls(self) -> list[list[str]]:
        """Read the fake executables' calls in order."""
        path = self.state_dir / "calls.jsonl"
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []

    def prompt_texts(self) -> list[str]:
        return [prompt["body"]["text"] for prompt in self.state("opencode").get("prompts", [])]

    def write_state(self, name: str, state: dict[str, Any]) -> None:
        (self.state_dir / f"{name}.json").write_text(json.dumps(state))

    def update_session(self, session_id: str, fields: dict[str, Any]) -> None:
        opencode = self.state("opencode")
        opencode["sessions"][session_id].update(fields)
        self.write_state("opencode", opencode)

    def update_agy(self, opened: dict[str, Any], fields: dict[str, Any]) -> None:
        state = self.state("agy")
        worker = state["workers"][opened["settings_path"]]
        worker["payload"].update(fields)
        self.write_state("agy", state)
        Path(opened["state_path"]).write_text(json.dumps(worker["payload"]))

    def add_extra_panes(self, opened: dict[str, Any]) -> list[str]:
        if "window_id" in opened:
            state = self.state("rex")
            blocks = ["block:shell", "block:diff"]
            state["windows"][opened["window_id"]]["blocks"].extend(blocks)
            self.write_state("rex", state)
            return blocks
        state = self.state("hc")
        space = next(space for space in state["document"]["value"]["spaces"] if space["id"] == opened["space_id"])
        addresses = ["t-extra", "vm-us/t-extra"]
        state["terminals"].update({address: {"argv": ["sh"], "state": "live"} for address in addresses})
        space["tabs"][0]["root"]["children"][0]["children"].append(
            {"type": "block", "content": {"terminal": addresses[0]}}
        )
        space["tabs"].append(
            {
                "id": "extra-tab",
                "root": {
                    "type": "row",
                    "children": [
                        {
                            "type": "column",
                            "children": [
                                {"type": "block", "content": {"terminal": address}}
                                for address in [addresses[1], opened["terminal"], addresses[0]]
                            ],
                        }
                    ],
                },
            }
        )
        self.write_state("hc", state)
        return addresses

    def add_subagent(self, parent_id: str, session_id: str, fields: dict[str, Any]) -> None:
        """Add a child session that, like a real one, starts in its parent's folder unless `fields` sets one."""
        opencode = self.state("opencode")
        opencode["sessions"][session_id] = {
            "title": "reviewer",
            "parentID": parent_id,
            "location": opencode["sessions"][parent_id]["location"],
            "time": {"created": 2},
            **fields,
        }
        self.write_state("opencode", opencode)

    def configure_tracker(self, issues: dict[str, str], issue: int = 5) -> None:
        """Name `issue` in the checkout's tracker.json and give the fake gh `issues`, number to body."""
        _write(self.checkout / ".agents/skills/handoff/tracker.json", json.dumps({"issue": issue}))
        self.set_issues(issues)

    def set_issues(self, issues: dict[str, str]) -> None:
        gh = self.state("gh") if (self.state_dir / "gh.json").exists() else {}
        self.write_state("gh", {**gh, "issues": {number: {"body": body} for number, body in issues.items()}})

    def issue_body(self, issue: int = 5) -> str:
        return str(self.state("gh")["issues"][str(issue)]["body"])

    def tracked(self, issue: int = 5) -> list[tuple[Any, ...]]:
        """The tracking issue's rows without their dates."""
        board = TrackerBoard.from_issue_body(self.issue_body(issue))
        return [(entry.branch, entry.recipe, entry.pr, entry.issue, entry.stage) for entry in board.entries]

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


def test_check_detects_agy_without_opencode_session(world: World) -> None:
    checked = world.run_ok("check", env=world.agy_env())

    assert checked["coordinator"] == "agy"
    assert checked["conversation_id"] == "conv-coordinator"
    assert not (world.state_dir / "calls.jsonl").exists()


def test_check_prefers_opencode_when_both_ids_exist(world: World) -> None:
    checked = world.run_ok("check", env={"ANTIGRAVITY_CONVERSATION_ID": "conv-coordinator"})

    assert checked["session_id"] == "ses_coordinator"
    assert "coordinator" not in checked


@pytest.mark.parametrize("backend", ["herdr", "rex"])
def test_agy_coordinator_opens_top_level_opencode(world: World, backend: str) -> None:
    opened = world.run_ok(
        "open", "--recipe", "new-change", "task", "--model", "claude-agent/sonnet#low", env=world.agy_env(backend)
    )

    session = world.state("opencode")["sessions"][opened["worker_session_id"]]
    assert "parentID" not in session
    assert session["location"]["directory"] == opened["worktree"]
    assert session["model"]["variant"] == "low"
    assert opened["coordinator_conversation_id"] == "conv-coordinator"
    create = next(call for call in world.calls() if call[:4] == ["opencode", "api", "post", "/api/session"])
    assert json.loads(create[5]) == {"title": "task"}
    handle = json.loads((world.common_dir / "handoff/task.json").read_text())
    assert handle["worker"] == {"kind": "opencode", "session_id": opened["worker_session_id"]}


@pytest.mark.parametrize("backend", ["herdr", "rex"])
def test_agy_opencode_send_diagnose_stop_remove_use_api(world: World, backend: str) -> None:
    env = world.agy_env(backend)
    opened = world.run_ok("open", "--recipe", "new-change", "task", env=env)
    world.run_ok("send", "task", stdin="brief", env=env)
    assert world.run_ok("diagnose", "task", env=env)["status"] == "idle"
    world.update_session(opened["worker_session_id"], {"running": True})
    assert world.run_ok("stop", "task", env=env)["interrupted"] is True
    assert world.run_ok("remove", "task", env=env)["session_kept"] == opened["worker_session_id"]
    assert not world.task_files.directory.exists()
    assert not any(call[0] == "agy" or call[1:2] in (["send"], ["send-key"], ["keys"]) for call in world.calls())
    assert not any("automation" in " ".join(call) for call in world.calls())


@pytest.mark.parametrize("backend", ["herdr", "rex"])
@pytest.mark.parametrize("model", [None, "claude-sonnet-5-5-high", "gemini-4-hydrogen-high"])
def test_agy_worker_opens_interactive_tui(world: World, backend: str, model: str | None) -> None:
    args = ["--model", model] if model is not None else []
    opened = world.run_ok(
        "open", "--recipe", "new-change", "feature/task", "--worker", "agy", *args, env=world.agy_env(backend)
    )

    state = world.state("agy")
    [worker] = state["workers"].values()
    argv = worker["argv"]
    assert argv == [*args, "--mode", "auto", "--settings", opened["settings_path"]]
    assert ("models" in [call[1] for call in world.calls() if call[0] == "agy"]) == (model is not None)
    assert Path(opened["statusline_path"]).is_file()
    assert json.loads(Path(opened["state_path"]).read_text())["conversation_id"] == ""
    assert "worker_session_id" not in opened
    if backend == "herdr":
        [space] = world.state("hc")["document"]["value"]["spaces"]
        assert _terminals(space["tabs"][0]["root"]) == [opened["terminal"]]
    else:
        assert world.state("rex")["windows"][opened["window_id"]]["blocks"] == [opened["block_id"]]


@pytest.mark.parametrize("model", ["sonnet", "claude-sonnet-5-5", "claude-agent/sonnet", "Claude"])
def test_agy_worker_requires_an_exact_available_model(world: World, model: str) -> None:
    result = world.run(
        "open", "--recipe", "new-change", "task", "--worker", "agy", "--model", model, env=world.agy_env()
    )

    assert result.returncode == 1
    assert "exact ID" in result.stderr
    assert not world.worktree_parent.exists()
    assert not (world.common_dir / "handoff").exists()
    assert world.git_status("show-ref", "--verify", "--quiet", "refs/heads/task") != 0


def test_opencode_coordinator_refuses_agy_worker_before_creation(world: World) -> None:
    result = world.run("open", "--recipe", "new-change", "task", "--worker", "agy")

    assert result.returncode == 1
    assert not world.worktree_parent.exists()


def test_agy_settings_overlay_without_copying_user_settings(world: World) -> None:
    path = world.root / ".gemini/antigravity-cli/settings.json"
    original = json.dumps(
        {
            "privateAccount": {"token": "private"},
            "trustedWorkspaces": ["/another"],
            "statusLine": {"enabled": False, "command": "exit 9"},
            "model": "user-default",
        }
    )
    _write(path, original)

    opened = world.run_ok("open", "--recipe", "new-change", "task", "--worker", "agy", env=world.agy_env())

    overlay = json.loads(Path(opened["settings_path"]).read_text())
    assert set(overlay) == {"trustedWorkspaces", "statusLine"}
    assert overlay["trustedWorkspaces"] == [opened["worktree"]]
    assert overlay["statusLine"]["stack_with_default"] is True
    assert path.read_text() == original


@pytest.mark.parametrize("backend", ["herdr", "rex"])
@pytest.mark.parametrize("settings", ["{", "[]", '{"statusLine":{"command":["sh"]}}'])
def test_invalid_agy_settings_refuse_before_creating_resources(world: World, backend: str, settings: str) -> None:
    path = world.root / ".gemini/antigravity-cli/settings.json"
    _write(path, settings)

    result = world.run("open", "--recipe", "new-change", "task", "--worker", "agy", env=world.agy_env(backend))

    assert result.returncode == 1
    assert str(path) in json.loads(result.stderr)["error"]
    assert result.stdout == ""
    assert not world.worktree_parent.exists()
    assert not (world.common_dir / "handoff").exists()
    assert world.git_status("show-ref", "--verify", "--quiet", "refs/heads/task") != 0
    assert path.read_text() == settings


@pytest.mark.parametrize("enabled", [True, None])
def test_agy_statusline_mirrors_before_delegating(world: World, enabled: bool | None) -> None:
    state_path = world.task_files.directory / "task.agy-state.json"
    script = world.root / "delegate with spaces.sh"
    _write(script, f"#!/bin/sh\ntest -s '{state_path}' || exit 8\ncat\n")
    statusline = {"command": f"/bin/sh '{script}'"}
    if enabled is not None:
        statusline["enabled"] = enabled
    _write(
        world.root / ".gemini/antigravity-cli/settings.json",
        json.dumps({"statusLine": statusline}),
    )
    opened = world.run_ok("open", "--recipe", "new-change", "task", "--worker", "agy", env=world.agy_env())
    payload = '{"conversation_id":"conv-test","arbitrary":"$value`code`"}\n\n'

    result = subprocess.run(
        ["/bin/sh", opened["statusline_path"]],
        input=payload,
        env={"PATH": "/usr/bin:/bin"},
        text=True,
        capture_output=True,
        check=True,
    )

    assert result.stdout == payload
    assert state_path.read_text() == payload
    assert json.loads(Path(opened["settings_path"]).read_text())["statusLine"]["stack_with_default"] is False
    assert not list(state_path.parent.glob("*.XXXXXX*"))
    assert not any(p.name.startswith(state_path.name + ".") for p in state_path.parent.iterdir())


def test_failing_statusline_delegate_does_not_fail_state_publication(world: World) -> None:
    _write(
        world.root / ".gemini/antigravity-cli/settings.json",
        json.dumps({"statusLine": {"command": "printf rendered; exit 1"}}),
    )
    opened = world.run_ok("open", "--recipe", "new-change", "task", "--worker", "agy", env=world.agy_env())
    for state in ("working", "reviewing"):
        payload = json.dumps({"conversation_id": "conv-test", "agent_state": state})
        result = subprocess.run(
            ["/bin/sh", opened["statusline_path"]],
            input=payload,
            env={"PATH": "/usr/bin:/bin"},
            text=True,
            capture_output=True,
            check=False,
        )
        assert result.returncode == 0
        assert result.stdout == "rendered"
        assert Path(opened["state_path"]).read_text() == payload


@pytest.mark.parametrize(
    "settings",
    [{}, {"statusLine": {"enabled": False, "command": "exit 8"}}, {"statusLine": True}, {"statusLine": False}],
)
def test_agy_statusline_records_without_enabled_delegate(world: World, settings: dict[str, Any]) -> None:
    _write(world.root / ".gemini/antigravity-cli/settings.json", json.dumps(settings))
    opened = world.run_ok("open", "--recipe", "new-change", "task", "--worker", "agy", env=world.agy_env())

    result = subprocess.run(
        [opened["statusline_path"]],
        input='{"agent_state":"idle"}\n',
        text=True,
        capture_output=True,
        check=True,
    )

    assert result.stdout == ""
    assert json.loads(Path(opened["state_path"]).read_text()) == {"agent_state": "idle"}


@pytest.mark.parametrize("backend", ["herdr", "rex"])
def test_agy_send_preserves_markdown_and_submits_one_line(world: World, backend: str) -> None:
    env = world.agy_env(backend)
    world.write_state("agy", {"after_send": [{"records": [_planner(1, "First report")]}]})
    world.run_ok("open", "--recipe", "new-change", "task", "--worker", "agy", env=env)
    text = "# Brief\n`code` $VAR\n\nRead the plan.\n"

    first = world.run_ok("send", "task", stdin=text, env=env)
    world.run_ok("wait", "task", env=env)
    second = world.run_ok("send", "task", stdin="Follow up", env=env)

    assert Path(first["message_path"]).read_text() == text
    assert Path(second["message_path"]).name == "msg-2.md"
    [worker] = world.state("agy")["workers"].values()
    assert worker["sent_lines"] == [
        f"Read and follow {first['message_path']}",
        f"Read and follow {second['message_path']}",
    ]
    if backend == "rex":
        submissions = [call for call in world.calls() if call[:2] == ["rex", "send-key"]]
        assert [call[-1] for call in submissions] == ["enter", "enter"]
    else:
        assert len([call for call in world.calls() if call[:2] == ["hc", "send"]]) == 2


@pytest.mark.parametrize("backend", ["herdr", "rex"])
@pytest.mark.parametrize("mode", ["NORMAL", "INSERT", "VISUAL", "VISUAL LINE"])
def test_agy_vim_send_refuses_before_receipt_or_terminal_input(world: World, backend: str, mode: str) -> None:
    env = world.agy_env(backend)
    world.write_state("agy", {"launch_payload": {"vim": {"mode": mode}}})
    world.run_ok("open", "--recipe", "new-change", "task", "--worker", "agy", env=env)

    result = world.run("send", "task", stdin="A", env=env)

    assert result.returncode == 1
    assert "Vim mode" in result.stderr
    assert not world.task_files.receipt_path.exists()
    assert (world.task_files.directory / "task-messages/msg-1.md").read_text() == "A"
    assert not any(call[:2] in (["hc", "send"], ["rex", "send"]) for call in world.calls())


@pytest.mark.parametrize("backend", ["herdr", "rex"])
def test_agy_vim_followup_keeps_previous_receipt_without_typing(world: World, backend: str) -> None:
    env = world.agy_env(backend)
    world.write_state("agy", {"after_send": [{"records": [_planner(1, "A report")]}]})
    opened = world.run_ok("open", "--recipe", "new-change", "task", "--worker", "agy", env=env)
    world.run_ok("send", "task", stdin="A", env=env)
    world.run_ok("wait", "task", env=env)
    previous = world.task_files.receipt_path.read_text()
    world.update_agy(opened, {"vim": {"mode": "NORMAL"}})

    result = world.run("send", "task", stdin="B", env=env)

    assert result.returncode == 1
    assert "Vim mode" in result.stderr
    assert world.task_files.receipt_path.read_text() == previous
    [worker] = world.state("agy")["workers"].values()
    assert len(worker["sent_lines"]) == 1


@pytest.mark.parametrize("backend", ["herdr", "rex"])
def test_agy_vim_stop_refuses_unverified_editor_cancellation(world: World, backend: str) -> None:
    env = world.agy_env(backend)
    world.write_state("agy", {"launch_payload": {"agent_state": "working", "vim": {"mode": "NORMAL"}}})
    world.run_ok("open", "--recipe", "new-change", "task", "--worker", "agy", env=env)

    result = world.run("stop", "task", env=env)

    assert result.returncode == 1
    assert "Vim mode prevents verified interruption" in result.stderr
    assert not any(call[-1] == "ctrl+c" for call in world.calls())


def test_agy_send_refuses_known_confirmation(world: World) -> None:
    world.write_state("agy", {"launch_payload": {"agent_state": "tool_use", "tool_confirmation_pending": True}})
    world.run_ok("open", "--recipe", "new-change", "task", "--worker", "agy", env=world.agy_env())

    result = world.run("send", "task", stdin="brief", env=world.agy_env())

    assert result.returncode == 1
    assert "blocked" in result.stderr
    assert "kept message" in result.stderr
    assert (world.task_files.directory / "task-messages/msg-1.md").read_text() == "brief"
    assert not any(call[:2] == ["hc", "send"] for call in world.calls())


@pytest.mark.parametrize(
    ("payload", "status"),
    [
        ({}, "idle"),
        ({"agent_state": "working"}, "running"),
        ({"agent_state": "tool_use"}, "running"),
        ({"agent_state": "reviewing"}, "blocked"),
        ({"agent_state": "error"}, "failed"),
        ({"agent_state": "working", "tool_confirmation_pending": True}, "blocked"),
        ({"subagents": [{"conversation_id": "child", "tool_confirmation_pending": True}]}, "blocked"),
    ],
)
def test_agy_diagnose_maps_live_state(world: World, payload: dict[str, Any], status: str) -> None:
    world.write_state("agy", {"launch_payload": {"conversation_id": "conv-1", **payload}})
    world.run_ok("open", "--recipe", "new-change", "task", "--worker", "agy", env=world.agy_env())

    diagnosed = world.run_ok("diagnose", "task", env=world.agy_env())

    assert diagnosed["status"] == status
    assert diagnosed["conversation_id"] == "conv-1"
    assert "agent_state" in diagnosed


def _planner(step: int, text: str, tools: list[str] | None = None) -> dict[str, Any]:
    return {
        "step_index": step,
        "source": "MODEL",
        "type": "PLANNER_RESPONSE",
        "status": "DONE",
        "content": text,
        "tool_calls": tools or [],
    }


@pytest.mark.parametrize("backend", ["herdr", "rex"])
def test_wait_agy_returns_short_turn_report(world: World, backend: str) -> None:
    env = world.agy_env(backend)
    world.write_state(
        "agy",
        {
            "launch_payload": {"conversation_id": "conv-1"},
            "launch_records": [_planner(1, "Old report")],
            "after_send": [
                {"payload": {"agent_state": "idle"}},
                {"records": [_planner(2, "Tool prose", ["read_file"])]},
                {"records": [_planner(3, "Finished report")]},
            ],
        },
    )
    world.run_ok("open", "--recipe", "new-change", "task", "--worker", "agy", env=env)
    world.run_ok("send", "task", stdin="new task", env=env)

    result = world.run_ok("wait", "task", env=env)

    assert result["kind"] == "completed"
    assert result["report"] == "Finished report"
    assert world.run_ok("wait", "task", env=env)["report"] == "Finished report"
    receipt = json.loads(world.task_files.receipt_path.read_text())
    assert receipt["step_index"] == 1


@pytest.mark.parametrize("backend", ["herdr", "rex"])
def test_wait_agy_initial_turn_binds_conversation(world: World, backend: str) -> None:
    env = world.agy_env(backend)
    world.write_state("agy", {"after_send": [{"records": [_planner(0, "First report")]}]})
    world.run_ok("open", "--recipe", "new-change", "task", "--worker", "agy", env=env)
    sent = world.run_ok("send", "task", stdin="first brief", env=env)
    assert "conversation_id" not in sent

    result = world.run_ok("wait", "task", env=env)

    assert result["kind"] == "completed"
    assert result["report"] == "First report"
    assert result["conversation_id"] == "conv-1"
    resolved = json.loads(
        Path(sent["message_path"]).with_name(f"msg-1.{sent['handoff_message_id']}.result.json").read_text()
    )
    assert resolved["turn"]["kind"] == "agy"
    assert resolved["turn"]["conversation_id"] == "conv-1"


@pytest.mark.parametrize("backend", ["herdr", "rex"])
@pytest.mark.parametrize("other_conversation", ["other", ""])
def test_wait_agy_initial_block_keeps_conversation_identity_across_cli_calls(
    world: World, backend: str, other_conversation: str
) -> None:
    env = world.agy_env(backend)
    world.write_state("agy", {"after_send": [{"payload": {"agent_state": "reviewing"}}]})
    opened = world.run_ok("open", "--recipe", "new-change", "task", "--worker", "agy", env=env)
    sent = world.run_ok("send", "task", stdin="first brief", env=env)
    assert "conversation_id" not in sent

    blocked = world.run_ok("wait", "task", env=env)

    assert blocked["kind"] == "blocked"
    assert blocked["conversation_id"] == "conv-1"
    binding_path = Path(sent["message_path"]).with_name(f"msg-1.{sent['handoff_message_id']}.binding.json")
    assert json.loads(binding_path.read_text())["conversation_id"] == "conv-1"
    world.update_agy(opened, {"conversation_id": other_conversation, "agent_state": "idle"})
    changed = world.run_ok("wait", "task", env=env)
    assert changed["kind"] == "failed"
    assert changed["error"] == "agy conversation changed since send"
    stopped = world.run("stop", "task", env=env)
    assert stopped.returncode == 1
    assert "conversation changed since send" in stopped.stderr
    assert not any(call[-1] == "ctrl+c" for call in world.calls())
    assert Path(opened["worktree"]).is_dir()


@pytest.mark.parametrize("backend", ["herdr", "rex"])
@pytest.mark.parametrize("initial_pending", [0, 1])
def test_wait_agy_completes_after_observed_activity_and_queue_clear(
    world: World, backend: str, initial_pending: int
) -> None:
    env = world.agy_env(backend)
    world.write_state(
        "agy",
        {
            "after_send": [
                {"payload": {"agent_state": "working", "pending_input_count": initial_pending}},
                {"payload": {"agent_state": "idle", "pending_input_count": 1}},
                {"payload": {"agent_state": "idle", "pending_input_count": 0}},
            ]
        },
    )
    world.run_ok("open", "--recipe", "new-change", "task", "--worker", "agy", env=env)
    world.run_ok("send", "task", stdin="A", env=env)

    result = world.run_ok("wait", "task", env=env)

    assert result["kind"] == "completed"
    assert result["report"] is None


@pytest.mark.parametrize("backend", ["herdr", "rex"])
@pytest.mark.parametrize("settle", ["wait", "stop", "remove"])
def test_cancelled_agy_confirmation_settles_across_cli_calls(world: World, backend: str, settle: str) -> None:
    env = world.agy_env(backend)
    world.write_state("agy", {"after_send": [{"payload": {"agent_state": "reviewing"}}]})
    opened = world.run_ok("open", "--recipe", "new-change", "task", "--worker", "agy", env=env)
    world.run_ok("send", "task", stdin="A", env=env)
    assert world.run_ok("wait", "task", env=env)["kind"] == "blocked"
    world.update_agy(opened, {"agent_state": "idle"})

    result = world.run_ok(settle, "task", env=env)

    if settle == "remove":
        assert not Path(opened["worktree"]).exists()
    else:
        completed = result if settle == "wait" else world.run_ok("wait", "task", env=env)
        assert completed["kind"] == "completed"
        assert completed["report"] is None
        world.run_ok("send", "task", stdin="B", env=env)


@pytest.mark.parametrize("backend", ["herdr", "rex"])
@pytest.mark.parametrize(
    ("other", "worker"),
    [
        ("task.agy-settings", "agy"),
        ("task.agy-state", "agy"),
        ("task.wait", "agy"),
        ("task.wait", "opencode"),
        ("task.wait.results/other", "opencode"),
    ],
)
def test_worker_auxiliary_files_cannot_overwrite_another_handle(
    world: World, backend: str, other: str, worker: str
) -> None:
    env = world.agy_env(backend)
    world.run_ok("open", "--recipe", "new-change", other, env=env)
    other_handle = world.common_dir / "handoff" / f"{other}.json"
    original = other_handle.read_text()

    world.run_ok("open", "--recipe", "new-change", "task", "--worker", worker, env=env)
    world.run_ok("send", "task", stdin="A", env=env)

    assert other_handle.read_text() == original
    world.run_ok("diagnose", other, env=env)
    world.run_ok("remove", other, env=env)
    assert not other_handle.exists()
    assert (world.common_dir / "handoff/task.json").is_file()


@pytest.mark.parametrize("backend", ["herdr", "rex"])
@pytest.mark.parametrize(
    ("update", "kind"),
    [
        ({"payload": {"tool_confirmation_pending": True}}, "blocked"),
        ({"payload": {"agent_state": "reviewing"}}, "blocked"),
        ({"payload": {"subagents": [{"tool_confirmation_pending": True}]}}, "blocked"),
        ({"payload": {"agent_state": "error"}}, "failed"),
        ({"payload": {"agent_state": "working"}, "exit": {"code": 1}}, "exited"),
    ],
)
def test_wait_agy_returns_blocked_failed_or_exited(
    world: World, backend: str, update: dict[str, Any], kind: str
) -> None:
    env = world.agy_env(backend)
    world.write_state("agy", {"after_send": [update]})
    world.run_ok("open", "--recipe", "new-change", "task", "--worker", "agy", env=env)
    world.run_ok("send", "task", stdin="brief", env=env)

    assert world.run_ok("wait", "task", env=env)["kind"] == kind


def test_wait_opencode_returns_completed_report(world: World) -> None:
    opened = world.run_ok("open", "--recipe", "new-change", "task", env=world.agy_env())
    opencode = world.state("opencode")
    opencode["after_send"] = [
        {"running": False},
        {"running": True, "inbox": []},
        {
            "running": False,
            "outcome": "succeeded",
            "time": {"idle": 10},
            "messages": [
                {
                    "id": "assistant-new",
                    "time": {"completed": 10},
                    "content": [{"type": "text", "text": "Done"}],
                }
            ],
        },
    ]
    world.write_state("opencode", opencode)
    world.run_ok("send", "task", stdin="brief", env=world.agy_env())

    result = world.run_ok("wait", "task", env=world.agy_env())

    assert result["kind"] == "completed"
    assert result["report"] == "Done"
    assert result["worker"]["session_id"] == opened["worker_session_id"]


@pytest.mark.parametrize("backend", ["herdr", "rex"])
def test_external_opencode_stop_preserves_unobserved_completed_report(world: World, backend: str) -> None:
    env = world.agy_env(backend)
    opened = world.run_ok("open", "--recipe", "new-change", "task", env=env)
    world.run_ok("send", "task", stdin="A", env=env)
    world.update_session(
        opened["worker_session_id"],
        {
            "running": False,
            "outcome": "succeeded",
            "inbox": [],
            "time": {"idle": 10},
            "messages": [
                {
                    "id": "assistant-new",
                    "time": {"completed": 10},
                    "finish": "stop",
                    "content": [{"type": "text", "text": "A report"}],
                }
            ],
        },
    )

    assert world.run_ok("stop", "task", env=env)["interrupted"] is False
    result = world.run_ok("wait", "task", env=env)

    assert result["kind"] == "completed"
    assert result["report"] == "A report"


@pytest.mark.parametrize("backend", ["herdr", "rex"])
def test_opencode_wait_waits_for_background_review_and_parent_continuation(world: World, backend: str) -> None:
    env = world.agy_env(backend)
    opened = world.run_ok("open", "--recipe", "new-change", "task", env=env)
    worker = opened["worker_session_id"]
    world.run_ok("send", "task", stdin="A", env=env)
    intermediate = {
        "id": "intermediate",
        "time": {"completed": 10},
        "content": [{"type": "text", "text": "Intermediate"}],
    }
    final = {"id": "final", "time": {"completed": 20}, "content": [{"type": "text", "text": "Final after review"}]}
    world.update_session(
        worker,
        {
            "running": False,
            "outcome": "succeeded",
            "time": {"idle": 10},
            "messages": [intermediate],
            "observations": [
                {"running": False},
                {"running": False},
                {"running": False},
                {"running": False, "inbox": [{"id": "review-result"}]},
                {"running": True, "inbox": [], "time": {"busy": 16, "idle": 10}},
                {"running": False, "time": {"busy": 16, "idle": 20}, "messages": [final]},
            ],
        },
    )
    world.add_subagent(
        worker,
        "ses-reviewer",
        {
            "running": True,
            "inbox": [],
            "observations": [
                {"running": True},
                {"running": False, "inbox": [{"id": "queued-review"}]},
                {"running": False, "inbox": [], "time": {"idle": 15}},
            ],
        },
    )

    result = world.run_ok("wait", "task", env=env)

    assert result["kind"] == "completed"
    assert result["report"] == "Final after review"


def test_wait_opencode_does_not_complete_from_a_tool_step_after_stale_active_read(world: World) -> None:
    opened = world.run_ok("open", "--recipe", "new-change", "task", env=world.agy_env())
    worker = opened["worker_session_id"]
    world.update_session(worker, {"time": {"busy": 0, "idle": 1}, "outcome": "succeeded"})
    state = world.state("opencode")
    state["after_send"] = [
        {
            "running": True,
            "inbox": [],
            "time": {"busy": 5, "idle": 1},
            "messages": [
                {
                    "id": "tool-step",
                    "finish": "tool-calls",
                    "time": {"completed": 6},
                    "content": [{"type": "text", "text": "Calling a tool"}],
                }
            ],
        },
        {"running": True},
        {
            "running": False,
            "time": {"busy": 5, "idle": 10},
            "messages": [
                {
                    "id": "final-step",
                    "finish": "stop",
                    "time": {"completed": 9},
                    "content": [{"type": "text", "text": "Final report"}],
                }
            ],
        },
    ]
    world.write_state("opencode", state)
    world.run_ok("send", "task", stdin="brief", env=world.agy_env())
    state = world.state("opencode")
    state["active_reads"] = [{}, {worker: {"type": "running"}}, {}]
    world.write_state("opencode", state)

    result = world.run_ok("wait", "task", env=world.agy_env())

    assert result["kind"] == "completed"
    assert result["report"] == "Final report"
    assert result["time"] == {"busy": 5, "idle": 10}


@pytest.mark.parametrize("request_kind", ["permission", "form"])
@pytest.mark.parametrize("requester", ["worker", "subagent"])
def test_wait_opencode_returns_worker_or_subagent_block(world: World, request_kind: str, requester: str) -> None:
    opened = world.run_ok("open", "--recipe", "new-change", "task", env=world.agy_env())
    worker = opened["worker_session_id"]
    fields = {"running": True, request_kind: [{"id": "request-1", "title": "Which?"}]}
    if requester == "worker":
        world.update_session(worker, fields)
    else:
        world.add_subagent(worker, "ses_reviewer", fields)

    result = world.run_ok("wait", "task", env=world.agy_env())

    assert result["kind"] == "blocked"
    assert "request-1" in json.dumps(result)
    assert not any(call[3:4] == [f"/api/experimental/session/{worker}/wait"] for call in world.calls())


@pytest.mark.parametrize("outcome", ["failed", "interrupted", "missing"])
def test_wait_opencode_returns_failure_or_missing_session(world: World, outcome: str) -> None:
    opened = world.run_ok("open", "--recipe", "new-change", "task", env=world.agy_env())
    if outcome == "missing":
        state = world.state("opencode")
        del state["sessions"][opened["worker_session_id"]]
        world.write_state("opencode", state)
    else:
        world.update_session(opened["worker_session_id"], {"outcome": outcome})

    result = world.run_ok("wait", "task", env=world.agy_env())

    assert result["kind"] == ("exited" if outcome == "missing" else "failed")


def test_agy_watch_directs_coordinator_to_wait(world: World) -> None:
    world.run_ok("open", "--recipe", "new-change", "task", env=world.agy_env())

    result = world.run("watch", "task", env=world.agy_env())

    assert result.returncode == 1
    assert "background command" in result.stderr
    assert not any("automation" in " ".join(call) for call in world.calls())


@pytest.mark.parametrize("backend", ["herdr", "rex"])
def test_agy_stop_interrupts_without_closing_or_resubmitting(world: World, backend: str) -> None:
    env = world.agy_env(backend)
    world.write_state("agy", {"launch_payload": {"agent_state": "working"}})
    opened = world.run_ok("open", "--recipe", "new-change", "task", "--worker", "agy", env=env)

    assert world.run_ok("stop", "task", env=env)["interrupted"] is True
    assert world.run_ok("stop", "task", env=env)["interrupted"] is False
    assert Path(opened["worktree"]).exists()
    assert len([call for call in world.calls() if call[-1] == "ctrl+c"]) == 1
    assert not any(call[:2] in (["rex", "send"], ["hc", "send"]) for call in world.calls())


@pytest.mark.parametrize("backend", ["herdr", "rex"])
@pytest.mark.parametrize("command", [["stop"], ["remove"], ["remove", "--force"]])
@pytest.mark.parametrize(
    "background",
    [
        {"subagents": [{"name": "reviewer", "status": "running"}]},
        {"subagents": [{"name": "reviewer"}]},
        {"task_count": 1},
    ],
)
def test_agy_cleanup_refuses_idle_parent_with_background_work(
    world: World, backend: str, command: list[str], background: dict[str, Any]
) -> None:
    env = world.agy_env(backend)
    world.write_state("agy", {"launch_payload": {"agent_state": "idle", **background}})
    opened = world.run_ok("open", "--recipe", "new-change", "task", "--worker", "agy", env=env)

    refused = world.run(*command, "task", env=env)

    assert refused.returncode == 1
    assert "subagents/background tasks" in refused.stderr
    assert not any(call[-1] == "ctrl+c" for call in world.calls())
    assert not any(call[:3] == ["gh", "pr", "list"] for call in world.calls())
    assert Path(opened["worktree"]).is_dir()
    world.update_agy(opened, {"subagents": [{"status": "completed"}], "task_count": 0})
    world.run_ok("remove", "task", env=env)
    assert not Path(opened["worktree"]).exists()


@pytest.mark.parametrize("backend", ["herdr", "rex"])
@pytest.mark.parametrize("command", ["stop", "remove"])
def test_agy_subagent_appearing_during_interruption_prevents_cleanup(world: World, backend: str, command: str) -> None:
    env = world.agy_env(backend)
    world.write_state(
        "agy",
        {
            "launch_payload": {"agent_state": "working"},
            "after_interrupt": {"subagents": [{"status": "running"}]},
        },
    )
    opened = world.run_ok("open", "--recipe", "new-change", "task", "--worker", "agy", env=env)

    result = world.run(command, "task", env=env)

    assert result.returncode == 1
    assert "subagents/background tasks" in result.stderr
    assert not any(call[:3] == ["gh", "pr", "list"] for call in world.calls())
    assert Path(opened["worktree"]).is_dir()


@pytest.mark.parametrize("backend", ["herdr", "rex"])
def test_agy_wait_observes_background_subagents_until_completed(world: World, backend: str) -> None:
    env = world.agy_env(backend)
    world.write_state(
        "agy",
        {
            "after_send": [
                {"payload": {"agent_state": "idle", "subagents": [{"status": "running"}]}},
                {"payload": {"agent_state": "idle", "subagents": [{"status": "completed"}]}},
            ]
        },
    )
    world.run_ok("open", "--recipe", "new-change", "task", "--worker", "agy", env=env)
    world.run_ok("send", "task", stdin="A", env=env)

    result = world.run_ok("wait", "task", env=env)

    assert result["kind"] == "completed"
    assert result["subagents"] == [{"status": "completed"}]


@pytest.mark.parametrize("backend", ["herdr", "rex"])
@pytest.mark.parametrize(
    "fields",
    [
        {"agent_state": "working"},
        {"agent_state": "tool_use"},
        {"agent_state": "idle", "pending_input_count": 1},
        {"agent_state": "working", "pending_input_count": 1},
    ],
)
def test_agy_busy_followup_keeps_message_and_receipt_without_typing(
    world: World, backend: str, fields: dict[str, Any]
) -> None:
    env = world.agy_env(backend)
    world.write_state("agy", {"after_send": [{"records": [_planner(1, "First report")]}]})
    opened = world.run_ok("open", "--recipe", "new-change", "task", "--worker", "agy", env=env)
    world.run_ok("send", "task", stdin="first brief", env=env)
    world.run_ok("wait", "task", env=env)
    receipt_path = world.task_files.receipt_path
    receipt = receipt_path.read_text()
    world.update_agy(opened, fields)

    result = world.run("send", "task", stdin="follow-up", env=env)

    assert result.returncode == 1
    assert "delivery requires idle" in result.stderr
    assert receipt_path.read_text() == receipt
    assert (world.task_files.directory / "task-messages/msg-2.md").read_text() == "follow-up"
    [worker] = world.state("agy")["workers"].values()
    assert len(worker["sent_lines"]) == 1


@pytest.mark.parametrize("backend", ["herdr", "rex"])
@pytest.mark.parametrize("command", [["send"], ["stop"], ["remove"], ["remove", "--force"]])
def test_agy_stale_idle_pending_turn_refuses_input_and_cleanup(world: World, backend: str, command: list[str]) -> None:
    env = world.agy_env(backend)
    opened = world.run_ok("open", "--recipe", "new-change", "task", "--worker", "agy", env=env)
    world.run_ok("send", "task", stdin="first", env=env)
    receipt_path = world.task_files.receipt_path
    receipt = receipt_path.read_text()

    result = world.run(*command, "task", stdin="overlapping", env=env)

    assert result.returncode == 1
    assert "pending" in result.stderr
    assert receipt_path.read_text() == receipt
    [worker] = world.state("agy")["workers"].values()
    assert len(worker["sent_lines"]) == 1
    assert Path(opened["worktree"]).is_dir()
    assert Path(opened["settings_path"]).is_file()
    assert (world.common_dir / "handoff/task.json").is_file()
    assert not any(call[-1] == "ctrl+c" for call in world.calls())
    assert not any(call[:3] == ["gh", "pr", "list"] for call in world.calls())


@pytest.mark.parametrize("backend", ["herdr", "rex"])
@pytest.mark.parametrize("command", [["stop"], ["remove"], ["remove", "--force"]])
@pytest.mark.parametrize("agent_state", ["idle", "working"])
def test_agy_stop_remove_refuse_queued_inputs_before_any_effect(
    world: World, backend: str, command: list[str], agent_state: str
) -> None:
    env = world.agy_env(backend)
    world.write_state("agy", {"launch_payload": {"agent_state": agent_state, "pending_input_count": 1}})
    opened = world.run_ok("open", "--recipe", "new-change", "task", "--worker", "agy", env=env)
    world.add_extra_panes(opened)

    result = world.run(*command, "task", env=env)

    assert result.returncode == 1
    assert "clear them in its pane" in result.stderr
    assert Path(opened["worktree"]).is_dir()
    assert Path(opened["settings_path"]).is_file()
    assert (world.common_dir / "handoff/task.json").is_file()
    assert not any(call[-1] == "ctrl+c" for call in world.calls())
    assert not any(call[:3] == ["gh", "pr", "list"] for call in world.calls())
    assert not any(
        call[:2] in (["hc", "kill"], ["hc", "rm"]) or call[:3] == ["rex", "window", "close"] for call in world.calls()
    )


@pytest.mark.parametrize("backend", ["herdr", "rex"])
@pytest.mark.parametrize("command", ["stop", "remove"])
def test_agy_queue_cleared_in_pane_allows_stop_or_remove(world: World, backend: str, command: str) -> None:
    env = world.agy_env(backend)
    world.write_state("agy", {"launch_payload": {"agent_state": "working", "pending_input_count": 1}})
    opened = world.run_ok("open", "--recipe", "new-change", "task", "--worker", "agy", env=env)
    assert world.run(command, "task", env=env).returncode == 1
    world.update_agy(opened, {"pending_input_count": 0})

    result = world.run_ok(command, "task", env=env)

    assert result["interrupted"]
    if command == "remove":
        assert not Path(opened["worktree"]).exists()
    else:
        assert Path(opened["worktree"]).is_dir()


@pytest.mark.parametrize("backend", ["herdr", "rex"])
@pytest.mark.parametrize("command", ["stop", "remove"])
def test_agy_queue_after_interrupt_refuses_before_git_checks(world: World, backend: str, command: str) -> None:
    env = world.agy_env(backend)
    world.write_state(
        "agy",
        {
            "launch_payload": {"agent_state": "working"},
            "after_interrupt": {"pending_input_count": 1},
        },
    )
    opened = world.run_ok("open", "--recipe", "new-change", "task", "--worker", "agy", env=env)

    result = world.run(command, "task", env=env)

    assert result.returncode == 1
    assert "clear them in its pane" in result.stderr
    assert len([call for call in world.calls() if call[-1] == "ctrl+c"]) == 1
    assert not any(call[:3] == ["gh", "pr", "list"] for call in world.calls())
    assert Path(opened["worktree"]).is_dir()
    assert Path(opened["settings_path"]).is_file()


@pytest.mark.parametrize("backend", ["herdr", "rex"])
def test_agy_remove_preserves_git_safety_and_cleans_owned_files(world: World, backend: str) -> None:
    env = world.agy_env(backend)
    world.write_state("agy", {"after_send": [{"records": [_planner(1, "First report")]}]})
    opened = world.run_ok("open", "--recipe", "new-change", "task", "--worker", "agy", env=env)
    sent = world.run_ok("send", "task", stdin="brief", env=env)
    world.run_ok("wait", "task", env=env)
    _write(Path(opened["worktree"]) / ".agents/implementation-notes/task.md", "notes")
    [worker] = world.state("agy")["workers"].values()
    transcript = Path(worker["payload"]["transcript_path"])

    removed = world.run_ok("remove", "task", env=env)

    assert removed["copied_notes"] == [".agents/implementation-notes/task.md"]
    assert (world.checkout / ".agents/implementation-notes/task.md").read_text() == "notes"
    for path in [opened["settings_path"], opened["statusline_path"], opened["state_path"], sent["message_path"]]:
        assert not Path(path).exists()
    assert not world.task_files.directory.exists()
    assert not Path(opened["worktree"]).exists()
    assert transcript.is_file()
    assert not any("automation" in " ".join(call) for call in world.calls())


@pytest.mark.parametrize("backend", ["herdr", "rex"])
@pytest.mark.parametrize("worker", ["opencode", "agy"])
@pytest.mark.parametrize("refusal", ["commits", "dirty", "untracked"])
def test_remove_with_extra_panes_refuses_lost_work(world: World, backend: str, worker: str, refusal: str) -> None:
    env = world.agy_env(backend) if worker == "agy" else world.rex_env() if backend == "rex" else {}
    world.write_state("agy", {"launch_payload": {"agent_state": "working"}})
    opened = world.run_ok("open", "--recipe", "new-change", "task", "--worker", worker, env=env)
    world.add_extra_panes(opened)
    if refusal == "commits":
        world.commit_in(Path(opened["worktree"]))
    elif refusal == "dirty":
        _write(Path(opened["worktree"]) / "README.md", "dirty")
    else:
        _write(Path(opened["worktree"]) / "untracked.txt", "untracked")
    before = world.state("rex")["windows"] if backend == "rex" else world.state("hc")

    result = world.run("remove", "task", env=env)

    assert result.returncode == 1
    assert Path(opened["worktree"]).exists()
    assert (world.common_dir / "handoff/task.json").is_file()
    assert world.git_status("show-ref", "--verify", "--quiet", "refs/heads/task") == 0
    assert not any(
        call[:2] in (["hc", "kill"], ["hc", "rm"]) or call[:3] == ["rex", "window", "close"] for call in world.calls()
    )
    if backend == "rex":
        assert set(world.state("rex")["windows"]) == set(before)
        assert world.state("rex")["windows"][opened["window_id"]]["blocks"] == before[opened["window_id"]]["blocks"]
    else:
        assert world.state("hc")["document"] == before["document"]
        assert set(world.state("hc")["terminals"]) == set(before["terminals"])
    if worker == "agy":
        assert Path(opened["settings_path"]).exists()
        assert len([call for call in world.calls() if call[-1] == "ctrl+c"]) == 1
    else:
        assert opened["worker_session_id"] in world.state("opencode")["sessions"]
    if refusal != "commits":
        world.run_ok("remove", "task", "--force", env=env)
        assert not Path(opened["worktree"]).exists()
    else:
        assert world.run("remove", "task", "--force", env=env).returncode == 1


def test_partial_agy_open_or_send_reports_kept_resources(world: World) -> None:
    world.write_state("hc", {**world.state("hc"), "document": {"value": {"unknown": []}, "version": 1}})
    failed = world.run("open", "--recipe", "new-change", "task", "--worker", "agy", env=world.agy_env())
    assert failed.returncode == 1
    assert "agy settings" in failed.stderr and "Herdr terminal" in failed.stderr
    assert not (world.common_dir / "handoff/task.json").exists()


def test_partial_rex_send_does_not_retry_enter(world: World) -> None:
    world.run_ok("open", "--recipe", "new-change", "task", "--worker", "agy", env=world.agy_env("rex"))
    world.write_state("rex", {**world.state("rex"), "enter_error": "Enter refused"})

    result = world.run("send", "task", stdin="brief", env=world.agy_env("rex"))

    assert result.returncode == 1
    assert "text was typed" in result.stderr
    assert (world.task_files.directory / "task-messages/msg-1.md").is_file()
    assert len([call for call in world.calls() if call[-1] == "enter"]) == 1


def test_uv_script_entrypoint(world: World) -> None:
    script = Path(__file__).parents[1] / "handoff.py"

    result = subprocess.run(
        ["uv", "run", "--no-project", "--script", str(script), "check"],
        cwd=world.checkout,
        env=world.env(world.agy_env()),
        capture_output=True,
        text=True,
        check=True,
    )

    assert json.loads(result.stdout)["coordinator"] == "agy"


@pytest.mark.parametrize(
    ("argv", "parent_id", "success"),
    [
        (["--session", "ses-test"], None, True),
        (["--session", "ses-test", "--model", "claude-agent/sonnet"], None, False),
        (["--session", "ses-test"], "ses_coordinator", False),
        (["mini", "--session", "ses-test", "--model", "claude-agent/sonnet#low"], "ses_coordinator", True),
        (["--session", "ses-missing"], None, False),
    ],
)
def test_fake_opencode_attachment_contract(world: World, argv: list[str], parent_id: str | None, success: bool) -> None:
    world.write_state(
        "opencode",
        {"sessions": {"ses-test": {"parentID": parent_id, "model": {"providerID": "claude-agent", "id": "sonnet"}}}},
    )
    fake = Path(__file__).parent / "fakes/opencode"

    result = subprocess.run([str(fake), *argv], env=world.env(), capture_output=True, text=True, check=False)

    assert (result.returncode == 0) == success
    assert len(world.state("opencode").get("attachments", [])) == int(success)


@pytest.mark.parametrize("coordinator", ["opencode", "agy"])
def test_model_selection_failure_keeps_session_without_attaching(world: World, coordinator: str) -> None:
    world.write_state("opencode", {**world.state("opencode"), "model_error": "model selection refused"})

    result = world.run(
        "open",
        "--recipe",
        "new-change",
        "task",
        "--model",
        "claude-agent/sonnet#low",
        env=world.agy_env() if coordinator == "agy" else {},
    )

    assert result.returncode == 1
    assert "model selection refused" in result.stderr
    assert "OpenCode session" in result.stderr
    assert len(world.state("opencode")["sessions"]) == 2
    assert world.state("opencode").get("attachments", []) == []
    assert list(world.state("hc")["terminals"]) == ["t1"]
    assert not (world.common_dir / "handoff/task.json").exists()


def test_open_adds_a_row_with_only_repository_metadata_and_keeps_the_issue_text(world: World) -> None:
    world.configure_tracker({"5": "Active handoffs.\n\n## Done\n- older work\n"})

    opened = world.run_ok("open", "--recipe", "new-change", "--issue", "3", "feature/task")

    assert opened["tracker"] == {"issue": 5, "kind": "synced"}
    assert world.tracked() == [("feature/task", "new-change", None, 3, "design")]
    body = world.issue_body()
    assert body.startswith("Active handoffs.\n\n## Done\n- older work\n\n")
    private = [opened["worktree"], str(world.root), opened["worker_session_id"], opened["coordinator_session_id"]]
    private += [f"`{opened['terminal']}`", opened["space_id"], "ses_", "herdr"]
    assert [value for value in private if value in body] == []


def test_tracker_issue_variable_overrides_tracker_json(world: World) -> None:
    world.configure_tracker({"5": "", "9": ""})

    opened = world.run_ok("open", "--recipe", "research-issue", "task", env={"HANDOFF_TRACKER_ISSUE": "9"})

    assert opened["tracker"] == {"issue": 9, "kind": "synced"}
    assert world.tracked(9) == [("task", "research-issue", None, None, "research")]
    assert world.issue_body(5) == ""


def test_without_a_tracking_issue_open_track_and_remove_touch_no_issue(world: World) -> None:
    opened = world.run_ok("open", "--recipe", "new-change", "task")
    tracked = world.run_ok("track", "task", "--stage", "implementing")
    removed = world.run_ok("remove", "task")

    assert opened["tracker"] == tracked["tracker"] == removed["tracker"] == {"kind": "disabled"}
    assert [call for call in world.calls() if call[:2] == ["gh", "issue"]] == []


def test_open_keeps_its_worker_when_the_tracking_issue_cannot_be_read(world: World) -> None:
    world.configure_tracker({})

    opened = world.run_ok("open", "--recipe", "new-change", "task")

    assert opened["tracker"]["kind"] == "failed"
    assert "Could not resolve to an issue" in opened["tracker"]["error"]
    assert (world.common_dir / "handoff/task.json").exists()
    assert Path(opened["worktree"]).is_dir()


def test_open_pr_tracks_the_pr_and_issue(world: World) -> None:
    world.push_branch_to_origin("task")
    world.write_state("gh", {"prs": {"7": world.pr("task")}})
    world.configure_tracker({"5": ""})

    world.run_ok("open", "--pr", "7", "--recipe", "continue-pr", "--issue", "3")

    assert world.tracked() == [("task", "continue-pr", 7, 3, "design")]


@pytest.mark.parametrize(
    ("args", "refusal"),
    [
        (["--pr", "7", "--recipe", "new-change"], "new-change starts a new branch"),
        (["--pr", "7", "--recipe", "research-issue"], "research-issue starts a new branch"),
        (["task", "--recipe", "continue-pr"], "continue-pr opens an existing PR"),
        (["task", "--recipe", "research-pr"], "research-pr opens an existing PR"),
    ],
)
def test_open_refuses_a_recipe_that_does_not_fit_its_target_before_creating_anything(
    world: World, args: list[str], refusal: str
) -> None:
    world.push_branch_to_origin("task")
    world.write_state("gh", {"prs": {"7": world.pr("task")}})
    world.configure_tracker({"5": ""})

    result = world.run("open", *args)

    assert result.returncode == 1
    assert refusal in json.loads(result.stderr)["error"]
    assert [call for call in world.calls() if call[0] == "gh"] == []
    assert world.git_status("show-ref", "--verify", "--quiet", "refs/heads/task") != 0
    assert not world.worktree_parent.exists()


def test_track_updates_the_row_and_keeps_other_rows(world: World) -> None:
    world.configure_tracker({"5": ""})
    world.run_ok("open", "--recipe", "new-change", "task")
    world.run_ok("open", "--recipe", "research-issue", "--issue", "8", "other")

    tracked = world.run_ok("track", "task", "--pr", "42", "--stage", "in-review")

    assert tracked["tracker"] == {"issue": 5, "kind": "synced"}
    assert tracked["entry"]["pr"] == 42
    assert world.tracked() == [
        ("task", "new-change", 42, None, "in-review"),
        ("other", "research-issue", None, 8, "research"),
    ]


def test_track_adds_a_missing_row_only_with_a_recipe(world: World) -> None:
    world.configure_tracker({})
    world.run_ok("open", "--recipe", "new-change", "task")
    world.set_issues({"5": "Active handoffs.\n"})

    refused = world.run("track", "task", "--stage", "implementing")
    world.run_ok("track", "task", "--recipe", "new-change", "--pr", "42", "--stage", "in-review")

    assert refused.returncode == 1
    assert "pass --recipe" in refused.stderr
    assert world.tracked() == [("task", "new-change", 42, None, "in-review")]


@pytest.mark.parametrize(
    ("args", "configured", "refusal"),
    [
        (["other", "--stage", "blocked"], True, "no handoff for other"),
        (["task"], True, "changes nothing"),
        (["task"], False, "changes nothing"),
        (["other", "--stage", "blocked"], False, "no handoff for other"),
        (["task", "--recipe", "research-issue", "--pr", "4"], True, "research-issue has no PR"),
    ],
)
def test_track_refuses_without_effect(world: World, args: list[str], configured: bool, refusal: str) -> None:
    if configured:
        world.configure_tracker({"5": ""})
    world.run_ok("open", "--recipe", "new-change", "task")
    before = world.state("gh") if configured else None

    result = world.run("track", *args)

    assert result.returncode == 1
    assert refusal in json.loads(result.stderr)["error"]
    assert (world.state("gh") if configured else None) == before


def test_track_fails_when_the_issue_cannot_be_written(world: World) -> None:
    world.configure_tracker({"5": ""})
    world.run_ok("open", "--recipe", "new-change", "task")
    world.write_state("gh", {**world.state("gh"), "issue_edit_error": "HTTP 403: Resource not accessible"})

    result = world.run("track", "task", "--stage", "blocked")

    assert result.returncode == 1
    assert "HTTP 403" in result.stderr
    assert world.tracked() == [("task", "new-change", None, None, "design")]


def test_remove_deletes_only_its_row(world: World) -> None:
    world.configure_tracker({"5": ""})
    world.run_ok("open", "--recipe", "new-change", "task")
    world.run_ok("open", "--recipe", "new-change", "other")

    removed = world.run_ok("remove", "task")
    world.run_ok("remove", "other")

    assert removed["tracker"] == {"issue": 5, "kind": "synced"}
    assert world.tracked() == []
    assert TrackerBoard.START in world.issue_body()


def test_remove_finishes_locally_when_the_tracking_issue_cannot_be_read(world: World) -> None:
    world.configure_tracker({"5": ""})
    opened = world.run_ok("open", "--recipe", "new-change", "task")
    world.set_issues({})

    removed = world.run_ok("remove", "task")

    assert removed["tracker"]["kind"] == "failed"
    assert not Path(opened["worktree"]).exists()
    assert not (world.common_dir / "handoff/task.json").exists()


def test_track_writes_the_date_it_is_given(world: World) -> None:
    world.configure_tracker({"5": ""})
    world.run_ok("open", "--recipe", "new-change", "task")
    script = Path(__file__).parents[1] / "handoff.py"
    tracker_file = world.checkout / ".agents/skills/handoff/tracker.json"
    env = Environment.from_values(world.checkout, world.common_dir, world.root, script, world.env(), tracker_file)

    actions.track(env, Commands(environment=world.env()), date(2030, 1, 2), "task", None, None, None, "blocked")

    [entry] = TrackerBoard.from_issue_body(world.issue_body()).entries
    assert (entry.stage, entry.updated) == ("blocked", date(2030, 1, 2))


@pytest.mark.parametrize("unusable", ["invalid", "directory"])
def test_an_unusable_tracking_setting_fails_only_the_tracking(world: World, unusable: str) -> None:
    tracker_file = world.checkout / ".agents/skills/handoff/tracker.json"
    if unusable == "directory":
        tracker_file.mkdir(parents=True)
    else:
        _write(tracker_file, '{"issue": "five"}')

    world.run_ok("check")
    opened = world.run_ok("open", "--recipe", "new-change", "task")
    tracked = world.run("track", "task", "--stage", "blocked")
    removed = world.run_ok("remove", "task")

    assert opened["tracker"]["kind"] == removed["tracker"]["kind"] == "failed"
    assert opened["tracker"]["error"].startswith("cannot read " if unusable == "directory" else "invalid ")
    assert tracked.returncode == 1
    assert "tracker.json" in json.loads(tracked.stderr)["error"]
    assert not Path(opened["worktree"]).exists()
    assert [call for call in world.calls() if call[:2] == ["gh", "issue"]] == []


def test_remove_of_a_branch_without_a_row_leaves_the_issue_unedited(world: World) -> None:
    world.configure_tracker({"5": ""})
    world.run_ok("open", "--recipe", "new-change", "task")
    world.set_issues({"5": "Notes without a table.\n"})
    edits = len([call for call in world.calls() if call[:3] == ["gh", "issue", "edit"]])

    removed = world.run_ok("remove", "task")

    assert removed["tracker"] == {"issue": 5, "kind": "synced"}
    assert len([call for call in world.calls() if call[:3] == ["gh", "issue", "edit"]]) == edits
    assert world.issue_body() == "Notes without a table.\n"
