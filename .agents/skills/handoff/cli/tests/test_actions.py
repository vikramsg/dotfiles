"""Boundary planning, worker attachment and teardown ordering."""

from dataclasses import replace
from pathlib import Path
from subprocess import CompletedProcess, run

import pytest
from fakes import GitHubScript, ScriptedCommands, SessionScript

from actions import Handoff
from models import BranchName, HandoffError


def test_check_prefers_opencode_and_allows_backend_override(
    context: Handoff,
    launch_commands: ScriptedCommands,
) -> None:
    # GIVEN
    commands = launch_commands.model_copy(
        update={
            "environment": {
                "HC_TERMINAL_ID": "current",
                "TERM_PROGRAM": "rex",
                "REX_BLOCK": "block",
                "OPENCODE_SESSION_ID": "coordinator",
                "ANTIGRAVITY_CONVERSATION_ID": "conversation",
            }
        }
    )
    handoff = replace(context, commands=commands)

    # WHEN
    with pytest.raises(HandoffError):
        handoff.check(None)
    result = handoff.check("rex")

    # THEN
    assert result.fields() == {"backend": "rex", "session_id": "coordinator"}


@pytest.mark.parametrize(
    "variables",
    [
        {},
        {"HC_TERMINAL_ID": "current"},
        {
            "HC_TERMINAL_ID": "current",
            "OPENCODE_SESSION_ID": "missing",
            "ANTIGRAVITY_CONVERSATION_ID": "conversation",
        },
    ],
)
def test_check_without_a_verified_coordinator_refuses(
    context: Handoff,
    launch_commands: ScriptedCommands,
    variables: dict[str, str],
) -> None:
    # GIVEN
    handoff = replace(context, commands=launch_commands.model_copy(update={"environment": variables}))

    # WHEN
    with pytest.raises(HandoffError):
        handoff.check(None)

    # THEN
    assert not handoff.env.handle_path(BranchName("task")).exists()


def test_open_rejects_incompatible_kind_or_unoffered_model_before_creating_resources(
    native: Handoff,
    launch_commands: ScriptedCommands,
    sessions: SessionScript,
) -> None:
    # GIVEN
    tree = native.env.worktree_for(BranchName("task"))

    # WHEN
    with pytest.raises(HandoffError) as incompatible:
        native.open_worker("task", None, None, recipe="new-change", kind="agy")
    with pytest.raises(HandoffError) as unavailable:
        native.open_worker("task", None, None, recipe="new-change", model="provider/nonexistent")
    with pytest.raises(HandoffError):
        native.open_worker("task", None, None, recipe="research-pr")

    # THEN
    assert not tree.exists() and len(sessions.sessions) == 2
    assert all(argv[:2] != ["hc", "run"] for argv, _, _ in launch_commands.calls)
    assert all("Already created" not in str(error.value) for error in (incompatible, unavailable))


def test_external_opencode_uses_top_level_full_tui_and_selects_model_before_attach(
    agy_coordinator: Handoff,
    sessions: SessionScript,
    launch_commands: ScriptedCommands,
) -> None:
    # GIVEN
    sessions.offered = [{"providerID": "provider", "id": "model/name", "variants": [{"id": "high"}]}]

    # WHEN
    result = agy_coordinator.open_worker(
        "task", None, None, recipe="new-change", title="A title", model="provider/model/name#high"
    )

    # THEN
    session = sessions.sessions[str(result["worker_session_id"])]
    assert "parentID" not in session and session["title"] == "A title"
    assert session["model"] == {"providerID": "provider", "id": "model/name", "variant": "high"}
    assert result["coordinator_conversation_id"] == "conversation"
    assert any(argv[-3:] == ["opencode-native", "--session", session["id"]] for argv, _, _ in launch_commands.calls)


def test_agy_launch_uses_a_statusline_overlay_and_keeps_delegate_failure_isolated(
    agy_coordinator: Handoff,
    tmp_path: Path,
) -> None:
    # GIVEN
    path = agy_coordinator.env.home / ".gemini/antigravity-cli/settings.json"
    path.parent.mkdir(parents=True)
    path.write_text('{"statusLine":{"command":"cat; exit 7"}}')

    # WHEN
    result = agy_coordinator.open_worker("task", None, None, recipe="new-change", kind="agy", model="agy-model")
    handle = agy_coordinator.env.require(BranchName("task"))
    assert result["worker"] == "agy"
    script = agy_coordinator.env.worker_dir(handle.branch) / "agy-statusline.sh"
    process = run([str(script)], input='{"agent_state":"idle"}', text=True, capture_output=True, cwd=tmp_path)

    # THEN
    assert script == Path(str(result["statusline_path"]))
    assert process.returncode == 0 and process.stdout == '{"agent_state":"idle"}'
    assert Path(str(result["state_path"])).read_text() == process.stdout
    assert path.read_text() == '{"statusLine":{"command":"cat; exit 7"}}'


def test_adoption_preserves_edits_and_updates_metadata(native: Handoff, github_script: GitHubScript) -> None:
    # GIVEN
    commands = native.github.commands
    configured = commands.model_copy(update={"environment": {**commands.environment, "HANDOFF_TRACKER_ISSUE": "6"}})
    native = replace(native, github=replace(native.github, commands=configured))
    github_script.issues[6] = "Keep this introduction."
    native.open_worktree("task", None, None)
    tree = native.env.worktree_for(BranchName("task"))
    native.commands.run(["git", "commit", "--allow-empty", "-m", "local"], cwd=tree)
    head = native.commands.run(["git", "rev-parse", "HEAD"], cwd=tree)
    (tree / "README.md").write_text("local edits")

    # WHEN
    opened = native.open_worker("task", None, None, recipe="new-change", issue=23)
    with pytest.raises(HandoffError):
        native.open_worker("task", None, None, recipe="new-change")

    # THEN
    assert opened["start_sha"] == head and opened["worktree"] == str(tree)
    assert (tree / "README.md").read_text() == "local edits"
    assert github_script.issues[6].startswith("Keep this introduction.") and "#23" in github_script.issues[6]


def test_bad_adoption_or_failed_launch_keeps_the_bare_handle(native: Handoff, sessions: SessionScript) -> None:
    # GIVEN
    native.open_worktree("task", "main", None)
    saved = native.env.require(BranchName("task"))
    (saved.worktree / "README.md").write_text("local edits")
    sessions.failures.add("/api/session/session-2/move")

    # WHEN
    with pytest.raises(HandoffError):
        native.open_worker("task", "different", None, recipe="new-change")
    with pytest.raises(HandoffError) as failed:
        native.open_worker("task", None, None, recipe="new-change")

    # THEN
    assert "session-2" in str(failed.value)
    assert native.env.require(saved.branch) == saved
    assert (saved.worktree / "README.md").read_text() == "local edits"


def test_remove_interrupts_before_git_refusal_and_keeps_worker_location(
    native: Handoff, sessions: SessionScript, api_commands: ScriptedCommands
) -> None:
    # GIVEN
    opened = native.open_worker("task", None, None, recipe="new-change")
    worker = str(opened["worker_session_id"])
    sessions.sessions["child"] = {"id": "child", "time": {}, "parentID": worker}
    sessions.sessions["grandchild"] = {"id": "grandchild", "time": {}, "parentID": "child"}
    sessions.active.update({worker, "child", "grandchild"})
    handle = native.env.require(BranchName("task"))
    native.commands.run(["git", "commit", "--allow-empty", "-m", "unique"], cwd=handle.worktree)

    # WHEN
    with pytest.raises(HandoffError):
        native.remove(native.bind(handle))

    # THEN
    assert not sessions.active and sessions.sessions[worker]["directory"] == str(handle.worktree)
    assert handle.worktree.is_dir() and native.env.require(handle.branch) == handle
    paths = [argv[3] for argv, _, _ in api_commands.calls if argv[3].endswith("/interrupt")]
    assert paths == [f"/api/session/{sid}/interrupt" for sid in ("grandchild", "child", worker)]


@pytest.fixture
def launch_commands(context: Handoff) -> ScriptedCommands:
    return ScriptedCommands(
        environment={**context.commands.environment, "HC_TERMINAL_ID": "current"}, reply=LaunchScript().reply
    )


@pytest.fixture
def native(context: Handoff, launch_commands: ScriptedCommands) -> Handoff:
    commands = launch_commands.model_copy(
        update={
            "environment": {
                **launch_commands.environment,
                "OPENCODE_SESSION_ID": "coordinator",
            }
        }
    )
    return replace(context, commands=commands)


@pytest.fixture
def agy_coordinator(context: Handoff, launch_commands: ScriptedCommands) -> Handoff:
    commands = launch_commands.model_copy(
        update={
            "environment": {
                **launch_commands.environment,
                "ANTIGRAVITY_CONVERSATION_ID": "conversation",
            }
        }
    )
    return replace(context, commands=commands)


class LaunchScript:
    def reply(self, argv: list[str], stdin: str | None) -> CompletedProcess[str]:
        if argv == ["agy", "models"]:
            return CompletedProcess(argv, 0, "agy-model Model\n", "")
        if argv[:2] == ["hc", "run"]:
            return CompletedProcess(argv, 0, '{"address":"worker"}', "")
        if argv == ["hc", "connect"]:
            reply = '{"id":1,"result":{"value":null,"version":1}}'
            return CompletedProcess(argv, 0, reply, "")
        raise AssertionError(argv)
