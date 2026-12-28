"""The handoff commands in-process, on a real git repository with fake services, panes and clock."""

import json
import shlex
from collections.abc import Callable
from dataclasses import replace
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from conftest import Repo
from fake_services import Calls, Clock, FakeApp, FakeGitHub, FakeOpenCode

import actions
import git_ops
from models import (
    AgyCoordinator,
    AgyWorkerRef,
    BranchOrigin,
    BranchTarget,
    DefaultBranchStart,
    Environment,
    ExitedPane,
    ExplicitBranchStart,
    FormCancel,
    FormSubmit,
    Handle,
    HandoffError,
    HandoffFiles,
    HandoffTarget,
    HerdrPlacement,
    NativeWorker,
    OpenCodeCoordinator,
    OpenCodeWorkerRef,
    PermissionOnce,
    PermissionReject,
    PullRequestTarget,
    RequestReply,
    ReviewRequest,
    ReviewSession,
    TrackerBoard,
    TrackerEntry,
    WorktreeHandle,
)
from processes import Commands
from services import Services
from workers import WaitTiming


@pytest.fixture
def opened(env: Environment, services: Services) -> dict[str, Any]:
    """An OpenCode worker for branch `task`, opened by the OpenCode coordinator."""
    return actions.open_worker(
        env, services, None, BranchTarget(branch="task"), "", "opencode", None, "new-change", None, date(2026, 12, 11)
    )


@pytest.fixture
def handle(env: Environment, opencode: FakeOpenCode, herdr: FakeApp) -> Handle:
    """A saved handle for branch `task`'s OpenCode worker `ses_worker`, with no branch or worktree behind it."""
    opencode.sessions["ses_worker"] = {"id": "ses_worker", "title": "task", "parentID": "ses_coordinator", "time": {}}
    worktree = env.worktree_for("task")
    handle = Handle(
        branch="task",
        worktree=worktree,
        ownership=NativeWorker(
            coordinator=OpenCodeCoordinator(backend="herdr", session_id="ses_coordinator"),
            worker=OpenCodeWorkerRef(session_id="ses_worker"),
        ),
        placement=herdr.open_pane(worktree, "task", []).placement,
    )
    git_ops.save_handle(env, handle)
    return handle


@pytest.fixture
def pushed_task(repo: Repo, git: Commands) -> str:
    """Branch `task` with one commit, on origin only; returns its head."""
    checkout = str(repo.checkout)
    git.run(["git", "-C", checkout, "switch", "--quiet", "-c", "task"])
    (repo.checkout / "change.txt").write_text("change")
    git.run(["git", "-C", checkout, "add", "change.txt"])
    git.run(["git", "-C", checkout, "commit", "--quiet", "-m", "change"])
    git.run(["git", "-C", checkout, "push", "--quiet", "origin", "task"])
    head = git.run(["git", "-C", checkout, "rev-parse", "HEAD"])
    git.run(["git", "-C", checkout, "switch", "--quiet", "main"])
    git.run(["git", "-C", checkout, "branch", "--quiet", "-D", "task"])
    git.run(["git", "-C", checkout, "branch", "-dr", "origin/task"])
    return head


@pytest.fixture
def tracked_env(repo: Repo, github: FakeGitHub) -> Environment:
    """The OpenCode coordinator's environment with issue 5 as the tracking issue."""
    github.issues[5] = ""
    return Environment.from_values(
        repo.checkout,
        repo.common_dir,
        repo.root,
        Path("/cli/handoff.py"),
        {"HC_TERMINAL_ID": "t0", "OPENCODE_SESSION_ID": "ses_coordinator", "HANDOFF_TRACKER_ISSUE": "5"},
    )


@pytest.fixture
def bare(env: Environment, services: Services) -> WorktreeHandle:
    actions.open_worktree(env, services, BranchTarget(branch="task"), date(2026, 12, 11))
    handle = git_ops.load_saved_handle(env, "task")
    assert isinstance(handle, WorktreeHandle)
    return handle


@pytest.fixture
def task_pr(github: FakeGitHub, pushed_task: str) -> PullRequestTarget:
    github.prs[7] = {
        "headRefName": "task",
        "headRefOid": pushed_task,
        "baseRefName": "main",
        "isCrossRepository": False,
        "state": "OPEN",
    }
    return PullRequestTarget(number=7)


@pytest.fixture
def stacked_worktree(env: Environment, services: Services, git: Commands) -> Path:
    """An unpublished child whose only change is a commit on its unpublished parent."""
    today = date(2026, 12, 11)
    parent = actions.open_worktree(env, services, BranchTarget(branch="parent"), today)
    git.run(["git", "commit", "--quiet", "--allow-empty", "-m", "parent change"], cwd=Path(parent["worktree"]))
    child = actions.open_worktree(
        env, services, BranchTarget(branch="child", origin=ExplicitBranchStart(branch="parent")), today
    )
    return Path(child["worktree"])


@pytest.fixture
def review_request(opened: dict[str, Any], git: Commands) -> ReviewRequest:
    worktree = Path(opened["worktree"])
    git.run(["git", "commit", "--quiet", "--allow-empty", "-m", "review me"], cwd=worktree)
    head = git.run(["git", "rev-parse", "HEAD"], cwd=worktree)
    return ReviewRequest.from_cli(f"{opened['start_sha']}..{head}", [])


@pytest.fixture
def review_path(env: Environment) -> Path:
    return HandoffFiles(handle_path=env.handle_path("task")).review_path


@pytest.fixture
def saved_reviewer(
    env: Environment,
    services: Services,
    timing: WaitTiming,
    opencode: FakeOpenCode,
    review_request: ReviewRequest,
    review_path: Path,
) -> ReviewSession:
    def finish_review(session_id: str) -> None:
        if session_id in opencode.active():
            opencode.complete(session_id, "Review complete")

    opencode.on_wait = finish_review
    actions.review(env, services, timing, "task", review_request)
    saved = git_ops.load_review(review_path)
    assert saved is not None
    return saved


@pytest.mark.parametrize(
    ("variables", "coordinator"),
    [
        ({"ANTIGRAVITY_CONVERSATION_ID": "conv-coordinator"}, AgyCoordinator),
        (
            {"ANTIGRAVITY_CONVERSATION_ID": "conv-coordinator", "OPENCODE_SESSION_ID": "ses_coordinator"},
            OpenCodeCoordinator,
        ),
    ],
)
def test_check_detects_the_coordinator_preferring_opencode(
    services: Services, variables: dict[str, str], coordinator: type
) -> None:
    env = Environment.from_values(
        Path("/c"), Path("/c/.git"), Path("/h"), Path("/cli"), {"HC_TERMINAL_ID": "t0", **variables}
    )

    assert isinstance(actions.check(env, services, None), coordinator)


def test_check_refuses_without_a_coordinator(services: Services) -> None:
    env = Environment.from_values(Path("/c"), Path("/c/.git"), Path("/h"), Path("/cli"), {"HC_TERMINAL_ID": "t0"})

    with pytest.raises(HandoffError, match="no coordinator"):
        actions.check(env, services, None)


def test_check_refuses_a_coordinator_session_the_service_does_not_have(services: Services) -> None:
    env = Environment.from_values(
        Path("/c"),
        Path("/c/.git"),
        Path("/h"),
        Path("/cli"),
        {"HC_TERMINAL_ID": "t0", "OPENCODE_SESSION_ID": "ses_gone"},
    )

    with pytest.raises(HandoffError, match="ses_gone is not a session"):
        actions.check(env, services, None)


def test_open_new_branch_starts_from_fetched_origin_default_without_upstream(
    repo: Repo, git: Commands, env: Environment, services: Services
) -> None:
    other = str(repo.root / "other")
    git.run(["git", "clone", "--quiet", str(repo.origin), other])
    git.run(["git", "-C", other, "commit", "--quiet", "--allow-empty", "-m", "newer"])
    git.run(["git", "-C", other, "push", "--quiet", "origin", "main"])
    newer = git.run(["git", "-C", other, "rev-parse", "HEAD"])

    opened = actions.open_worker(
        env, services, None, BranchTarget(branch="task"), "", "opencode", None, "new-change", None, date(2026, 12, 11)
    )

    assert git.run(["git", "-C", str(repo.checkout), "rev-parse", "refs/heads/task"]) == newer
    upstream = git.capture(["git", "-C", str(repo.checkout), "rev-parse", "--abbrev-ref", "task@{upstream}"])
    assert upstream.returncode != 0
    assert opened["base"] == {"branch": "main", "sha": newer}
    assert opened["review"] == {"merge_base": newer}
    assert opened["start_sha"] == newer
    assert opened["from"] == f"origin/main {newer}"


def test_open_starts_a_child_session_in_the_worktree_and_attaches_it_in_a_new_pane(
    repo: Repo, git: Commands, env: Environment, services: Services, opencode: FakeOpenCode, herdr: FakeApp
) -> None:
    opened = actions.open_worker(
        env,
        services,
        None,
        BranchTarget(branch="feature/task"),
        "",
        "opencode",
        None,
        "new-change",
        None,
        date(2026, 12, 11),
    )

    worktree = repo.root / ".herdr/worktrees/checkout/feature-task"
    assert opened["worktree"] == str(worktree)
    assert git.run(["git", "-C", str(worktree), "symbolic-ref", "HEAD"]) == "refs/heads/feature/task"
    session = opencode.sessions[opened["worker_session_id"]]
    assert session["parentID"] == opened["coordinator_session_id"] == "ses_coordinator"
    assert session["directory"] == str(worktree)
    [pane] = herdr.panes
    assert pane.placement == HerdrPlacement(terminal=opened["terminal"], space_id=opened["space_id"])
    assert (
        "herdr",
        "open_pane",
        worktree,
        ["opencode-native", "mini", "--session", opened["worker_session_id"]],
    ) in herdr.calls
    assert env.handle_path("feature/task").is_file()


def test_agy_coordinator_opens_a_top_level_session_in_the_full_tui(
    agy_env: Environment, services: Services, opencode: FakeOpenCode, calls: Calls
) -> None:
    opened = actions.open_worker(
        agy_env,
        services,
        None,
        BranchTarget(branch="task"),
        "",
        "opencode",
        "claude-agent/sonnet#low",
        "new-change",
        None,
        date(2026, 12, 11),
    )

    session = opencode.sessions[opened["worker_session_id"]]
    assert "parentID" not in session
    assert session["model"] == {"providerID": "claude-agent", "id": "sonnet", "variant": "low"}
    assert opened["coordinator_conversation_id"] == "conv-coordinator"
    [(_, _, _, argv)] = [call for call in calls if call[1] == "open_pane"]
    assert argv == ["opencode-native", "--session", opened["worker_session_id"]]
    handle = json.loads(agy_env.handle_path("task").read_text())
    assert handle["worker"] == {"kind": "opencode", "session_id": opened["worker_session_id"]}


def test_open_refuses_an_existing_worktree_folder_before_creating_anything(
    repo: Repo, git: Commands, env: Environment, services: Services
) -> None:
    (repo.root / ".herdr/worktrees/checkout/task").mkdir(parents=True)

    with pytest.raises(HandoffError, match="already exists"):
        actions.open_worker(
            env,
            services,
            None,
            BranchTarget(branch="task"),
            "",
            "opencode",
            None,
            "new-change",
            None,
            date(2026, 12, 11),
        )

    assert git.capture(["git", "-C", str(repo.checkout), "show-ref", "--verify", "refs/heads/task"]).returncode != 0


def test_open_refuses_a_fork_pr(
    repo: Repo, git: Commands, env: Environment, services: Services, github: FakeGitHub, pushed_task: str
) -> None:
    github.prs[7] = {"headRefName": "task", "headRefOid": pushed_task, "isCrossRepository": True, "state": "OPEN"}

    with pytest.raises(HandoffError, match="fork"):
        actions.open_worker(
            env,
            services,
            None,
            PullRequestTarget(number=7),
            "",
            "opencode",
            None,
            "continue-pr",
            None,
            date(2026, 12, 11),
        )

    assert git.capture(["git", "-C", str(repo.checkout), "show-ref", "--verify", "refs/heads/task"]).returncode != 0


def test_open_refuses_a_local_branch_that_drifted_from_the_pr_head(
    repo: Repo,
    git: Commands,
    env: Environment,
    services: Services,
    github: FakeGitHub,
    opencode: FakeOpenCode,
    pushed_task: str,
) -> None:
    github.prs[7] = {
        "headRefName": "task",
        "headRefOid": pushed_task,
        "isCrossRepository": False,
        "state": "OPEN",
        "baseRefName": "main",
    }
    git.run(["git", "-C", str(repo.checkout), "branch", "task", pushed_task])
    git.run(["git", "-C", str(repo.checkout), "switch", "--quiet", "task"])
    git.run(["git", "-C", str(repo.checkout), "commit", "--quiet", "--allow-empty", "-m", "local"])
    git.run(["git", "-C", str(repo.checkout), "switch", "--quiet", "main"])

    with pytest.raises(HandoffError, match="ask which to use"):
        actions.open_worker(
            env,
            services,
            None,
            PullRequestTarget(number=7),
            "",
            "opencode",
            None,
            "continue-pr",
            None,
            date(2026, 12, 11),
        )

    assert list(opencode.sessions) == ["ses_coordinator"]
    assert not (repo.root / ".herdr").exists()


def test_open_refuses_when_origin_differs_from_the_pr_head(
    env: Environment, services: Services, github: FakeGitHub, pushed_task: str
) -> None:
    github.prs[7] = {
        "headRefName": "task",
        "headRefOid": "0" * 40,
        "isCrossRepository": False,
        "state": "OPEN",
        "baseRefName": "main",
    }

    with pytest.raises(HandoffError, match="the PR's head is"):
        actions.open_worker(
            env,
            services,
            None,
            PullRequestTarget(number=7),
            "",
            "opencode",
            None,
            "continue-pr",
            None,
            date(2026, 12, 11),
        )


def test_open_pr_checks_out_the_pr_head_and_tracks_the_pr(
    repo: Repo, git: Commands, tracked_env: Environment, services: Services, github: FakeGitHub, pushed_task: str
) -> None:
    github.prs[7] = {
        "headRefName": "task",
        "headRefOid": pushed_task,
        "isCrossRepository": False,
        "state": "OPEN",
        "baseRefName": "main",
    }

    opened = actions.open_worker(
        tracked_env,
        services,
        None,
        PullRequestTarget(number=7),
        "",
        "opencode",
        None,
        "continue-pr",
        3,
        date(2026, 12, 11),
    )

    assert opened["branch"] == "task"
    assert git.run(["git", "-C", opened["worktree"], "rev-parse", "HEAD"]) == pushed_task
    assert git.run(["git", "-C", str(repo.checkout), "rev-parse", "--abbrev-ref", "task@{upstream}"]) == "origin/task"
    [entry] = TrackerBoard.from_issue_body(github.issues[5]).entries
    assert (entry.branch, entry.recipe, entry.pr, entry.issue) == ("task", "continue-pr", 7, 3)


def test_open_stacked_pr_reports_its_fork_point_from_the_fetched_parent(
    repo: Repo, git: Commands, env: Environment, services: Services, github: FakeGitHub
) -> None:
    checkout, other = str(repo.checkout), str(repo.root / "other")
    git.run(["git", "-C", checkout, "switch", "--quiet", "-c", "parent"])
    git.run(["git", "-C", checkout, "commit", "--quiet", "--allow-empty", "-m", "parent"])
    fork_point = git.run(["git", "-C", checkout, "rev-parse", "HEAD"])
    git.run(["git", "-C", checkout, "push", "--quiet", "origin", "parent"])
    git.run(["git", "-C", checkout, "switch", "--quiet", "-c", "task"])
    git.run(["git", "-C", checkout, "commit", "--quiet", "--allow-empty", "-m", "task"])
    head = git.run(["git", "-C", checkout, "rev-parse", "HEAD"])
    git.run(["git", "-C", checkout, "push", "--quiet", "origin", "task"])
    git.run(["git", "-C", checkout, "switch", "--quiet", "main"])
    git.run(["git", "-C", checkout, "branch", "--quiet", "-D", "task"])
    # The parent moves on after the fork; the checkout's origin/parent stays behind.
    git.run(["git", "clone", "--quiet", "--branch", "parent", str(repo.origin), other])
    git.run(["git", "-C", other, "commit", "--quiet", "--allow-empty", "-m", "parent follow-up"])
    git.run(["git", "-C", other, "push", "--quiet", "origin", "parent"])
    parent = git.run(["git", "-C", other, "rev-parse", "HEAD"])
    github.prs[7] = {"headRefName": "task", "headRefOid": head, "isCrossRepository": False, "baseRefName": "parent"}

    opened = actions.open_worker(
        env, services, None, PullRequestTarget(number=7), "", "opencode", None, "continue-pr", None, date(2026, 12, 11)
    )

    assert opened["base"] == {"branch": "parent", "sha": parent}
    assert opened["review"] == {"merge_base": fork_point}
    assert opened["start_sha"] == head


def test_open_pr_refuses_a_base_missing_from_origin_before_creating_the_branch(
    repo: Repo, git: Commands, env: Environment, services: Services, github: FakeGitHub, pushed_task: str
) -> None:
    github.prs[7] = {
        "headRefName": "task",
        "headRefOid": pushed_task,
        "isCrossRepository": False,
        "baseRefName": "gone",
    }

    with pytest.raises(HandoffError, match="gone"):
        actions.open_worker(
            env,
            services,
            None,
            PullRequestTarget(number=7),
            "",
            "opencode",
            None,
            "continue-pr",
            None,
            date(2026, 12, 11),
        )

    assert git.capture(["git", "-C", str(repo.checkout), "show-ref", "--verify", "refs/heads/task"]).returncode != 0


def test_failed_session_setup_keeps_the_session_and_worktree_but_opens_no_pane(
    repo: Repo, env: Environment, services: Services, opencode: FakeOpenCode, herdr: FakeApp
) -> None:
    opencode.failures["select_model"] = "model selection refused"

    with pytest.raises(HandoffError, match="model selection refused") as refused:
        actions.open_worker(
            env,
            services,
            None,
            BranchTarget(branch="task"),
            "",
            "opencode",
            "claude-agent/sonnet",
            "new-change",
            None,
            date(2026, 12, 11),
        )

    assert "OpenCode session ses_2" in str(refused.value)
    assert "branch task" in str(refused.value)
    assert "ses_2" in opencode.sessions
    assert herdr.panes == []
    assert not env.handle_path("task").exists()
    assert (repo.root / ".herdr/worktrees/checkout/task").is_dir()


def test_open_refuses_a_model_opencode_does_not_offer_before_creating_anything(
    repo: Repo, git: Commands, env: Environment, services: Services, opencode: FakeOpenCode
) -> None:
    with pytest.raises(HandoffError, match="offers no model"):
        actions.open_worker(
            env,
            services,
            None,
            BranchTarget(branch="task"),
            "",
            "opencode",
            "claude-agent/sonet",
            "new-change",
            None,
            date(2026, 12, 11),
        )

    assert git.capture(["git", "-C", str(repo.checkout), "show-ref", "--verify", "refs/heads/task"]).returncode != 0
    assert list(opencode.sessions) == ["ses_coordinator"]


def test_opencode_coordinator_refuses_an_agy_worker_before_creating_anything(
    repo: Repo, env: Environment, services: Services
) -> None:
    with pytest.raises(HandoffError, match="agy workers require an agy coordinator"):
        actions.open_worker(
            env, services, None, BranchTarget(branch="task"), "", "agy", None, "new-change", None, date(2026, 12, 11)
        )

    assert not (repo.root / ".herdr").exists()


@pytest.mark.parametrize(
    ("model", "model_argv", "inventory_reads"),
    [(None, [], 0), ("gemini-4-hydrogen-high", ["--model", "gemini-4-hydrogen-high"], 1)],
)
def test_agy_worker_opens_the_interactive_tui_with_its_settings_overlay(
    agy_env: Environment,
    services: Services,
    calls: Calls,
    model: str | None,
    model_argv: list[str],
    inventory_reads: int,
) -> None:
    opened = actions.open_worker(
        agy_env, services, None, BranchTarget(branch="task"), "", "agy", model, "new-change", None, date(2026, 12, 11)
    )

    [(_, _, worktree, argv)] = [call for call in calls if call[1] == "open_pane"]
    assert argv == ["agy", *model_argv, "--mode", "auto", "--settings", opened["settings_path"]]
    assert json.loads(Path(opened["settings_path"]).read_text())["trustedWorkspaces"] == [str(worktree)]
    assert Path(opened["statusline_path"]).is_file()
    assert calls.count(("agy", "models")) == inventory_reads
    assert "worker_session_id" not in opened


def test_agy_worker_refuses_a_model_that_is_not_an_exact_id_before_creating_anything(
    repo: Repo, agy_env: Environment, services: Services
) -> None:
    with pytest.raises(HandoffError, match="exact ID"):
        actions.open_worker(
            agy_env,
            services,
            None,
            BranchTarget(branch="task"),
            "",
            "agy",
            "claude-sonnet-5-5",
            "new-change",
            None,
            date(2026, 12, 11),
        )

    assert not (repo.root / ".herdr").exists()
    assert not (repo.common_dir / "handoff").exists()


def test_failed_agy_pane_open_reports_the_kept_settings(
    agy_env: Environment, services: Services, herdr: FakeApp
) -> None:
    herdr.open_error = "doc.set herdr-app failed; kept Herdr terminal t9"

    with pytest.raises(HandoffError, match="agy settings") as refused:
        actions.open_worker(
            agy_env,
            services,
            None,
            BranchTarget(branch="task"),
            "",
            "agy",
            None,
            "new-change",
            None,
            date(2026, 12, 11),
        )

    assert "kept Herdr terminal t9" in str(refused.value)
    assert not agy_env.handle_path("task").exists()


@pytest.mark.parametrize(
    ("target", "recipe", "refusal"),
    [
        (PullRequestTarget(number=7), "new-change", "new-change starts a new branch"),
        (BranchTarget(branch="task"), "continue-pr", "continue-pr opens an existing PR"),
    ],
)
def test_open_refuses_a_recipe_that_does_not_fit_its_target_before_any_effect(
    repo: Repo, env: Environment, services: Services, calls: Calls, target: HandoffTarget, recipe: Any, refusal: str
) -> None:
    with pytest.raises(HandoffError, match=refusal):
        actions.open_worker(env, services, None, target, "", "opencode", None, recipe, None, date(2026, 12, 11))

    assert calls == []
    assert not (repo.root / ".herdr").exists()


def test_send_steers_the_worker_with_the_message(
    env: Environment, services: Services, timing: WaitTiming, opencode: FakeOpenCode, handle: Handle
) -> None:
    actions.send(env, services, timing, "task", "Brief with `code` and $VAR\n")

    assert opencode.prompts == [("ses_worker", "Brief with `code` and $VAR\n")]


def test_agy_send_writes_the_message_and_types_one_line(
    agy_env: Environment, services: Services, timing: WaitTiming, herdr: FakeApp
) -> None:
    opened = actions.open_worker(
        agy_env, services, None, BranchTarget(branch="task"), "", "agy", None, "new-change", None, date(2026, 12, 11)
    )
    Path(opened["state_path"]).write_text(json.dumps({"conversation_id": "conv-1", "agent_state": "idle"}))
    text = "# Brief\n`code` $VAR\n\nRead the plan.\n"

    sent = actions.send(agy_env, services, timing, "task", text)

    assert Path(sent["message_path"]).read_text() == text
    assert herdr.panes[0].sent == [f"Read and follow {sent['message_path']}"]
    assert HandoffFiles(handle_path=agy_env.handle_path("task")).receipt_path.is_file()


def test_diagnose_shows_a_subagents_pending_question(
    env: Environment, services: Services, timing: WaitTiming, opencode: FakeOpenCode, handle: Handle
) -> None:
    opencode.sessions["ses_reviewer"] = {
        "id": "ses_reviewer",
        "title": "reviewer",
        "parentID": "ses_worker",
        "time": {},
        "form": [{"id": "frm_1", "title": "Which?"}],
    }

    diagnosed = actions.diagnose(env, services, timing, "task")

    assert diagnosed["status"] == "blocked"
    [subagent] = diagnosed["subagents"]
    assert subagent["session_id"] == "ses_reviewer"
    assert subagent["forms"] == [{"id": "frm_1", "title": "Which?"}]


def test_answer_replies_to_a_permission_of_the_worker(
    env: Environment, services: Services, timing: WaitTiming, opencode: FakeOpenCode, handle: Handle
) -> None:
    opencode.sessions["ses_worker"]["permission"] = [{"id": "per_1", "action": "bash"}]

    answered = actions.answer(env, services, timing, "task", "per_1", PermissionReject(message="use the test server"))

    assert answered == {
        "branch": "task",
        "session_id": "ses_worker",
        "request_id": "per_1",
        "kind": "permission",
        "reply": "reject",
    }
    reply = PermissionReject(message="use the test server")
    assert ("opencode", "reply_permission", "ses_worker", "per_1", reply) in opencode.calls
    assert opencode.permissions("ses_worker") == []


@pytest.mark.parametrize(
    ("reply", "call"),
    [
        (FormSubmit(answer={"choice": "a"}), ("opencode", "reply_form", "ses_reviewer", "frm_1", {"choice": "a"})),
        (FormCancel(message="not needed"), ("opencode", "cancel_form", "ses_reviewer", "frm_1", "not needed")),
    ],
)
def test_answer_replies_to_a_form_of_a_nested_subagent(
    env: Environment,
    services: Services,
    timing: WaitTiming,
    opencode: FakeOpenCode,
    handle: Handle,
    reply: FormSubmit | FormCancel,
    call: tuple[Any, ...],
) -> None:
    opencode.sessions["ses_sub"] = {"id": "ses_sub", "parentID": "ses_worker", "time": {}}
    opencode.sessions["ses_reviewer"] = {
        "id": "ses_reviewer",
        "parentID": "ses_sub",
        "time": {},
        "form": [{"id": "frm_1", "title": "Which?"}],
    }

    answered = actions.answer(env, services, timing, "task", "frm_1", reply)

    assert (answered["session_id"], answered["kind"]) == ("ses_reviewer", "form")
    assert call in opencode.calls
    assert opencode.forms("ses_reviewer") == []


def test_answer_skips_a_subagent_deleted_between_list_and_read(
    env: Environment, services: Services, timing: WaitTiming, opencode: FakeOpenCode, handle: Handle
) -> None:
    opencode.sessions["ses_gone"] = {"id": "ses_gone", "parentID": "ses_worker", "time": {}, "vanished": True}
    opencode.sessions["ses_reviewer"] = {
        "id": "ses_reviewer",
        "parentID": "ses_worker",
        "time": {},
        "permission": [{"id": "per_1"}],
    }

    answered = actions.answer(env, services, timing, "task", "per_1", PermissionOnce())

    assert answered["session_id"] == "ses_reviewer"
    assert opencode.permissions("ses_reviewer") == []


def test_answer_refuses_a_request_of_a_session_outside_the_handoff(
    env: Environment, services: Services, timing: WaitTiming, opencode: FakeOpenCode, handle: Handle
) -> None:
    opencode.sessions["ses_coordinator"]["permission"] = [{"id": "per_user", "action": "bash"}]

    with pytest.raises(HandoffError, match="no pending request per_user"):
        actions.answer(env, services, timing, "task", "per_user", PermissionOnce())

    assert opencode.permissions("ses_coordinator") == [{"id": "per_user", "action": "bash"}]
    assert not [call for call in opencode.calls if call[1] == "reply_permission"]


@pytest.mark.parametrize(
    ("kind", "request_id", "reply"),
    [
        ("permission", "per_1", FormSubmit(answer={})),
        ("form", "frm_1", PermissionOnce()),
    ],
)
def test_answer_refuses_a_reply_that_does_not_fit_the_request(
    env: Environment,
    services: Services,
    timing: WaitTiming,
    opencode: FakeOpenCode,
    handle: Handle,
    kind: str,
    request_id: str,
    reply: RequestReply,
) -> None:
    opencode.sessions["ses_worker"][kind] = [{"id": request_id}]

    with pytest.raises(HandoffError, match=f"{request_id} is a"):
        actions.answer(env, services, timing, "task", request_id, reply)

    assert opencode.sessions["ses_worker"][kind] == [{"id": request_id}]


def test_answer_refuses_an_agy_worker(agy_env: Environment, services: Services, timing: WaitTiming) -> None:
    actions.open_worker(
        agy_env, services, None, BranchTarget(branch="task"), "", "agy", None, "new-change", None, date(2026, 12, 11)
    )

    with pytest.raises(HandoffError, match="OpenCode workers"):
        actions.answer(agy_env, services, timing, "task", "per_1", PermissionOnce())


def test_watch_reports_only_blocked_changes_and_queued_that_held(
    env: Environment, services: Services, timing: WaitTiming, opencode: FakeOpenCode, handle: Handle
) -> None:
    actions.watch(env, services, "task")
    worker = opencode.sessions["ses_worker"]

    for update in (
        {"running": True},
        {"running": False, "outcome": "succeeded"},
        {"inbox": [{"id": "msg_1"}]},
        {"inbox": [{"id": "msg_1"}]},
        {"running": True, "inbox": [{"id": "msg_1"}]},
        {"running": False, "inbox": [], "permission": [{"id": "per_1"}]},
        {"permission": [{"id": "per_1"}]},
        {"permission": [{"id": "per_2"}]},
        {"permission": [], "form": [{"id": "frm_1"}]},
        {"form": []},
        {"form": [{"id": "frm_1"}]},
    ):
        worker.update(update)
        actions.notify(env, services, timing, "task")

    blocked = "HANDOFF task watch: the worker waits for an answer. `diagnose task` shows what it asks."
    queued = (
        "HANDOFF task watch: the worker is queued: messages have waited in its inbox since the last check and it is "
        "not running."
    )
    assert opencode.prompts == [("ses_coordinator", text) for text in [queued, blocked, blocked, blocked, blocked]]


def test_watch_reports_a_blocked_subagent_of_an_idle_worker(
    env: Environment, services: Services, timing: WaitTiming, opencode: FakeOpenCode, handle: Handle
) -> None:
    actions.watch(env, services, "task")
    opencode.sessions["ses_reviewer"] = {
        "id": "ses_reviewer",
        "title": "reviewer",
        "parentID": "ses_worker",
        "time": {},
        "permission": [{"id": "per_1"}],
    }

    actions.notify(env, services, timing, "task")
    actions.notify(env, services, timing, "task")

    [(_, text)] = opencode.prompts
    assert "its subagent ses_reviewer (reviewer)" in text


def test_watch_skips_a_subagent_deleted_between_list_and_read(
    env: Environment, services: Services, timing: WaitTiming, opencode: FakeOpenCode, handle: Handle
) -> None:
    actions.watch(env, services, "task")
    opencode.sessions["ses_reviewer"] = {
        "id": "ses_reviewer",
        "parentID": "ses_worker",
        "vanished": True,
    }

    assert actions.notify(env, services, timing, "task")["status"] == "idle"

    assert opencode.prompts == []


def test_watch_retries_a_message_that_failed_to_post(
    env: Environment, services: Services, timing: WaitTiming, opencode: FakeOpenCode, handle: Handle
) -> None:
    opencode.sessions["ses_worker"]["inbox"] = [{"id": "msg_1"}]
    actions.watch(env, services, "task")
    actions.notify(env, services, timing, "task")
    coordinator = opencode.sessions.pop("ses_coordinator")

    with pytest.raises(HandoffError):
        actions.notify(env, services, timing, "task")
    opencode.sessions["ses_coordinator"] = coordinator
    actions.notify(env, services, timing, "task")

    [(_, text)] = opencode.prompts
    assert "the worker is queued" in text


def test_watch_twice_keeps_one_automation_that_notifies_from_the_checkout(
    repo: Repo, env: Environment, services: Services, opencode: FakeOpenCode, handle: Handle
) -> None:
    first = actions.watch(env, services, "task")
    second = actions.watch(env, services, "task")

    assert second == first
    [automation] = opencode.automation_list.values()
    assert automation["sessionID"] == "ses_coordinator"
    command = shlex.split(automation["action"]["command"])
    assert command[:3] == ["cd", str(repo.checkout), "&&"]
    assert command[3:] == ["uv", "run", "--no-project", "--script", "/cli/handoff.py", "notify", "task"]


@pytest.mark.parametrize(
    "command",
    [
        lambda env, services, timing: actions.unwatch(env, services, "task"),
        lambda env, services, timing: actions.stop(env, services, timing, "task"),
    ],
    ids=["unwatch", "stop"],
)
def test_unwatch_and_stop_delete_the_watch(
    env: Environment,
    services: Services,
    timing: WaitTiming,
    opencode: FakeOpenCode,
    handle: Handle,
    command: Callable[[Environment, Services, WaitTiming], object],
) -> None:
    actions.watch(env, services, "task")

    command(env, services, timing)

    assert opencode.automation_list == {}


def test_unwatch_twice_is_harmless(env: Environment, services: Services, handle: Handle) -> None:
    actions.watch(env, services, "task")
    actions.unwatch(env, services, "task")

    assert actions.unwatch(env, services, "task") == {"deleted_watches": []}


def test_notify_deletes_its_watch_when_the_handle_is_gone(
    env: Environment, services: Services, timing: WaitTiming, opencode: FakeOpenCode, handle: Handle
) -> None:
    actions.watch(env, services, "task")
    env.handle_path("task").unlink()

    actions.notify(env, services, timing, "task")

    assert opencode.automation_list == {}
    assert opencode.prompts == []


def test_agy_coordinator_watch_directs_it_to_wait(
    agy_env: Environment, services: Services, opencode: FakeOpenCode
) -> None:
    actions.open_worker(
        agy_env,
        services,
        None,
        BranchTarget(branch="task"),
        "",
        "opencode",
        None,
        "new-change",
        None,
        date(2026, 12, 11),
    )

    with pytest.raises(HandoffError, match="background command"):
        actions.watch(agy_env, services, "task")

    assert opencode.automation_list == {}


def test_stop_interrupts_and_tells_the_worker_to_stay_idle(
    env: Environment,
    services: Services,
    timing: WaitTiming,
    opencode: FakeOpenCode,
    opened: dict[str, Any],
    herdr: FakeApp,
) -> None:
    worker = opened["worker_session_id"]
    opencode.sessions[worker]["running"] = True

    stopped = actions.stop(env, services, timing, "task")

    assert stopped["interrupted"] is True
    assert [session for session, _ in opencode.prompts] == [worker]
    assert Path(opened["worktree"]).is_dir()
    assert env.handle_path("task").is_file()
    assert not herdr.panes[0].closed


def test_external_opencode_worker_uses_only_the_api(
    agy_env: Environment, services: Services, timing: WaitTiming, opencode: FakeOpenCode, herdr: FakeApp
) -> None:
    opened = actions.open_worker(
        agy_env,
        services,
        None,
        BranchTarget(branch="task"),
        "",
        "opencode",
        None,
        "new-change",
        None,
        date(2026, 12, 11),
    )
    worker = opened["worker_session_id"]

    actions.send(agy_env, services, timing, "task", "brief")
    opencode.complete(worker, "Done")
    waited = actions.wait(agy_env, services, timing, "task")
    removed = actions.remove(agy_env, services, timing, "task")

    assert (waited["kind"], waited["report"]) == ("completed", "Done")
    assert removed["session_kept"] == worker
    assert opencode.sessions[worker]["directory"] == str(agy_env.checkout)
    [pane] = herdr.panes
    assert (pane.sent, pane.interrupts, pane.closed) == ([], 0, True)
    assert opencode.automation_list == {}
    assert not HandoffFiles(handle_path=agy_env.handle_path("task")).directory.exists()


def test_wait_refuses_an_opencode_coordinator(
    env: Environment, services: Services, timing: WaitTiming, handle: Handle
) -> None:
    with pytest.raises(HandoffError, match="native background results"):
        actions.wait(env, services, timing, "task")


def test_remove_copies_notes_and_removes_every_resource(
    repo: Repo,
    git: Commands,
    env: Environment,
    services: Services,
    timing: WaitTiming,
    opencode: FakeOpenCode,
    herdr: FakeApp,
    opened: dict[str, Any],
) -> None:
    worktree = Path(opened["worktree"])
    actions.watch(env, services, "task")
    git.run(["git", "-C", str(repo.checkout), "push", "--quiet", "origin", "task"])
    git.run(["git", "-C", str(repo.origin), "branch", "-D", "task"])
    for path, text in [
        (worktree / ".agents/plans/task.md", "plan"),
        (worktree / ".agents/implementation-notes/task.md", "notes"),
        (worktree / ".agents/skills/tool/__pycache__/tool.pyc", "cache"),
        (repo.checkout / ".agents/plans/task.md", "plan"),
    ]:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    removed = actions.remove(env, services, timing, "task")

    assert removed["copied_notes"] == [".agents/implementation-notes/task.md"]
    assert removed["identical_notes"] == [".agents/plans/task.md"]
    assert (repo.checkout / ".agents/implementation-notes/task.md").read_text() == "notes"
    assert not (repo.checkout / ".agents/skills").exists()
    assert not worktree.exists()
    assert herdr.panes[0].closed
    for ref in ("refs/heads/task", "refs/remotes/origin/task"):
        assert git.capture(["git", "-C", str(repo.checkout), "show-ref", "--verify", ref]).returncode != 0
    assert removed["remote_ref_dropped"] is True
    assert not env.handle_path("task").exists()
    assert removed["session_kept"] == opened["worker_session_id"]
    assert opencode.sessions[opened["worker_session_id"]]["directory"] == str(repo.checkout)
    assert opencode.automation_list == {}


def test_remove_ignores_an_origin_branch_whose_name_only_ends_with_the_branch(
    repo: Repo, git: Commands, env: Environment, services: Services, timing: WaitTiming
) -> None:
    git.run(["git", "-C", str(repo.checkout), "push", "--quiet", "origin", "main:refs/heads/team/task"])
    opened = actions.open_worker(
        env, services, None, BranchTarget(branch="task"), "", "opencode", None, "new-change", None, date(2026, 12, 11)
    )

    removed = actions.remove(env, services, timing, "task")

    assert removed["remote_ref_dropped"] is False
    assert not Path(opened["worktree"]).exists()


def test_remove_closes_the_workers_rex_tab(
    repo: Repo, services: Services, timing: WaitTiming, rex: FakeApp, herdr: FakeApp
) -> None:
    env = Environment.from_values(
        repo.checkout,
        repo.common_dir,
        repo.root,
        Path("/cli/handoff.py"),
        {"TERM_PROGRAM": "rex", "REX_BLOCK": "block:0", "OPENCODE_SESSION_ID": "ses_coordinator"},
    )
    actions.open_worker(
        env, services, None, BranchTarget(branch="task"), "", "opencode", None, "new-change", None, date(2026, 12, 11)
    )

    actions.remove(env, services, timing, "task")

    [pane] = rex.panes
    assert pane.closed
    assert herdr.panes == []


def test_remove_interrupts_subagents_deepest_first_then_the_worker_before_the_lost_work_check(
    env: Environment,
    services: Services,
    timing: WaitTiming,
    opencode: FakeOpenCode,
    calls: Calls,
    opened: dict[str, Any],
) -> None:
    worker = opened["worker_session_id"]
    opencode.sessions[worker]["running"] = True
    for session_id, parent, running in [
        ("ses_idle", worker, False),
        # An idle subagent that its running subagent's cancellation report wakes.
        ("ses_reviewer", worker, False),
        ("ses_nested", "ses_reviewer", True),
    ]:
        opencode.sessions[session_id] = {"id": session_id, "parentID": parent, "time": {}, "running": running}

    removed = actions.remove(env, services, timing, "task")

    assert removed["interrupted"] == ["ses_nested", "ses_reviewer", worker]
    stops = [call for call in calls if call[1] in ("interrupt", "wait_until_idle", "pull_requests_for_head")]
    order = ["ses_nested", "ses_idle", "ses_reviewer", worker]
    assert stops == [
        *[("opencode", step, session_id) for session_id in order for step in ("interrupt", "wait_until_idle")],
        ("github", "pull_requests_for_head", "task"),
    ]
    assert not any(opencode.sessions[session_id].get("running") for session_id in order)
    assert opencode.prompts == []


def test_remove_refused_when_the_session_cannot_move_changes_nothing_else(
    repo: Repo,
    git: Commands,
    env: Environment,
    services: Services,
    timing: WaitTiming,
    opencode: FakeOpenCode,
    herdr: FakeApp,
    opened: dict[str, Any],
) -> None:
    note = Path(opened["worktree"]) / ".agents/plans/task.md"
    note.parent.mkdir(parents=True)
    note.write_text("plan")
    opencode.failures["move_session"] = "move refused"

    with pytest.raises(HandoffError, match="move refused"):
        actions.remove(env, services, timing, "task")

    assert Path(opened["worktree"]).is_dir()
    assert git.capture(["git", "-C", str(repo.checkout), "show-ref", "--verify", "refs/heads/task"]).returncode == 0
    assert env.handle_path("task").is_file()
    assert not herdr.panes[0].closed
    assert not (repo.checkout / ".agents/plans/task.md").exists()


def test_remove_refused_after_the_interrupt_leaves_the_worker_stopped(
    repo: Repo,
    git: Commands,
    env: Environment,
    services: Services,
    timing: WaitTiming,
    opencode: FakeOpenCode,
    herdr: FakeApp,
    opened: dict[str, Any],
) -> None:
    worker = opened["worker_session_id"]
    actions.watch(env, services, "task")
    # An idle worker whose subagent's cancellation report wakes it.
    opencode.sessions["ses_reviewer"] = {"id": "ses_reviewer", "parentID": worker, "time": {}, "running": True}
    git.run(["git", "-C", opened["worktree"], "commit", "--quiet", "--allow-empty", "-m", "unpushed"])

    with pytest.raises(HandoffError, match="not kept by origin/main or any surviving local branch"):
        actions.remove(env, services, timing, "task")

    assert not opencode.sessions[worker]["running"]
    assert not opencode.sessions["ses_reviewer"]["running"]
    assert opencode.automation_list == {}
    assert Path(opened["worktree"]).is_dir()
    assert not herdr.panes[0].closed
    assert git.capture(["git", "-C", str(repo.checkout), "show-ref", "--verify", "refs/heads/task"]).returncode == 0


def test_remove_refuses_unpushed_commits_alongside_uncommitted_files(
    repo: Repo,
    git: Commands,
    env: Environment,
    services: Services,
    timing: WaitTiming,
    herdr: FakeApp,
    opened: dict[str, Any],
) -> None:
    git.run(["git", "-C", opened["worktree"], "commit", "--quiet", "--allow-empty", "-m", "unpushed"])
    (Path(opened["worktree"]) / "untracked.txt").write_text("untracked")

    with pytest.raises(HandoffError, match="not kept by origin/main or any surviving local branch"):
        actions.remove(env, services, timing, "task")

    assert (Path(opened["worktree"]) / "untracked.txt").is_file()
    assert env.handle_path("task").is_file()
    assert not herdr.panes[0].closed


def test_remove_discards_changes_and_untracked_files(
    env: Environment, services: Services, timing: WaitTiming, opened: dict[str, Any]
) -> None:
    worktree = Path(opened["worktree"])
    (worktree / "untracked.txt").write_text("untracked")
    (worktree / "README.md").write_text("modified")

    actions.remove(env, services, timing, "task")

    assert not worktree.exists()
    assert not env.handle_path("task").exists()


def test_remove_refuses_commits_a_stopped_rebase_has_replayed(
    repo: Repo,
    git: Commands,
    env: Environment,
    services: Services,
    timing: WaitTiming,
    herdr: FakeApp,
    opened: dict[str, Any],
) -> None:
    worktree = opened["worktree"]

    def commit(name: str, text: str) -> None:
        (Path(worktree) / name).write_text(text)
        git.run(["git", "-C", worktree, "add", name])
        git.run(["git", "-C", worktree, "commit", "--quiet", "-m", f"{name} {text}"])

    git.run(["git", "-C", worktree, "switch", "--quiet", "-c", "onto"])
    commit("b.txt", "onto")
    git.run(["git", "-C", worktree, "switch", "--quiet", "task"])
    commit("a.txt", "a")
    commit("b.txt", "task")
    git.run(["git", "-C", str(repo.checkout), "push", "--quiet", "origin", "task"])
    # The rebase replays a.txt onto a detached HEAD and stops on b.txt; task stays as pushed.
    assert git.capture(["git", "-C", worktree, "rebase", "onto"]).returncode != 0
    replayed = git.run(["git", "-C", worktree, "rev-parse", "HEAD"])

    with pytest.raises(HandoffError):
        actions.remove(env, services, timing, "task")

    assert git.run(["git", "-C", worktree, "rev-parse", "HEAD"]) == replayed
    assert env.handle_path("task").is_file()
    assert not herdr.panes[0].closed


def test_remove_refuses_a_detached_commit_kept_only_by_the_origin_ref_it_drops(
    repo: Repo,
    git: Commands,
    env: Environment,
    services: Services,
    timing: WaitTiming,
    herdr: FakeApp,
    opened: dict[str, Any],
) -> None:
    worktree = opened["worktree"]
    start = git.run(["git", "-C", worktree, "rev-parse", "HEAD"])
    git.run(["git", "-C", worktree, "commit", "--quiet", "--allow-empty", "-m", "pushed"])
    git.run(["git", "-C", str(repo.checkout), "push", "--quiet", "origin", "task"])
    git.run(["git", "-C", str(repo.origin), "branch", "-D", "task"])
    git.run(["git", "-C", worktree, "switch", "--quiet", "--detach"])
    git.run(["git", "-C", worktree, "branch", "--quiet", "--force", "task", start])

    with pytest.raises(HandoffError):
        actions.remove(env, services, timing, "task")

    assert git.capture(["git", "-C", worktree, "show-ref", "--verify", "refs/remotes/origin/task"]).returncode == 0
    assert Path(worktree).is_dir()
    assert env.handle_path("task").is_file()
    assert not herdr.panes[0].closed


def test_remove_refuses_a_detached_commit_kept_only_by_another_stale_origin_ref(
    env: Environment, services: Services, timing: WaitTiming, git: Commands, opened: dict[str, Any]
) -> None:
    # Given
    worktree = Path(opened["worktree"])
    git.run(["git", "switch", "--quiet", "--detach"], cwd=worktree)
    git.run(["git", "commit", "--quiet", "--allow-empty", "-m", "detached change"], cwd=worktree)
    head = git.run(["git", "rev-parse", "HEAD"], cwd=worktree)
    git.run(["git", "update-ref", "refs/remotes/origin/old-parent", head], cwd=env.checkout)

    # When
    with pytest.raises(HandoffError) as error:
        actions.remove(env, services, timing, "task")

    # Then
    assert "detached change" in str(error.value)
    assert git.run(["git", "rev-parse", "HEAD"], cwd=worktree) == head
    assert env.handle_path("task").is_file()


def test_remove_accepts_a_published_branch_detached_at_newer_origin_main(
    env: Environment, services: Services, timing: WaitTiming, repo: Repo, git: Commands, opened: dict[str, Any]
) -> None:
    # Given
    worktree = Path(opened["worktree"])
    local_main = git.run(["git", "rev-parse", "refs/heads/main"], cwd=repo.checkout)
    git.run(["git", "push", "--quiet", "origin", "task"], cwd=repo.checkout)
    newer_main = git.run(["git", "commit-tree", "main^{tree}", "-p", "main", "-m", "newer main"], cwd=repo.origin)
    git.run(["git", "update-ref", "refs/heads/main", newer_main], cwd=repo.origin)
    git.run(["git", "fetch", "--quiet", "--refmap=", "origin", "refs/heads/main"], cwd=repo.checkout)
    git.run(["git", "switch", "--quiet", "--detach", newer_main], cwd=worktree)

    # When
    removed = actions.remove(env, services, timing, "task")

    # Then
    assert removed["branch_deleted"] == "task"
    assert not worktree.exists()
    assert not env.handle_path("task").exists()
    assert git.run(["git", "rev-parse", "refs/heads/main"], cwd=repo.checkout) == local_main
    assert git.run(["git", "rev-parse", "refs/remotes/origin/main"], cwd=repo.checkout) == newer_main


def test_remove_accepts_a_merged_pr_at_the_branch_head(
    git: Commands, env: Environment, services: Services, timing: WaitTiming, github: FakeGitHub, opened: dict[str, Any]
) -> None:
    git.run(["git", "-C", opened["worktree"], "commit", "--quiet", "--allow-empty", "-m", "squashed"])
    tip = git.run(["git", "-C", opened["worktree"], "rev-parse", "HEAD"])
    github.prs[7] = {"headRefName": "task", "state": "MERGED", "headRefOid": tip}

    actions.remove(env, services, timing, "task")

    assert not Path(opened["worktree"]).exists()


def test_remove_copies_a_differing_note_under_the_first_free_name_with_the_branch(
    repo: Repo, env: Environment, services: Services, timing: WaitTiming
) -> None:
    opened = actions.open_worker(
        env,
        services,
        None,
        BranchTarget(branch="feature/task"),
        "",
        "opencode",
        None,
        "new-change",
        None,
        date(2026, 12, 11),
    )
    for path, text in [
        (Path(opened["worktree"]) / ".agents/plans/task.md", "worker's plan"),
        (repo.checkout / ".agents/plans/task.md", "another plan"),
        (repo.checkout / ".agents/plans/task.feature-task.md", "a third plan"),
    ]:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    removed = actions.remove(env, services, timing, "feature/task")

    assert removed["renamed_notes"] == {".agents/plans/task.md": ".agents/plans/task.feature-task-2.md"}
    assert (repo.checkout / ".agents/plans/task.feature-task-2.md").read_text() == "worker's plan"
    assert (repo.checkout / ".agents/plans/task.md").read_text() == "another plan"


def test_failed_pane_close_keeps_the_worktree_and_handle(
    env: Environment, services: Services, timing: WaitTiming, herdr: FakeApp, opened: dict[str, Any]
) -> None:
    herdr.panes[0].close_error = "doc.set herdr-app kept losing to other writes"

    with pytest.raises(HandoffError, match="kept losing"):
        actions.remove(env, services, timing, "task")

    assert Path(opened["worktree"]).is_dir()
    assert env.handle_path("task").is_file()


def test_agy_remove_refuses_queued_input_alongside_uncommitted_files(
    repo: Repo, agy_env: Environment, services: Services, timing: WaitTiming, herdr: FakeApp
) -> None:
    opened = actions.open_worker(
        agy_env, services, None, BranchTarget(branch="task"), "", "agy", None, "new-change", None, date(2026, 12, 11)
    )
    ref = AgyWorkerRef.for_handle(agy_env.handle_path("task"))
    transcript = repo.root / "transcript.jsonl"
    transcript.write_text("")
    ref.state_path.write_text(
        json.dumps(
            {
                "conversation_id": "conv-1",
                "agent_state": "idle",
                "transcript_path": str(transcript),
                "pending_input_count": 1,
            }
        )
    )
    (Path(opened["worktree"]) / "untracked.txt").write_text("untracked")

    with pytest.raises(HandoffError, match="clear them in its pane"):
        actions.remove(agy_env, services, timing, "task")

    assert (Path(opened["worktree"]) / "untracked.txt").is_file()
    assert agy_env.handle_path("task").is_file()
    assert not herdr.panes[0].closed


def test_agy_remove_waits_for_background_work_then_cleans_the_workers_files(
    repo: Repo, agy_env: Environment, services: Services, timing: WaitTiming, calls: Calls, herdr: FakeApp
) -> None:
    opened = actions.open_worker(
        agy_env, services, None, BranchTarget(branch="task"), "", "agy", None, "new-change", None, date(2026, 12, 11)
    )
    ref = AgyWorkerRef.for_handle(agy_env.handle_path("task"))
    transcript = repo.root / "transcript.jsonl"
    transcript.write_text("")
    state = {"conversation_id": "conv-1", "agent_state": "idle", "transcript_path": str(transcript)}
    ref.state_path.write_text(json.dumps({**state, "task_count": 1}))
    note = Path(opened["worktree"]) / ".agents/implementation-notes/task.md"
    note.parent.mkdir(parents=True)
    note.write_text("notes")

    with pytest.raises(HandoffError, match="subagents/background tasks"):
        actions.remove(agy_env, services, timing, "task")
    assert ("github", "pull_requests_for_head", "task") not in calls
    assert not herdr.panes[0].closed
    ref.state_path.write_text(json.dumps(state))
    removed = actions.remove(agy_env, services, timing, "task")

    assert removed["copied_notes"] == [".agents/implementation-notes/task.md"]
    assert not Path(opened["worktree"]).exists()
    for path in (ref.settings_path, ref.statusline_path, ref.state_path):
        assert not path.exists()
    assert not HandoffFiles(handle_path=agy_env.handle_path("task")).directory.exists()
    assert transcript.is_file()


def test_open_adds_a_tracking_row_with_only_repository_metadata_and_keeps_the_issue_text(
    repo: Repo, tracked_env: Environment, services: Services, github: FakeGitHub
) -> None:
    github.issues[5] = "Active handoffs.\n\n## Done\n- older work\n"

    opened = actions.open_worker(
        tracked_env,
        services,
        None,
        BranchTarget(branch="feature/task"),
        "",
        "opencode",
        None,
        "new-change",
        3,
        date(2026, 12, 11),
    )

    assert opened["tracker"] == {"issue": 5, "kind": "synced"}
    body = github.issues[5]
    assert body.startswith("Active handoffs.\n\n## Done\n- older work\n\n")
    assert TrackerBoard.from_issue_body(body).entries == (
        TrackerEntry.started("feature/task", "new-change", None, 3, None, date(2026, 12, 11)),
    )
    private = [opened["worktree"], str(repo.root), opened["worker_session_id"], opened["terminal"], opened["space_id"]]
    assert [value for value in private if value in body] == []


def test_without_a_tracking_issue_open_track_and_remove_touch_no_issue(
    env: Environment, services: Services, timing: WaitTiming, calls: Calls, opened: dict[str, Any]
) -> None:
    tracked = actions.track(env, services, date(2026, 12, 11), "task", None, None, None, "implementing")
    removed = actions.remove(env, services, timing, "task")

    assert opened["tracker"] == tracked["tracker"] == removed["tracker"] == {"kind": "disabled"}
    assert [call for call in calls if call[1] in ("issue_body", "set_issue_body")] == []


def test_open_keeps_its_worker_when_the_tracking_issue_cannot_be_read(
    tracked_env: Environment, services: Services, github: FakeGitHub
) -> None:
    del github.issues[5]

    opened = actions.open_worker(
        tracked_env,
        services,
        None,
        BranchTarget(branch="task"),
        "",
        "opencode",
        None,
        "new-change",
        None,
        date(2026, 12, 11),
    )

    assert opened["tracker"]["kind"] == "failed"
    assert "Could not resolve to an issue" in opened["tracker"]["error"]
    assert tracked_env.handle_path("task").is_file()


def test_track_updates_the_row_on_the_given_date_and_keeps_other_rows(
    tracked_env: Environment, services: Services, github: FakeGitHub, handle: Handle
) -> None:
    rows = (
        TrackerEntry.started("task", "new-change", None, None, None, date(2026, 12, 11)),
        TrackerEntry.started("other", "research-issue", None, 8, None, date(2026, 12, 11)),
    )
    github.issues[5] = TrackerBoard(before="", entries=rows, after="").render()

    tracked = actions.track(tracked_env, services, date(2030, 1, 2), "task", None, 42, None, "in-review")

    assert tracked["tracker"] == {"issue": 5, "kind": "synced"}
    assert TrackerBoard.from_issue_body(github.issues[5]).entries == (
        TrackerEntry.started("task", "new-change", 42, None, "in-review", date(2030, 1, 2)),
        rows[1],
    )


def test_track_adds_a_missing_row_only_with_a_recipe(
    tracked_env: Environment, services: Services, github: FakeGitHub, handle: Handle
) -> None:
    github.issues[5] = "Active handoffs.\n"

    with pytest.raises(HandoffError, match="pass --recipe"):
        actions.track(tracked_env, services, date(2026, 12, 11), "task", None, None, None, "implementing")
    actions.track(tracked_env, services, date(2026, 12, 11), "task", "new-change", 42, None, "in-review")

    assert TrackerBoard.from_issue_body(github.issues[5]).entries == (
        TrackerEntry.started("task", "new-change", 42, None, "in-review", date(2026, 12, 11)),
    )


@pytest.mark.parametrize(
    ("branch", "recipe", "pr", "stage", "refusal"),
    [
        ("other", None, None, "blocked", "no handoff for other"),
        ("task", None, None, None, "changes nothing"),
        ("task", "research-issue", 4, None, "research-issue has no PR"),
    ],
)
def test_track_refuses_without_effect(
    tracked_env: Environment,
    services: Services,
    github: FakeGitHub,
    handle: Handle,
    branch: str,
    recipe: Any,
    pr: int | None,
    stage: Any,
    refusal: str,
) -> None:
    with pytest.raises(HandoffError, match=refusal):
        actions.track(tracked_env, services, date(2026, 12, 12), branch, recipe, pr, None, stage)

    assert github.issues == {5: ""}


def test_track_fails_when_the_issue_cannot_be_written(
    tracked_env: Environment, services: Services, github: FakeGitHub, handle: Handle
) -> None:
    github.edit_error = "HTTP 403: Resource not accessible"

    with pytest.raises(HandoffError, match="HTTP 403"):
        actions.track(tracked_env, services, date(2026, 12, 11), "task", "new-change", None, None, "blocked")

    assert github.issues == {5: ""}


def test_remove_deletes_only_its_row(
    tracked_env: Environment, services: Services, timing: WaitTiming, github: FakeGitHub
) -> None:
    other = TrackerEntry.started("other", "new-change", None, None, None, date(2026, 12, 11))
    github.issues[5] = TrackerBoard(before="", entries=(other,), after="").render()
    actions.open_worker(
        tracked_env,
        services,
        None,
        BranchTarget(branch="task"),
        "",
        "opencode",
        None,
        "new-change",
        None,
        date(2026, 12, 11),
    )

    removed = actions.remove(tracked_env, services, timing, "task")

    assert removed["tracker"] == {"issue": 5, "kind": "synced"}
    assert TrackerBoard.from_issue_body(github.issues[5]).entries == (other,)


def test_remove_finishes_locally_when_the_tracking_issue_cannot_be_read(
    tracked_env: Environment, services: Services, timing: WaitTiming, github: FakeGitHub
) -> None:
    opened = actions.open_worker(
        tracked_env,
        services,
        None,
        BranchTarget(branch="task"),
        "",
        "opencode",
        None,
        "new-change",
        None,
        date(2026, 12, 11),
    )
    del github.issues[5]

    removed = actions.remove(tracked_env, services, timing, "task")

    assert removed["tracker"]["kind"] == "failed"
    assert not Path(opened["worktree"]).exists()
    assert not tracked_env.handle_path("task").exists()


def test_an_unusable_tracking_setting_fails_only_the_tracking(
    repo: Repo, services: Services, timing: WaitTiming, calls: Calls
) -> None:
    env = Environment.from_values(
        repo.checkout,
        repo.common_dir,
        repo.root,
        Path("/cli/handoff.py"),
        {"HC_TERMINAL_ID": "t0", "OPENCODE_SESSION_ID": "ses_coordinator", "HANDOFF_TRACKER_ISSUE": "five"},
    )

    opened = actions.open_worker(
        env, services, None, BranchTarget(branch="task"), "", "opencode", None, "new-change", None, date(2026, 12, 11)
    )
    with pytest.raises(HandoffError, match="HANDOFF_TRACKER_ISSUE"):
        actions.track(env, services, date(2026, 12, 11), "task", None, None, None, "blocked")
    removed = actions.remove(env, services, timing, "task")

    assert opened["tracker"]["kind"] == removed["tracker"]["kind"] == "failed"
    assert not Path(opened["worktree"]).exists()
    assert [call for call in calls if call[1] in ("issue_body", "set_issue_body")] == []


def test_remove_of_a_branch_without_a_row_leaves_the_issue_unedited(
    tracked_env: Environment, services: Services, timing: WaitTiming, github: FakeGitHub, calls: Calls
) -> None:
    actions.open_worker(
        tracked_env,
        services,
        None,
        BranchTarget(branch="task"),
        "",
        "opencode",
        None,
        "new-change",
        None,
        date(2026, 12, 11),
    )
    github.issues[5] = "Notes without a table.\n"
    edits = calls.count(("github", "set_issue_body", 5))

    removed = actions.remove(tracked_env, services, timing, "task")

    assert removed["tracker"] == {"issue": 5, "kind": "synced"}
    assert calls.count(("github", "set_issue_body", 5)) == edits
    assert github.issues[5] == "Notes without a table.\n"


def test_bare_pr_preparation_starts_at_pr_head_and_tracks_it(
    tracked_env: Environment,
    services: Services,
    git: Commands,
    github: FakeGitHub,
    task_pr: PullRequestTarget,
    pushed_task: str,
    calls: Calls,
) -> None:
    today = date(2026, 12, 11)
    prepared = actions.open_worktree(tracked_env, services, task_pr, today)
    worktree = Path(prepared["worktree"])

    assert git.run(["git", "rev-parse", "HEAD"], cwd=worktree) == pushed_task == prepared["start_sha"]
    assert prepared["base"]["branch"] == "main"
    assert prepared["review"]["merge_base"] == git.run(["git", "rev-parse", "HEAD^"], cwd=worktree)
    assert TrackerBoard.from_issue_body(github.issues[5]).entries == (
        TrackerEntry.started("task", "continue-pr", 7, None, None, today),
    )

    actions.track(tracked_env, services, today, "task", None, None, 42, "in-review")

    assert TrackerBoard.from_issue_body(github.issues[5]).entries == (
        TrackerEntry.started("task", "continue-pr", 7, 42, "in-review", today),
    )
    assert all(call[0] == "github" for call in calls)


def test_bare_pr_refuses_a_fork_before_creating_a_worktree(
    env: Environment, services: Services, github: FakeGitHub, task_pr: PullRequestTarget
) -> None:
    github.prs[7]["isCrossRepository"] = True

    with pytest.raises(HandoffError, match="fork"):
        actions.open_worktree(env, services, task_pr, date(2026, 12, 11))

    assert not env.worktree_for("task").exists()
    assert not env.handle_path("task").exists()


@pytest.mark.parametrize(
    ("target", "recipe", "pr"),
    [(BranchTarget(branch="task"), "new-change", None), (PullRequestTarget(number=7), "continue-pr", 7)],
)
def test_open_adopts_the_existing_worktree_with_commits_edits_and_tracker_issue(
    tracked_env: Environment,
    services: Services,
    git: Commands,
    github: FakeGitHub,
    task_pr: PullRequestTarget,
    target: HandoffTarget,
    recipe: Any,
    pr: int | None,
) -> None:
    today = date(2026, 12, 11)
    prepared = actions.open_worktree(tracked_env, services, target, today)
    worktree = Path(prepared["worktree"])
    actions.track(tracked_env, services, today, "task", None, None, 42, None)
    git.run(["git", "commit", "--quiet", "--allow-empty", "-m", "local"], cwd=worktree)
    local_head = git.run(["git", "rev-parse", "HEAD"], cwd=worktree)
    (worktree / "README.md").write_text("local edits")

    opened = actions.open_worker(tracked_env, services, None, target, "", "opencode", None, recipe, None, today)

    assert opened["worktree"] == prepared["worktree"]
    assert opened["start_sha"] == local_head != prepared["start_sha"]
    assert opened["review"] == prepared["review"]
    assert git.run(["git", "rev-parse", "HEAD"], cwd=worktree) == local_head
    assert (worktree / "README.md").read_text() == "local edits"
    assert git_ops.load_handle(tracked_env, "task").worktree == worktree
    assert TrackerBoard.from_issue_body(github.issues[5]).entries == (
        TrackerEntry.started("task", recipe, pr, 42, None, today),
    )


def test_open_refuses_to_adopt_a_worktree_prepared_for_a_different_pr(
    env: Environment,
    services: Services,
    github: FakeGitHub,
    task_pr: PullRequestTarget,
    opencode: FakeOpenCode,
) -> None:
    today = date(2026, 12, 11)
    actions.open_worktree(env, services, task_pr, today)
    github.prs[8] = github.prs[7]

    with pytest.raises(HandoffError, match="different target"):
        actions.open_worker(
            env, services, None, PullRequestTarget(number=8), "", "opencode", None, "continue-pr", None, today
        )

    assert list(opencode.sessions) == ["ses_coordinator"]
    saved = git_ops.load_saved_handle(env, "task")
    assert isinstance(saved, WorktreeHandle) and saved.origin == task_pr


@pytest.mark.parametrize("origin", [DefaultBranchStart(), ExplicitBranchStart(branch="base")])
def test_open_adopts_a_worktree_using_its_saved_base(
    env: Environment, services: Services, git: Commands, origin: BranchOrigin
) -> None:
    # Given
    today = date(2026, 12, 11)
    base_worktree = env.home / "base-worktree"
    git.run(["git", "worktree", "add", "--quiet", "-b", "base", str(base_worktree)], cwd=env.checkout)
    git.run(["git", "commit", "--quiet", "--allow-empty", "-m", "base change"], cwd=base_worktree)
    fork_point = git.run(["git", "rev-parse", "HEAD"], cwd=base_worktree)
    prepared = actions.open_worktree(
        env, services, BranchTarget(branch="task", origin=ExplicitBranchStart(branch="base")), today
    )
    worktree = Path(prepared["worktree"])
    git.run(["git", "commit", "--quiet", "--allow-empty", "-m", "task change"], cwd=worktree)
    head = git.run(["git", "rev-parse", "HEAD"], cwd=worktree)
    git.run(["git", "commit", "--quiet", "--allow-empty", "-m", "new base change"], cwd=base_worktree)
    base_tip = git.run(["git", "rev-parse", "HEAD"], cwd=base_worktree)

    # When
    opened = actions.open_worker(
        env, services, None, BranchTarget(branch="task", origin=origin), "", "opencode", None, "new-change", None, today
    )

    # Then
    assert opened["worktree"] == prepared["worktree"]
    assert opened["start_sha"] == head
    assert opened["base"] == {"branch": "base", "sha": base_tip}
    assert opened["review"] == {"merge_base": fork_point}


def test_open_refuses_to_adopt_a_worktree_with_a_different_explicit_base(
    env: Environment, services: Services, git: Commands, opencode: FakeOpenCode
) -> None:
    # Given
    today = date(2026, 12, 11)
    git.run(["git", "branch", "base"], cwd=env.checkout)
    actions.open_worktree(env, services, BranchTarget(branch="task", origin=ExplicitBranchStart(branch="base")), today)
    saved = git_ops.load_saved_handle(env, "task")
    requested = BranchTarget(branch="task", origin=ExplicitBranchStart(branch="main"))

    # When
    with pytest.raises(HandoffError, match="different target"):
        actions.open_worker(env, services, None, requested, "", "opencode", None, "new-change", None, today)

    # Then
    assert git_ops.load_saved_handle(env, "task") == saved
    assert list(opencode.sessions) == ["ses_coordinator"]


@pytest.mark.parametrize("switch", [["--detach"], ["-c", "another"]])
def test_open_refuses_to_adopt_a_worktree_no_longer_on_its_branch(
    env: Environment,
    services: Services,
    git: Commands,
    bare: WorktreeHandle,
    opencode: FakeOpenCode,
    switch: list[str],
) -> None:
    git.run(["git", "switch", "--quiet", *switch], cwd=bare.worktree)

    with pytest.raises(HandoffError, match="is not on branch task"):
        actions.open_worker(
            env,
            services,
            None,
            BranchTarget(branch="task"),
            "",
            "opencode",
            None,
            "new-change",
            None,
            date(2026, 12, 11),
        )

    assert list(opencode.sessions) == ["ses_coordinator"]
    assert git_ops.load_saved_handle(env, "task") == bare


def test_open_does_not_adopt_a_worktree_with_an_active_worker(
    env: Environment,
    services: Services,
    opened: dict[str, Any],
    herdr: FakeApp,
    opencode: FakeOpenCode,
) -> None:
    with pytest.raises(HandoffError, match="a handoff for task already exists"):
        actions.open_worker(
            env,
            services,
            None,
            BranchTarget(branch="task"),
            "",
            "opencode",
            None,
            "new-change",
            None,
            date(2026, 12, 11),
        )

    assert len(herdr.panes) == 1
    assert list(opencode.sessions) == ["ses_coordinator", opened["worker_session_id"]]


def test_failed_adoption_keeps_the_bare_handle_and_edits(
    env: Environment,
    services: Services,
    bare: WorktreeHandle,
    opencode: FakeOpenCode,
    herdr: FakeApp,
) -> None:
    herdr.open_error = "pane failed"
    edited = bare.worktree / "README.md"
    edited.write_text("local edits")

    with pytest.raises(HandoffError, match="pane failed") as error:
        actions.open_worker(
            env,
            services,
            None,
            BranchTarget(branch="task"),
            "",
            "opencode",
            None,
            "new-change",
            None,
            date(2026, 12, 11),
        )

    assert git_ops.load_saved_handle(env, "task") == bare
    assert edited.read_text() == "local edits"
    assert next(session for session in opencode.sessions if session != "ses_coordinator") in str(error.value)


@pytest.mark.parametrize(
    "command",
    [actions.stop, lambda env, services, timing, branch: actions.send(env, services, timing, branch, "brief")],
)
def test_worker_commands_refuse_a_bare_worktree(
    env: Environment,
    services: Services,
    timing: WaitTiming,
    bare: WorktreeHandle,
    calls: Calls,
    command: Callable[[Environment, Services, WaitTiming, str], object],
) -> None:
    with pytest.raises(HandoffError, match="has no worker"):
        command(env, services, timing, "task")

    assert calls == []
    assert git_ops.load_saved_handle(env, "task") == bare
    assert bare.worktree.is_dir()


def test_remove_a_bare_worktree_copies_notes_and_leaves_no_worker_state(
    env: Environment,
    services: Services,
    timing: WaitTiming,
    bare: WorktreeHandle,
    calls: Calls,
) -> None:
    note = Path(".agents/plans/task.md")
    for directory, text in [(env.checkout, "coordinator note"), (bare.worktree, "worktree note")]:
        path = directory / note
        path.parent.mkdir(parents=True)
        path.write_text(text)

    removed = actions.remove(env, services, timing, "task")

    renamed = Path(removed["renamed_notes"][str(note)])
    assert (env.checkout / renamed).read_text() == "worktree note"
    assert (env.checkout / note).read_text() == "coordinator note"
    assert "session_kept" not in removed
    assert not bare.worktree.exists()
    assert not env.handle_path("task").exists()
    assert all(call[0] == "github" for call in calls)


def test_remove_a_bare_worktree_refuses_to_lose_unpushed_commits(
    env: Environment,
    services: Services,
    timing: WaitTiming,
    bare: WorktreeHandle,
    git: Commands,
) -> None:
    git.run(["git", "commit", "--quiet", "--allow-empty", "-m", "local"], cwd=bare.worktree)
    head = git.run(["git", "rev-parse", "HEAD"], cwd=bare.worktree)

    with pytest.raises(HandoffError, match="not kept by origin/main or any surviving local branch"):
        actions.remove(env, services, timing, "task")

    assert git.run(["git", "rev-parse", "HEAD"], cwd=bare.worktree) == head
    assert git_ops.load_saved_handle(env, "task") == bare


def test_remove_accepts_a_stacked_child_with_no_unique_commits(
    env: Environment, services: Services, timing: WaitTiming, git: Commands, stacked_worktree: Path
) -> None:
    # Given
    parent_tip = git.run(["git", "rev-parse", "refs/heads/parent"], cwd=env.checkout)

    # When
    removed = actions.remove(env, services, timing, "child")

    # Then
    assert removed["branch_deleted"] == "child"
    assert not stacked_worktree.exists()
    assert git.run(["git", "branch", "--list", "child"], cwd=env.checkout) == ""
    assert git.run(["git", "rev-parse", "refs/heads/parent"], cwd=env.checkout) == parent_tip


@pytest.mark.parametrize("stale_branch", ["child", "old-parent"])
def test_remove_refuses_a_stacked_child_with_a_unique_commit_despite_a_stale_origin_ref(
    env: Environment, services: Services, timing: WaitTiming, git: Commands, stacked_worktree: Path, stale_branch: str
) -> None:
    # Given
    git.run(["git", "commit", "--quiet", "--allow-empty", "-m", "child change"], cwd=stacked_worktree)
    child_tip = git.run(["git", "rev-parse", "HEAD"], cwd=stacked_worktree)
    git.run(["git", "update-ref", f"refs/remotes/origin/{stale_branch}", child_tip], cwd=env.checkout)
    saved = git_ops.load_saved_handle(env, "child")

    # When
    with pytest.raises(HandoffError) as error:
        actions.remove(env, services, timing, "child")

    # Then
    assert "child change" in str(error.value)
    assert "parent change" not in str(error.value)
    assert git.run(["git", "rev-parse", "HEAD"], cwd=stacked_worktree) == child_tip
    assert git_ops.load_saved_handle(env, "child") == saved


def test_remove_from_the_target_worktree_keeps_it_and_its_notes(
    env: Environment,
    services: Services,
    timing: WaitTiming,
    bare: WorktreeHandle,
    calls: Calls,
) -> None:
    note = bare.worktree / ".agents/plans/task.md"
    note.parent.mkdir(parents=True)
    note.write_text("keep this note")

    with pytest.raises(HandoffError, match="from the coordinator's checkout"):
        actions.remove(env.model_copy(update={"checkout": bare.worktree}), services, timing, "task")

    assert note.read_text() == "keep this note"
    assert git_ops.load_saved_handle(env, "task") == bare
    assert calls == []


def test_review_uses_the_requested_commits_even_when_head_advanced(
    env: Environment,
    services: Services,
    timing: WaitTiming,
    git: Commands,
    opened: dict[str, Any],
    calls: Calls,
    opencode: FakeOpenCode,
) -> None:
    worktree = Path(opened["worktree"])
    git.run(["git", "commit", "--quiet", "--allow-empty", "-m", "review me"], cwd=worktree)
    head = git.run(["git", "rev-parse", "HEAD"], cwd=worktree)
    git.run(["git", "commit", "--quiet", "--allow-empty", "-m", "later"], cwd=worktree)
    scope = f"{opened['start_sha']}..{head}"
    request = ReviewRequest.from_cli(scope, [["just check", "passed"]])
    calls.clear()
    opencode.on_wait = lambda session_id: opencode.complete(session_id, "Review complete")

    result = actions.review(env, services, timing, "task", request)

    [(session_id, prompt)] = opencode.prompts
    assert scope in prompt
    assert "just check" in prompt and "passed" in prompt
    assert calls == [
        ("opencode", "create_session", {"title": "Review task", "location": {"directory": str(worktree)}}),
        ("herdr", "split_pane", worktree, ["opencode-native", "--session", session_id]),
        ("opencode", "wait_until_idle", session_id),
    ]
    assert result == {"branch": "task", "range": scope, "report": "Review complete"}


def test_review_omits_guidance_when_both_review_files_are_absent(
    env: Environment,
    services: Services,
    timing: WaitTiming,
    review_request: ReviewRequest,
    opencode: FakeOpenCode,
    tmp_path: Path,
) -> None:
    script = tmp_path / "cli-owner/.agents/skills/handoff/cli/handoff.py"
    review_env = env.model_copy(update={"cli_path": script})
    opencode.on_wait = lambda session_id: opencode.complete(session_id, "Review complete")

    actions.review(review_env, services, timing, "task", review_request)

    [(_, prompt)] = opencode.prompts
    assert "REVIEW.md" not in prompt


def test_review_refuses_a_missing_commit_or_blob_and_a_nonancestor_base(
    env: Environment,
    services: Services,
    timing: WaitTiming,
    git: Commands,
    opened: dict[str, Any],
    calls: Calls,
) -> None:
    worktree = Path(opened["worktree"])
    base = opened["start_sha"]
    git.run(["git", "commit", "--quiet", "--allow-empty", "-m", "review me"], cwd=worktree)
    head = git.run(["git", "rev-parse", "HEAD"], cwd=worktree)
    blob = git.run(["git", "rev-parse", "HEAD:README.md"], cwd=worktree)
    calls.clear()

    for invalid_head in ("0" * 40, blob):
        with pytest.raises(HandoffError, match="is not a commit"):
            actions.review(env, services, timing, "task", ReviewRequest.from_cli(f"{base}..{invalid_head}", []))
    with pytest.raises(HandoffError, match="is not an ancestor"):
        actions.review(env, services, timing, "task", ReviewRequest.from_cli(f"{head}..{base}", []))

    assert calls == []


def test_review_refuses_to_run_from_inside_the_worker_worktree(
    env: Environment,
    services: Services,
    timing: WaitTiming,
    opened: dict[str, Any],
    calls: Calls,
) -> None:
    source = env.model_copy(update={"checkout": Path(opened["worktree"])})
    request = ReviewRequest.from_cli(f"{'a' * 40}..{'b' * 40}", [])
    calls.clear()

    with pytest.raises(HandoffError, match="from the coordinator's checkout"):
        actions.review(source, services, timing, "task", request)

    assert calls == []


def test_review_refuses_a_worktree_without_a_worker(
    env: Environment, services: Services, timing: WaitTiming, bare: WorktreeHandle, calls: Calls
) -> None:
    calls.clear()
    with pytest.raises(HandoffError, match="has no worker"):
        actions.review(env, services, timing, bare.branch, ReviewRequest.from_cli(f"{'a' * 40}..{'b' * 40}", []))
    assert calls == []


def test_fresh_review_cancels_queued_input_interrupts_and_replaces_the_split(
    env: Environment,
    services: Services,
    timing: WaitTiming,
    opencode: FakeOpenCode,
    herdr: FakeApp,
    review_request: ReviewRequest,
    review_path: Path,
    saved_reviewer: ReviewSession,
    calls: Calls,
) -> None:
    previous_id = saved_reviewer.session_id
    opencode.steer(previous_id, "older review")

    actions.review(env, services, timing, "task", review_request)

    updated = git_ops.load_review(review_path)
    assert updated is not None and updated.session_id != previous_id
    assert opencode.inbox(previous_id) == []
    assert opencode.session(previous_id)["outcome"] == "interrupted"
    assert herdr.panes[0].live_splits == {updated.split}
    assert calls.index(("opencode", "interrupt", previous_id)) < calls.index(
        ("herdr", "close_split", saved_reviewer.split)
    )


@pytest.mark.parametrize("run_review", [actions.review, actions.continue_review])
def test_dead_worker_refuses_review_without_touching_previous_reviewer(
    env: Environment,
    services: Services,
    timing: WaitTiming,
    opencode: FakeOpenCode,
    herdr: FakeApp,
    review_request: ReviewRequest,
    review_path: Path,
    saved_reviewer: ReviewSession,
    calls: Calls,
    run_review: Callable[[Environment, Services, WaitTiming, str, ReviewRequest], dict[str, Any]],
) -> None:
    [worker] = herdr.panes
    worker.state = ExitedPane(evidence={})
    opencode.steer(saved_reviewer.session_id, "older review")
    calls.clear()
    session_ids = set(opencode.sessions)
    record = review_path.read_bytes()

    with pytest.raises(HandoffError, match="worker pane is gone"):
        run_review(env, services, timing, "task", review_request)

    assert calls == []
    assert set(opencode.sessions) == session_ids
    assert saved_reviewer.session_id in opencode.active()
    assert worker.live_splits == {saved_reviewer.split}
    assert review_path.read_bytes() == record


def test_missing_reviewer_executable_refuses_fresh_review_before_open_code_changes(
    env: Environment,
    services: Services,
    timing: WaitTiming,
    git: Commands,
    herdr: FakeApp,
    review_request: ReviewRequest,
    review_path: Path,
    saved_reviewer: ReviewSession,
    tmp_path: Path,
    calls: Calls,
) -> None:
    bin_dir = tmp_path / "without-reviewer"
    bin_dir.mkdir()
    (bin_dir / "git").symlink_to(git.executable("git"))
    commands = Commands(environment={**git.environment, "PATH": str(bin_dir)})
    calls.clear()

    with pytest.raises(HandoffError, match="opencode-native is not on PATH"):
        actions.review(env, replace(services, commands=commands), timing, "task", review_request)

    assert calls == []
    assert git_ops.load_review(review_path) == saved_reviewer
    assert herdr.panes[0].live_splits == {saved_reviewer.split}


def test_continue_reattaches_the_same_session_when_the_split_was_closed(
    env: Environment,
    services: Services,
    timing: WaitTiming,
    opencode: FakeOpenCode,
    herdr: FakeApp,
    review_request: ReviewRequest,
    review_path: Path,
    saved_reviewer: ReviewSession,
) -> None:
    herdr.panes[0].live_splits.clear()

    actions.continue_review(env, services, timing, "task", review_request)

    updated = git_ops.load_review(review_path)
    assert updated is not None and updated.session_id == saved_reviewer.session_id
    assert updated.split != saved_reviewer.split and herdr.panes[0].live_splits == {updated.split}
    assert opencode.prompts[-1][0] == updated.session_id


def test_continue_without_a_saved_reviewer_does_not_create_one(
    env: Environment, services: Services, timing: WaitTiming, review_request: ReviewRequest, calls: Calls
) -> None:
    calls.clear()
    with pytest.raises(HandoffError, match="no saved reviewer"):
        actions.continue_review(env, services, timing, "task", review_request)
    assert calls == []


def test_review_waits_while_its_input_is_queued(
    env: Environment,
    services: Services,
    timing: WaitTiming,
    opencode: FakeOpenCode,
    clock: Clock,
    review_request: ReviewRequest,
) -> None:
    clock.events.append(lambda: opencode.complete(opencode.prompts[-1][0], "Review complete"))

    assert actions.review(env, services, timing, "task", review_request)["report"] == "Review complete"
    assert clock.pauses == 1


def test_continue_refuses_to_return_an_older_report(
    env: Environment,
    services: Services,
    timing: WaitTiming,
    opencode: FakeOpenCode,
    review_request: ReviewRequest,
    saved_reviewer: ReviewSession,
) -> None:
    opencode.on_wait = lambda session_id: opencode.session(session_id).update(running=False, inbox=[])

    with pytest.raises(HandoffError, match="without a final text reply"):
        actions.continue_review(env, services, timing, "task", review_request)

    assert opencode.prompts[-1][0] == saved_reviewer.session_id


@pytest.mark.parametrize(("finish", "text"), [("tool-calls", "Checking"), ("stop", " ")])
def test_review_requires_final_nonempty_text(
    env: Environment,
    services: Services,
    timing: WaitTiming,
    opencode: FakeOpenCode,
    review_request: ReviewRequest,
    finish: str,
    text: str,
) -> None:
    opencode.on_wait = lambda session_id: opencode.complete(session_id, text, finish=finish)
    with pytest.raises(HandoffError, match="without a final text reply"):
        actions.review(env, services, timing, "task", review_request)


def test_stop_interrupts_the_reviewer_and_clears_its_split_and_record(
    env: Environment,
    services: Services,
    timing: WaitTiming,
    opencode: FakeOpenCode,
    herdr: FakeApp,
    saved_reviewer: ReviewSession,
    review_path: Path,
) -> None:
    opencode.steer(saved_reviewer.session_id, "pending")

    actions.stop(env, services, timing, "task")

    assert opencode.inbox(saved_reviewer.session_id) == []
    assert opencode.session(saved_reviewer.session_id)["outcome"] == "interrupted"
    assert not review_path.exists()
    assert not herdr.panes[0].live_splits and not herdr.panes[0].closed


def test_remove_interrupts_the_reviewer_and_closes_its_split_with_the_worker(
    env: Environment,
    services: Services,
    timing: WaitTiming,
    opencode: FakeOpenCode,
    herdr: FakeApp,
    git: Commands,
    saved_reviewer: ReviewSession,
    review_path: Path,
) -> None:
    git.run(["git", "push", "--quiet", "origin", "task"], cwd=env.checkout)
    opencode.steer(saved_reviewer.session_id, "pending")

    actions.remove(env, services, timing, "task")

    assert opencode.session(saved_reviewer.session_id)["outcome"] == "interrupted"
    assert not review_path.parent.exists()
    assert not herdr.panes[0].live_splits and herdr.panes[0].closed


def test_refused_remove_interrupts_the_reviewer_but_keeps_its_split_and_record(
    env: Environment,
    services: Services,
    timing: WaitTiming,
    opencode: FakeOpenCode,
    herdr: FakeApp,
    saved_reviewer: ReviewSession,
    review_path: Path,
) -> None:
    opencode.steer(saved_reviewer.session_id, "pending")

    with pytest.raises(HandoffError, match="not kept by origin/main or any surviving local branch"):
        actions.remove(env, services, timing, "task")

    assert opencode.session(saved_reviewer.session_id)["outcome"] == "interrupted"
    assert git_ops.load_review(review_path) == saved_reviewer
    assert herdr.panes[0].live_splits == {saved_reviewer.split}
    assert not herdr.panes[0].closed
