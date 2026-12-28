"""Worktree plans and removal reachability against real Git repositories."""

from dataclasses import replace
from pathlib import Path

import pytest
from fakes import GitHubScript, Repo

import git_ops
from actions import Handoff
from models import BranchName, HandoffError
from services import Commands


def test_pr_plan_uses_origin_head_and_stacked_merge_base(
    context: Handoff,
    git: Commands,
    repo: Repo,
    github_script: GitHubScript,
) -> None:
    # GIVEN
    git.run(["git", "switch", "-c", "parent"], cwd=repo.checkout)
    git.run(["git", "commit", "--allow-empty", "-m", "parent"], cwd=repo.checkout)
    fork = git.run(["git", "rev-parse", "HEAD"], cwd=repo.checkout)
    git.run(["git", "switch", "-c", "task"], cwd=repo.checkout)
    git.run(["git", "commit", "--allow-empty", "-m", "task"], cwd=repo.checkout)
    head = git.run(["git", "rev-parse", "HEAD"], cwd=repo.checkout)
    git.run(["git", "push", "origin", "parent", "task"], cwd=repo.checkout)
    git.run(["git", "switch", "parent"], cwd=repo.checkout)
    git.run(["git", "commit", "--allow-empty", "-m", "parent advanced"], cwd=repo.checkout)
    base = git.run(["git", "rev-parse", "HEAD"], cwd=repo.checkout)
    git.run(["git", "push", "origin", "HEAD:parent"], cwd=repo.checkout)
    git.run(["git", "switch", "main"], cwd=repo.checkout)
    git.run(["git", "branch", "-D", "task"], cwd=repo.checkout)
    github_script.prs[5] = {
        "headRefName": "task",
        "headRefOid": head,
        "baseRefName": "parent",
        "isCrossRepository": False,
    }

    # WHEN
    result = context.open_worktree(None, None, 5)

    # THEN
    tree = context.env.worktree_for(BranchName("task"))
    assert git.run(["git", "rev-parse", "HEAD"], cwd=tree) == result["start_sha"] == head
    assert result["base"] == {"branch": "parent", "sha": base} and result["review"] == {"merge_base": fork}
    assert git.run(["git", "rev-parse", "--abbrev-ref", "@{upstream}"], cwd=tree) == "origin/task"


@pytest.mark.parametrize(
    "pr_fields",
    [
        {"isCrossRepository": True},
        {"headRefOid": "wrong"},
        {"baseRefName": "missing"},
    ],
)
def test_unusable_pr_leaves_no_local_branch_or_worktree(
    context: Handoff,
    git: Commands,
    repo: Repo,
    github_script: GitHubScript,
    pr_fields: dict[str, object],
) -> None:
    # GIVEN
    sha = git.run(["git", "rev-parse", "HEAD"], cwd=repo.checkout)
    git.run(["git", "push", "origin", "HEAD:task"], cwd=repo.checkout)
    github_script.prs[5] = {
        "headRefName": "task",
        "headRefOid": sha,
        "baseRefName": "main",
        "isCrossRepository": False,
        **pr_fields,
    }

    # WHEN
    with pytest.raises(HandoffError):
        context.open_worktree(None, None, 5)

    # THEN
    assert git.capture(["git", "show-ref", "--verify", "refs/heads/task"], cwd=repo.checkout).returncode
    assert context.env.load(BranchName("task"), missing_ok=True) is None
    assert not context.env.worktree_for(BranchName("task")).exists()


def test_pr_refuses_a_diverged_local_head(
    context: Handoff, git: Commands, repo: Repo, github_script: GitHubScript
) -> None:
    # GIVEN
    sha = git.run(["git", "rev-parse", "HEAD"], cwd=repo.checkout)
    git.run(["git", "push", "origin", "HEAD:task"], cwd=repo.checkout)
    git.run(["git", "commit", "--allow-empty", "-m", "local"], cwd=repo.checkout)
    git.run(["git", "branch", "task"], cwd=repo.checkout)
    github_script.prs[5] = {"headRefName": "task", "headRefOid": sha, "baseRefName": "main", "isCrossRepository": False}

    # WHEN
    with pytest.raises(HandoffError):
        context.open_worktree(None, None, 5)

    # THEN
    assert git.run(["git", "rev-parse", "task"], cwd=repo.checkout) != sha
    assert not context.env.worktree_for(BranchName("task")).exists()


def test_occupied_worktree_path_leaves_no_branch(context: Handoff, repo: Repo, git: Commands) -> None:
    # GIVEN
    path = context.env.worktree_for(BranchName("task"))
    path.mkdir(parents=True)
    (path / "keep").touch()

    # WHEN
    with pytest.raises(HandoffError):
        context.open_worktree("task", None, None)

    # THEN
    assert (path / "keep").exists()
    assert git.capture(["git", "show-ref", "--verify", "refs/heads/task"], cwd=repo.checkout).returncode


def test_unique_local_commit_refuses_removal(context: Handoff, prepared: Path, git: Commands) -> None:
    # GIVEN
    git.run(["git", "commit", "--allow-empty", "-m", "only here"], cwd=prepared)
    sha = git.run(["git", "rev-parse", "HEAD"], cwd=prepared)
    (prepared / "untracked").touch()
    bound = context.bind(context.env.require(BranchName("task")))

    # WHEN
    with pytest.raises(HandoffError):
        context.remove(bound)

    # THEN
    assert git.run(["git", "rev-parse", "HEAD"], cwd=prepared) == sha
    assert (prepared / "untracked").exists() and context.env.require(BranchName("task")).worktree == prepared


@pytest.mark.parametrize("tracking_branch", ["task", "stale"])
def test_detached_commit_kept_only_by_stale_origin_ref_refuses_removal(
    context: Handoff,
    prepared: Path,
    git: Commands,
    repo: Repo,
    tracking_branch: str,
) -> None:
    # GIVEN
    git.run(["git", "switch", "--detach"], cwd=prepared)
    git.run(["git", "commit", "--allow-empty", "-m", "detached"], cwd=prepared)
    sha = git.run(["git", "rev-parse", "HEAD"], cwd=prepared)
    ref = f"refs/remotes/origin/{tracking_branch}"
    git.run(["git", "update-ref", ref, sha], cwd=repo.checkout)
    bound = context.bind(context.env.require(BranchName("task")))

    # WHEN
    with pytest.raises(HandoffError):
        context.remove(bound)

    # THEN
    assert git.run(["git", "rev-parse", "HEAD"], cwd=prepared) == sha
    assert git.run(["git", "rev-parse", ref], cwd=repo.checkout) == sha


def test_replayed_commit_during_stopped_rebase_refuses_removal(
    context: Handoff,
    prepared: Path,
    git: Commands,
    repo: Repo,
) -> None:
    # GIVEN
    git.run(["git", "switch", "-c", "onto"], cwd=repo.checkout)
    (repo.checkout / "README.md").write_text("conflicting base")
    git.run(["git", "commit", "-am", "base change"], cwd=repo.checkout)
    (prepared / "new").write_text("replay first")
    git.run(["git", "add", "new"], cwd=prepared)
    git.run(["git", "commit", "-m", "clean change"], cwd=prepared)
    (prepared / "README.md").write_text("conflicting task")
    git.run(["git", "commit", "-am", "conflict"], cwd=prepared)
    git.run(["git", "push", "origin", "task"], cwd=repo.checkout)
    assert git.capture(["git", "rebase", "onto"], cwd=prepared).returncode
    replayed = git.run(["git", "rev-parse", "HEAD"], cwd=prepared)
    assert replayed != git.run(["git", "rev-parse", "onto"], cwd=prepared)

    # WHEN
    with pytest.raises(HandoffError):
        context.remove(context.bind(context.env.require(BranchName("task"))))

    # THEN
    assert git.run(["git", "rev-parse", "HEAD"], cwd=prepared) == replayed and (prepared / "new").exists()


@pytest.mark.parametrize("publish", [["push", "origin", "task"], ["branch", "backup", "task"]])
def test_verified_removal_accepts_committed_work_kept_elsewhere(
    context: Handoff,
    prepared: Path,
    git: Commands,
    repo: Repo,
    publish: list[str],
) -> None:
    # GIVEN
    git.run(["git", "commit", "--allow-empty", "-m", "work"], cwd=prepared)
    git.run(["git", *publish], cwd=repo.checkout)
    (prepared / "README.md").write_text("disposable edit")
    (prepared / "HEAD").touch()
    bound = context.bind(context.env.require(BranchName("task")))

    # WHEN
    result = context.remove(bound)

    # THEN
    assert result["branch_deleted"] == "task"
    assert not prepared.exists()
    assert git.capture(["git", "show-ref", "--verify", "refs/heads/task"], cwd=repo.checkout).returncode


def test_verified_removal_accepts_the_exact_squash_merged_tip(
    context: Handoff,
    prepared: Path,
    git: Commands,
    github_script: GitHubScript,
) -> None:
    # GIVEN
    git.run(["git", "commit", "--allow-empty", "-m", "work"], cwd=prepared)
    sha = git.run(["git", "rev-parse", "HEAD"], cwd=prepared)
    github_script.prs[1] = {"headRefName": "task", "headRefOid": sha, "state": "MERGED"}

    # WHEN
    result = context.remove(context.bind(context.env.require(BranchName("task"))))

    # THEN
    assert result["branch_deleted"] == "task" and not prepared.exists()


def test_removal_drops_stale_tracking_ref_and_keeps_notes(
    context: Handoff,
    prepared: Path,
    repo: Repo,
    git: Commands,
) -> None:
    # GIVEN
    git.run(["git", "update-ref", "refs/remotes/origin/task", "task"], cwd=repo.checkout)
    (repo.checkout / ".agents").mkdir()
    (repo.checkout / ".agents/note.md").write_text("keep the original")
    (prepared / ".agents/skills").mkdir(parents=True)
    (prepared / ".agents/note.md").write_text("keep the worker copy")
    (prepared / ".agents/direct.md").write_text("copy directly")
    (prepared / ".agents/skills/cache").touch()

    # WHEN
    result = context.remove(context.bind(context.env.require(BranchName("task"))))

    # THEN
    assert result["renamed_notes"] == {".agents/note.md": ".agents/note.task.md"}
    assert result["remote_ref_dropped"] is True
    assert (repo.checkout / ".agents/note.task.md").read_text() == "keep the worker copy"
    assert (repo.checkout / ".agents/direct.md").read_text() == "copy directly"
    assert not (repo.checkout / ".agents/skills/cache").exists()


def test_remove_refuses_when_invoked_inside_target(context: Handoff, prepared: Path) -> None:
    # GIVEN
    inside = replace(context, env=replace(context.env, cwd=prepared))
    bound = context.bind(context.env.require(BranchName("task")))

    # WHEN
    with pytest.raises(HandoffError):
        inside.remove(bound)

    # THEN
    assert prepared.exists()


@pytest.mark.parametrize("raw", ["../escape", "-option", "path/.hidden", "bad ref"])
def test_branch_input_cannot_escape_its_namespace(git: Commands, raw: str) -> None:
    # GIVEN
    valid = "team/task"

    # WHEN
    with pytest.raises(HandoffError) as refused:
        git_ops.branch_name(git, raw)

    # THEN
    assert raw in str(refused.value)
    assert git_ops.branch_name(git, valid) == valid


@pytest.fixture
def prepared(context: Handoff) -> Path:
    context.open_worktree("task", None, None)
    return context.env.worktree_for(BranchName("task"))
