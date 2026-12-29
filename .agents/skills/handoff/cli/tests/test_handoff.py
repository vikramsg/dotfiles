"""Exercise dispatch with fake services and the actual uv script entry point."""

import json
import subprocess
from functools import partial
from io import StringIO
from pathlib import Path
from shutil import which
from typing import Any

import pytest

from handoff.cli import Invocation, StandardStreams, run_cli
from handoff.config import HandoffConfig
from handoff.runtime import Env, output, run_process
from tests.fakes import run_peer, unexpected_pause


def test_uv_console_entrypoint(tmp_path: Path) -> None:
    # GIVEN
    project = Path(__file__).resolve().parents[1]
    uv = which("uv")
    assert uv is not None

    # WHEN
    result = subprocess.run(
        [uv, "run", "--project", str(project), "--frozen", "handoff", "--help"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )

    # THEN
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("native", [True, False])
def test_open_adopts_bare_worktree(checkout: Path, env: Env, *, native: bool) -> None:
    # GIVEN
    state: dict[str, Any] = {}
    run = partial(run_peer, state)
    repo = ["--repo", str(checkout)]
    out, err = StringIO(), StringIO()
    assert (
        run_cli(
            Invocation(argv=[*repo, "worktree", "task"], cwd=checkout.parent),
            run,
            {"HOME": env["HOME"], "PATH": env["PATH"]},
            StandardStreams(StringIO(), out, err),
            unexpected_pause,
        )
        == 0
    )
    tree = Path(json.loads(out.getvalue())["worktree"])
    (tree / "draft").write_text("keep")
    head = output(run_process(["git", "rev-parse", "HEAD"], env, tree, None))
    coordinator = {
        **env,
        "OPENCODE_SESSION_ID": "coordinator" if native else "",
        "ANTIGRAVITY_CONVERSATION_ID": "conversation",
    }

    # WHEN
    opened = StringIO()
    status = run_cli(
        Invocation(
            argv=[*repo, "open", "task", "--title", "Feature", "--model", "p/model/name#high"], cwd=checkout.parent
        ),
        run,
        coordinator,
        StandardStreams(StringIO(), opened, err),
        unexpected_pause,
    )

    # THEN
    assert status == 0, err.getvalue()
    result = json.loads(opened.getvalue())
    sid = result["worker_session_id"]
    session = state["sessions"][sid]
    assert result["start_sha"] == head
    assert Path(result["worktree"]) == tree
    assert (tree / "draft").read_text() == "keep"
    assert session["title"] == "Feature"
    assert (session["directory"] if native else session["location"]["directory"]) == str(tree)
    assert session.get("parentID") == ("coordinator" if native else None)
    assert session["model"] == {"providerID": "p", "id": "model/name", "variant": "high"}
    argv = state["terminals"][result["terminal"]]["argv"]
    expected = ["mini", "--session", sid, "--model", "p/model/name#high"] if native else ["--session", sid]
    assert argv[1:] == expected


def test_check_accepts_backend_override(checkout: Path, env: Env) -> None:
    # GIVEN
    run = partial(run_peer, {})
    out = StringIO()
    streams = StandardStreams(StringIO(), out, StringIO())
    both = {**env, "TERM_PROGRAM": "rex", "REX_BLOCK": "anchor"}

    # WHEN
    refused = run_cli(Invocation(argv=["check"], cwd=checkout), run, both, streams, unexpected_pause)
    accepted = run_cli(
        Invocation(argv=["check", "--backend", "rex"], cwd=checkout), run, both, streams, unexpected_pause
    )

    # THEN
    assert (refused, accepted) == (1, 0)
    assert json.loads(out.getvalue()) == {"backend": "rex", "checkout": str(checkout), "session_id": "coordinator"}


def test_review_json_includes_cold_review_reminder(checkout: Path, env: Env) -> None:
    # GIVEN
    branch = "task"
    run = partial(run_peer, {"auto_reply": "Findings"})
    out, err = StringIO(), StringIO()
    assert (
        run_cli(
            Invocation(argv=["open", branch], cwd=checkout),
            run,
            env,
            StandardStreams(StringIO(), out, err),
            unexpected_pause,
        )
        == 0
    )
    worker = json.loads(out.getvalue())
    tree = Path(worker["worktree"])
    guidance = tree / "REVIEW.md"
    guidance.touch()
    output(run_process(["git", "commit", "--allow-empty", "-qm", "Reviewed change"], env, tree, None))
    head = output(run_process(["git", "rev-parse", "HEAD"], env, tree, None))
    scope = f"{worker['start_sha']}..{head}"
    report = StringIO()

    # WHEN
    status = run_cli(
        Invocation(argv=["review", branch, "--range", scope], cwd=checkout),
        run,
        env,
        StandardStreams(StringIO(), report, err),
        unexpected_pause,
    )

    # THEN
    assert status == 0, err.getvalue()
    result = json.loads(report.getvalue())
    assert result.keys() == {"branch", "range", "report", "reminder"}
    assert result["branch"] == branch
    assert result["range"] == scope
    assert result["report"] == "Findings"
    assert scope in result["reminder"]
    assert str(tree) in result["reminder"]
    assert str(guidance) in result["reminder"]


def test_review_reattaches_and_stop_then_remove_cleans_up(checkout: Path, env: Env) -> None:
    # GIVEN
    branch = "group/task"
    state: dict[str, Any] = {"auto_reply": "Findings"}
    run = partial(run_peer, state)
    out, err = StringIO(), StringIO()
    assert (
        run_cli(
            Invocation(argv=["open", branch], cwd=checkout),
            run,
            env,
            StandardStreams(StringIO(), out, err),
            unexpected_pause,
        )
        == 0
    )
    worker = json.loads(out.getvalue())
    tree = Path(worker["worktree"])
    note_dirs = (".agents/custom", ".agents/other")
    for directory in note_dirs:
        (tree / directory).mkdir(parents=True)
        (tree / directory / "draft.md").write_text("keep")
    (tree / ".agents/plans").mkdir()
    (tree / ".agents/plans/draft.md").touch()
    output(run_process(["git", "commit", "--allow-empty", "-qm", "Reviewed change"], env, tree, None))
    head = output(run_process(["git", "rev-parse", "HEAD"], env, tree, None))
    scope = f"{worker['start_sha']}..{head}"
    review = ["review", branch, "--range", scope, "--verification", "just check", "passed"]
    streams = StandardStreams(StringIO(), StringIO(), err)
    assert run_cli(Invocation(argv=review, cwd=checkout), run, env, streams, unexpected_pause) == 0
    [dead] = set(state["terminals"]) - {worker["terminal"]}
    state["terminals"][dead]["state"] = "finished"

    # WHEN
    assert run_cli(Invocation(argv=[*review, "--continue"], cwd=checkout), run, env, streams, unexpected_pause) == 0
    [live] = set(state["terminals"]) - {worker["terminal"]}
    first, second = state["prompts"]
    assert run_cli(Invocation(argv=["stop", branch], cwd=checkout), run, env, streams, unexpected_pause) == 0
    after_stop = set(state["terminals"])
    output(run_process(["git", "push", "-q", "origin", branch], env, tree, None))
    sibling = checkout.parent / "sibling"
    output(run_process(["git", "worktree", "add", "-qb", "sibling", str(sibling)], env, checkout, None))
    assert run_cli(Invocation(argv=review, cwd=sibling), run, env, streams, unexpected_pause) == 0
    removed = StringIO()
    assert (
        run_cli(
            Invocation(argv=["remove", branch], cwd=sibling, config=HandoffConfig(note_dirs=note_dirs)),
            run,
            env,
            StandardStreams(StringIO(), removed, err),
            unexpected_pause,
        )
        == 0
    )

    # THEN
    assert first == second
    assert scope in first[1]
    assert "just check" in first[1]
    assert "passed" in first[1]
    assert dead != live
    assert after_stop == {worker["terminal"]}
    assert not state["terminals"]
    assert not tree.exists()
    assert not (checkout / ".git/handoff/.workers/group").exists()
    assert state["sessions"][worker["worker_session_id"]]["directory"] == str(checkout)
    assert json.loads(removed.getvalue())["session_kept"] == worker["worker_session_id"]
    assert [(checkout / directory / "draft.md").read_text() for directory in note_dirs] == ["keep", "keep"]
    assert not (checkout / ".agents/plans").exists()


@pytest.mark.parametrize("missing", ["pane", "executable"])
def test_review_preflight_leaves_saved_reviewer_untouched(checkout: Path, env: Env, missing: str) -> None:
    # GIVEN
    state: dict[str, Any] = {"auto_reply": "Findings"}
    run = partial(run_peer, state)
    out, err = StringIO(), StringIO()
    assert (
        run_cli(
            Invocation(argv=["open", "task"], cwd=checkout),
            run,
            env,
            StandardStreams(StringIO(), out, err),
            unexpected_pause,
        )
        == 0
    )
    worker = json.loads(out.getvalue())
    tree = Path(worker["worktree"])
    output(run_process(["git", "commit", "--allow-empty", "-qm", "Review me"], env, tree, None))
    head = output(run_process(["git", "rev-parse", "HEAD"], env, tree, None))
    review = ["review", "task", "--range", f"{worker['start_sha']}..{head}"]
    invocation = Invocation(argv=review, cwd=checkout)
    streams = StandardStreams(StringIO(), StringIO(), err)
    assert run_cli(invocation, run, env, streams, unexpected_pause) == 0
    [(reviewer, _)] = state["prompts"]
    state["active"] = [reviewer]
    sessions = set(state["sessions"])
    if missing == "pane":
        state["terminals"][worker["terminal"]]["state"] = "finished"
    else:
        (Path(env["PATH"]) / "opencode-native").unlink()

    # WHEN
    status = run_cli(invocation, run, env, streams, unexpected_pause)

    # THEN
    assert status == 1
    assert state["active"] == [reviewer]
    assert set(state["sessions"]) == sessions


def test_inside_target_refuses_review_and_remove(checkout: Path, env: Env) -> None:
    # GIVEN
    state: dict[str, Any] = {}
    run = partial(run_peer, state)
    out = StringIO()
    assert (
        run_cli(
            Invocation(argv=["open", "task"], cwd=checkout),
            run,
            env,
            StandardStreams(StringIO(), out, StringIO()),
            unexpected_pause,
        )
        == 0
    )
    tree = Path(json.loads(out.getvalue())["worktree"])
    prefix = ["--repo", str(checkout)]
    streams = StandardStreams(StringIO(), StringIO(), StringIO())

    # WHEN
    review = run_cli(
        Invocation(argv=[*prefix, "review", "task", "--range", "invalid"], cwd=tree),
        run,
        env,
        streams,
        unexpected_pause,
    )
    remove = run_cli(Invocation(argv=[*prefix, "remove", "task"], cwd=tree), run, env, streams, unexpected_pause)

    # THEN
    assert (review, remove) == (1, 1)
    assert tree.exists()
    assert state["terminals"]
    assert not state.get("interrupted")


def test_model_refusal_does_not_attach_and_can_retry(checkout: Path, env: Env) -> None:
    # GIVEN
    state: dict[str, Any] = {"deny_model": True}
    run = partial(run_peer, state)
    streams = StandardStreams(StringIO(), StringIO(), StringIO())

    # WHEN
    refused = run_cli(
        Invocation(argv=["open", "task", "--model", "provider/model"], cwd=checkout),
        run,
        env,
        streams,
        unexpected_pause,
    )
    pane_before_retry = state.get("terminals")
    opened = run_cli(Invocation(argv=["open", "task"], cwd=checkout), run, env, streams, unexpected_pause)

    # THEN
    assert (refused, opened) == (1, 0)
    assert pane_before_retry is None
    assert state["terminals"]


def test_external_wait_and_stop_use_the_last_send(checkout: Path, env: Env) -> None:
    # GIVEN
    state: dict[str, Any] = {"auto_reply": "Done"}
    run = partial(run_peer, state)
    agy = {**env, "OPENCODE_SESSION_ID": "", "ANTIGRAVITY_CONVERSATION_ID": "conversation"}
    streams = StandardStreams(StringIO(), StringIO(), StringIO())
    assert run_cli(Invocation(argv=["open", "task"], cwd=checkout), run, agy, streams, unexpected_pause) == 0
    sent = StringIO()
    assert (
        run_cli(
            Invocation(argv=["send", "task"], cwd=checkout),
            run,
            agy,
            StandardStreams(StringIO("brief"), sent, streams.stderr),
            unexpected_pause,
        )
        == 0
    )

    # WHEN
    out = StringIO()
    wait = Invocation(argv=["wait", "task"], cwd=checkout)
    waited = run_cli(wait, run, agy, StandardStreams(StringIO(), out, streams.stderr), unexpected_pause)
    stopped = run_cli(Invocation(argv=["stop", "task"], cwd=checkout), run, agy, streams, unexpected_pause)
    waited_after_stop = run_cli(wait, run, agy, streams, unexpected_pause)

    # THEN
    assert (waited, stopped, waited_after_stop) == (0, 0, 1)
    assert json.loads(out.getvalue()) == {
        "branch": "task",
        **json.loads(sent.getvalue()),
        "kind": "completed",
        "report": "Done",
    }
    assert state["terminals"]


@pytest.mark.parametrize(
    ("arguments", "stdin", "payload"),
    [
        (["approval", "once"], "", {"decision": "once"}),
        (["approval", "reject", "--message", "Not ready"], "", {"decision": "reject", "message": "Not ready"}),
        (["survey", "submit"], '{"choices":["A",null]}', {"answer": {"choices": ["A", None]}}),
        (["survey", "cancel", "--message", "Stale + outdated"], "", {"message": ["Stale + outdated"]}),
    ],
)
def test_answer_cli_delivers_action_to_pending_request(
    checkout: Path,
    env: Env,
    worker_state: dict[str, Any],
    arguments: list[str],
    stdin: str,
    payload: dict[str, object],
) -> None:
    # GIVEN
    worker = worker_state["sessions"]["session-1"]
    worker["permission"] = [{"id": "approval"}]
    worker["form"] = [{"id": "survey"}]
    run = partial(run_peer, worker_state)
    out, err = StringIO(), StringIO()
    streams = StandardStreams(StringIO(stdin), out, err)

    # WHEN
    result = run_cli(Invocation(argv=["answer", "task", *arguments], cwd=checkout), run, env, streams, unexpected_pause)

    # THEN
    assert result == 0, err.getvalue()
    reply = json.loads(out.getvalue())
    assert (reply["request_id"], reply["reply"]) == (arguments[0], arguments[1])
    assert worker_state["reply"] == (arguments[0], payload)


@pytest.mark.parametrize(
    ("arguments", "stdin", "error"),
    [
        (["once", "--message", "reason"], "", "--message goes with reject or cancel"),
        (["submit", "--message", "reason"], "", "--message goes with reject or cancel"),
        (["submit"], "{", "Invalid JSON"),
        (["submit"], "[]", "Input should be an object"),
    ],
)
def test_answer_cli_validates_before_request_lookup(
    checkout: Path, env: Env, worker_state: dict[str, Any], arguments: list[str], stdin: str, error: str
) -> None:
    # GIVEN
    run = partial(run_peer, worker_state)
    err = StringIO()
    streams = StandardStreams(StringIO(stdin), StringIO(), err)
    invocation = Invocation(argv=["answer", "task", "missing-request", *arguments], cwd=checkout)

    # WHEN
    result = run_cli(invocation, run, env, streams, unexpected_pause)

    # THEN
    assert result == 1
    assert error in json.loads(err.getvalue())["error"]
    assert "reply" not in worker_state


@pytest.fixture
def worker_state(checkout: Path, env: Env) -> dict[str, Any]:
    state: dict[str, Any] = {}
    err = StringIO()
    streams = StandardStreams(StringIO(), StringIO(), err)
    result = run_cli(
        Invocation(argv=["open", "task"], cwd=checkout), partial(run_peer, state), env, streams, unexpected_pause
    )
    assert result == 0, err.getvalue()
    return state
