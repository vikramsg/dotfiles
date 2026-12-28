"""Tracking issue edits and refusals at the GitHub boundary."""

from dataclasses import replace

import pytest
from fakes import GitHubScript

from actions import Handoff
from models import BranchName, HandoffError
from tracker import TrackerBoard, track


def test_board_preserves_envelope_and_order_when_tracking_and_removing(
    configured: Handoff,
    github_script: GitHubScript,
) -> None:
    # GIVEN
    github_script.issues[6] = f"Preamble\n\n{TrackerBoard.START}\n{TrackerBoard.END}\n\nOther text\n"
    configured.open_worktree("task", None, None)
    configured.open_worktree("other", None, None)
    handle = configured.env.require(BranchName("task"))

    # WHEN
    updated = track(configured.github, handle, configured.today, None, 4, 3, "in-review")
    snapshot = github_script.issues[6]
    removed = configured.remove(configured.bind(handle))

    # THEN
    assert snapshot.startswith("Preamble\n\n") and snapshot.endswith("\n\nOther text\n")
    assert [entry.branch for entry in TrackerBoard.parse(snapshot).entries] == ["task", "other"]
    assert updated["entry"] == {
        "branch": "task",
        "recipe": "new-change",
        "pr": 4,
        "issue": 3,
        "stage": "in-review",
        "updated": "2026-12-28",
    }
    assert removed["tracker"] == {"kind": "synced", "issue": 6}
    assert [entry.branch for entry in TrackerBoard.parse(github_script.issues[6]).entries] == ["other"]


@pytest.mark.parametrize(
    "inner",
    [
        "| not our header |",
        f"{TrackerBoard.HEADER}\n{TrackerBoard.SEPARATOR}\n"
        "| `task` | new-change | | | design | 2026-12-28 |\n"
        "| `task` | new-change | | | design | 2026-12-28 |",
        TrackerBoard.START,
    ],
)
def test_unreadable_board_is_never_overwritten(
    configured: Handoff,
    github_script: GitHubScript,
    inner: str,
) -> None:
    # GIVEN
    body = f"{TrackerBoard.START}\n{inner}\n{TrackerBoard.END}"
    github_script.issues[6] = body

    # WHEN
    prepared = configured.open_worktree("task", None, None)
    handle = configured.env.require(BranchName("task"))
    with pytest.raises(HandoffError):
        track(configured.github, handle, configured.today, "new-change", None, None, None)

    # THEN
    assert handle.worktree.is_dir() and github_script.issues[6] == body
    status = prepared["tracker"]
    assert isinstance(status, dict) and status["kind"] == "failed"


def test_missing_row_requires_recipe_and_config_override_wins(
    configured: Handoff,
    github_script: GitHubScript,
) -> None:
    # GIVEN
    settings = configured.env.checkout / ".agents/skills/handoff/tracker.json"
    settings.parent.mkdir(parents=True)
    settings.write_text('{"issue":9}')
    github_script.issues.update({6: "issue without row", 9: "other issue"})
    commands = configured.github.commands
    without_override = commands.model_copy(update={"environment": configured.commands.environment})
    plain = replace(configured, github=replace(configured.github, commands=without_override))
    plain.open_worktree("task", None, None)
    handle = configured.env.require(BranchName("task"))

    # WHEN
    with pytest.raises(HandoffError):
        track(configured.github, handle, configured.today, None, None, None, "blocked")
    tracked = track(configured.github, handle, configured.today, "new-change", None, None, "blocked")

    # THEN
    assert tracked["tracker"] == {"kind": "synced", "issue": 6}
    override_entry = TrackerBoard.parse(github_script.issues[6]).entry_for("task")
    file_entry = TrackerBoard.parse(github_script.issues[9]).entry_for("task")
    assert override_entry and override_entry.stage == "blocked"
    assert file_entry and file_entry.stage == "design"


@pytest.fixture
def configured(context: Handoff) -> Handoff:
    commands = context.github.commands
    commands = commands.model_copy(update={"environment": {**commands.environment, "HANDOFF_TRACKER_ISSUE": "6"}})
    return replace(context, github=replace(context.github, commands=commands))
