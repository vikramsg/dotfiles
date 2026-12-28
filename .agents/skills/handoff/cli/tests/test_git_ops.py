"""Real Git reachability and worktree effects."""

from functools import partial
from typing import TYPE_CHECKING, Any

import pytest

from handoff.git_ops import copy_notes, delete_worktree, prepare_worktree, read_pr, verify_removal
from handoff.models import BareHandle, BranchOrigin, HandoffError, PrOrigin
from handoff.runtime import Env, output, run_process
from tests.fakes import run_peer

if TYPE_CHECKING:
    from pathlib import Path


@pytest.mark.parametrize("local", [True, False])
def test_explicit_base_prefers_local_then_origin(checkout: Path, env: Env, tmp_path: Path, *, local: bool) -> None:
    # GIVEN
    tree = tmp_path / "task"
    base = output(run_process(["git", "rev-parse", "HEAD"], env, checkout, None))
    output(run_process(["git", "push", "-q", "origin", "HEAD:base"], env, checkout, None))
    if local:
        output(run_process(["git", "commit", "--allow-empty", "-qm", "Local base"], env, checkout, None))
        output(run_process(["git", "branch", "base"], env, checkout, None))
        base = output(run_process(["git", "rev-parse", "HEAD"], env, checkout, None))
    handle = BareHandle(branch="task", worktree=tree, origin=BranchOrigin(base="base"))

    # WHEN
    start = prepare_worktree(run_process, env, checkout, handle, None, None)

    # THEN
    assert output(run_process(["git", "rev-parse", "HEAD"], env, tree, None)) == start.merge_base == base


def test_pr_prepares_and_adopts_verified_head(checkout: Path, env: Env, tmp_path: Path) -> None:
    # GIVEN
    base = output(run_process(["git", "rev-parse", "HEAD"], env, checkout, None))
    output(run_process(["git", "commit", "--allow-empty", "-qm", "PR"], env, checkout, None))
    head = output(run_process(["git", "rev-parse", "HEAD"], env, checkout, None))
    output(run_process(["git", "push", "-q", "origin", "HEAD:task"], env, checkout, None))
    run = partial(
        run_peer,
        {"prs": {"1": {"headRefName": "task", "headRefOid": head, "baseRefName": "main", "isCrossRepository": False}}},
    )
    pr = read_pr(run, env, checkout, 1)
    handle = BareHandle(branch="task", worktree=tmp_path / "task", origin=PrOrigin(pr=1))

    # WHEN
    created = prepare_worktree(run, env, checkout, handle, None, pr)
    adopted = prepare_worktree(run, env, checkout, handle, handle, pr)

    # THEN
    assert created.head == adopted.head == head
    assert created.merge_base == adopted.merge_base == base
    assert (
        output(run_process(["git", "rev-parse", "--abbrev-ref", "@{upstream}"], env, handle.worktree, None))
        == "origin/task"
    )


def test_fork_pr_is_refused(checkout: Path, env: Env) -> None:
    # GIVEN
    run = partial(
        run_peer,
        {"prs": {"1": {"headRefName": "task", "headRefOid": "fork", "baseRefName": "main", "isCrossRepository": True}}},
    )

    # WHEN
    with pytest.raises(HandoffError):
        read_pr(run, env, checkout, 1)

    # THEN
    assert not output(run_process(["git", "branch", "--list", "task"], env, checkout, None))


@pytest.mark.parametrize("detached", [True, False])
def test_unique_work_is_not_safe_to_remove(checkout: Path, env: Env, tmp_path: Path, *, detached: bool) -> None:
    # GIVEN
    run = partial(run_peer, {})
    handle = BareHandle(branch="task", worktree=tmp_path / "task", origin=BranchOrigin())
    prepare_worktree(run, env, checkout, handle, None, None)
    if detached:
        output(run_process(["git", "switch", "--detach"], env, handle.worktree, None))
    output(run_process(["git", "commit", "--allow-empty", "-qm", "Unique"], env, handle.worktree, None))
    tip = output(run_process(["git", "rev-parse", "HEAD"], env, handle.worktree, None))
    output(run_process(["git", "update-ref", "refs/remotes/origin/task", tip], env, checkout, None))

    # WHEN
    with pytest.raises(HandoffError):
        verify_removal(run, env, checkout, handle)

    # THEN
    assert output(run_process(["git", "rev-parse", "HEAD"], env, handle.worktree, None)) == tip


def test_rebase_conflict_keeps_unpublished_detached_commit(checkout: Path, env: Env, tmp_path: Path) -> None:
    # GIVEN
    handle = BareHandle(branch="task", worktree=tmp_path / "task", origin=BranchOrigin())
    prepare_worktree(run_process, env, checkout, handle, None, None)
    tree = handle.worktree
    output(run_process(["git", "switch", "--detach"], env, tree, None))
    (tree / ".gitignore").write_text("detached\n")
    output(run_process(["git", "commit", "-qam", "Unpublished detached commit"], env, tree, None))
    detached = output(run_process(["git", "rev-parse", "HEAD"], env, tree, None))
    (checkout / ".gitignore").write_text("upstream\n")
    output(run_process(["git", "commit", "-qam", "Conflicting upstream commit"], env, checkout, None))
    output(run_process(["git", "push", "-q", "origin", "main"], env, checkout, None))
    assert run_process(["git", "rebase", "main"], env, tree, None).returncode != 0
    assert output(run_process(["git", "rev-parse", "HEAD"], env, tree, None)) != detached

    # WHEN
    with pytest.raises(HandoffError):
        verify_removal(run_process, env, checkout, handle)

    # THEN
    assert output(run_process(["git", "rev-parse", "REBASE_HEAD"], env, tree, None)) == detached


@pytest.mark.parametrize("note_dir", [".agents/plans", ".agents/implementation-notes", ".agents/research"])
def test_merged_pr_tip_allows_removal_and_copies_only_notes(
    checkout: Path, env: Env, tmp_path: Path, note_dir: str
) -> None:
    # GIVEN
    state: dict[str, Any] = {}
    run = partial(run_peer, state)
    handle = BareHandle(branch="task", worktree=tmp_path / "task", origin=BranchOrigin())
    prepare_worktree(run, env, checkout, handle, None, None)
    output(run_process(["git", "commit", "--allow-empty", "-qm", "Squashed PR"], env, handle.worktree, None))
    tip = output(run_process(["git", "rev-parse", "HEAD"], env, handle.worktree, None))
    state["prs"] = {"1": {"headRefName": "task", "headRefOid": tip, "state": "MERGED"}}
    output(run_process(["git", "update-ref", "refs/remotes/origin/task", tip], env, checkout, None))
    primary_notes = checkout / note_dir
    worker_notes = handle.worktree / note_dir
    primary_notes.mkdir(parents=True)
    worker_notes.mkdir(parents=True)
    (worker_notes / "new.md").write_text("new note")
    (primary_notes / "conflict.md").write_text("primary")
    (worker_notes / "conflict.md").write_text("worker")
    (primary_notes / "identical.md").write_text("same note")
    (worker_notes / "identical.md").write_text("same note")
    (handle.worktree / ".agents/cache").touch()
    (handle.worktree / ".agents/skills").mkdir(parents=True)
    (handle.worktree / ".agents/skills/cache").touch()
    modules = handle.worktree / ".agents/evals/node_modules"
    package = modules / ".pnpm/example@1.0.0/node_modules/example"
    package.mkdir(parents=True)
    (modules / "example").symlink_to(package.relative_to(modules), target_is_directory=True)

    # WHEN
    stale = verify_removal(run, env, checkout, handle)
    notes = copy_notes(run, env, checkout, handle, (note_dir,))
    delete_worktree(run, env, checkout, handle, stale)

    # THEN
    assert stale == "origin/task"
    assert not handle.worktree.exists()
    assert notes["copied_notes"] == [f"{note_dir}/new.md"]
    assert notes["identical_notes"] == [f"{note_dir}/identical.md"]
    assert notes["renamed_notes"] == {f"{note_dir}/conflict.md": f"{note_dir}/conflict.task.md"}
    assert (primary_notes / "new.md").read_text() == "new note"
    assert (primary_notes / "identical.md").read_text() == "same note"
    assert (primary_notes / "conflict.md").read_text() == "primary"
    assert (primary_notes / "conflict.task.md").read_text() == "worker"
    assert not (checkout / ".agents/cache").exists()
    assert not (checkout / ".agents/skills").exists()
    assert not (checkout / ".agents/evals").exists()


def test_empty_note_dirs_preserves_no_ignored_files(checkout: Path, env: Env, tmp_path: Path) -> None:
    # GIVEN
    handle = BareHandle(branch="task", worktree=tmp_path / "task", origin=BranchOrigin())
    prepare_worktree(run_process, env, checkout, handle, None, None)
    notes_dir = handle.worktree / ".agents/plans"
    notes_dir.mkdir(parents=True)
    (notes_dir / "draft.md").touch()

    # WHEN
    notes = copy_notes(run_process, env, checkout, handle, ())

    # THEN
    assert notes == {"copied_notes": [], "identical_notes": [], "renamed_notes": {}}
    assert not (checkout / ".agents").exists()
