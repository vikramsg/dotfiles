"""`handoff.py` as a process: its uv entrypoint, open, send, answer and remove through fake `hc`, `opencode` and `gh`.

The fakes in `fakes/` come first on `PATH` and keep their state as JSON in `$FAKE_STATE`; git is real.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import Repo

from processes import Commands


@pytest.fixture
def cli_env(repo: Repo, git: Commands) -> dict[str, str]:
    """An OpenCode coordinator in a Herdr terminal, with the fakes first on `PATH`."""
    state = repo.root / "state"
    state.mkdir()
    (state / "opencode.json").write_text(json.dumps({"sessions": {"ses_coordinator": {"id": "ses_coordinator"}}}))
    return {
        **git.environment,
        "PATH": f"{Path(__file__).parent / 'fakes'}:{os.environ['PATH']}",
        "HOME": str(repo.root),
        "FAKE_STATE": str(state),
        "HC_TERMINAL_ID": "t1",
        "OPENCODE_SESSION_ID": "ses_coordinator",
        # The fakes run through uv, which keeps its cache and Pythons under the real home, not the test's.
        "UV_CACHE_DIR": os.environ.get("UV_CACHE_DIR", str(Path.home() / ".cache/uv")),
        "UV_PYTHON_INSTALL_DIR": os.environ.get("UV_PYTHON_INSTALL_DIR", str(Path.home() / ".local/share/uv/python")),
    }


def test_uv_script_entrypoint_reports_the_coordinator(repo: Repo, cli_env: dict[str, str]) -> None:
    script = Path(__file__).parents[1] / "handoff.py"

    result = subprocess.run(
        ["uv", "run", "--no-project", "--script", str(script), "check"],
        cwd=repo.checkout,
        env={**cli_env, "OPENCODE_SESSION_ID": "", "ANTIGRAVITY_CONVERSATION_ID": "conv-coordinator"},
        capture_output=True,
        text=True,
        check=True,
    )

    assert json.loads(result.stdout)["coordinator"] == "agy"


def test_open_send_and_remove_a_worker(repo: Repo, cli_env: dict[str, str]) -> None:
    script = str(Path(__file__).parents[1] / "handoff.py")
    state = Path(cli_env["FAKE_STATE"])

    opened = subprocess.run(
        [sys.executable, script, "open", "--recipe", "new-change", "task"],
        cwd=repo.checkout,
        env=cli_env,
        capture_output=True,
        text=True,
        check=True,
    )
    worker = json.loads(opened.stdout)
    subprocess.run(
        [sys.executable, script, "send", "task"],
        cwd=repo.checkout,
        env=cli_env,
        input="brief",
        capture_output=True,
        text=True,
        check=True,
    )
    hc = json.loads((state / "hc.json").read_text())
    subprocess.run(
        [sys.executable, script, "remove", "task"], cwd=repo.checkout, env=cli_env, capture_output=True, check=True
    )

    assert hc["terminals"][worker["terminal"]]["argv"] == [
        "opencode-native",
        "mini",
        "--session",
        worker["worker_session_id"],
    ]
    assert [space["id"] for space in hc["document"]["value"]["spaces"]] == [worker["space_id"]]
    opencode = json.loads((state / "opencode.json").read_text())
    assert opencode["prompts"] == [{"session": worker["worker_session_id"], "text": "brief"}]
    assert opencode["sessions"][worker["worker_session_id"]]["directory"] == str(repo.checkout)
    hc = json.loads((state / "hc.json").read_text())
    assert hc["terminals"] == {}
    assert hc["document"]["value"]["spaces"] == []
    assert not Path(worker["worktree"]).exists()


def test_worktree_track_and_remove_without_a_coordinator(repo: Repo, cli_env: dict[str, str], git: Commands) -> None:
    cli = Commands(
        environment={**cli_env, "HC_TERMINAL_ID": "", "OPENCODE_SESSION_ID": "", "HANDOFF_TRACKER_ISSUE": ""}
    )
    argv = [sys.executable, str(Path(__file__).parents[1] / "handoff.py")]
    state = Path(cli_env["FAKE_STATE"])
    opencode_before = (state / "opencode.json").read_text()
    head = git.run(["git", "rev-parse", "HEAD"], cwd=repo.checkout)

    prepared = json.loads(cli.run([*argv, "worktree", "task"], cwd=repo.checkout))
    worktree = Path(prepared["worktree"])
    assert worktree != repo.checkout
    assert prepared["start_sha"] == prepared["review"]["merge_base"] == head
    assert git.run(["git", "symbolic-ref", "--short", "HEAD"], cwd=worktree) == "task"
    tracked = json.loads(cli.run([*argv, "track", "task", "--stage", "implementing"], cwd=repo.checkout))
    removed = json.loads(cli.run([*argv, "remove", "task"], cwd=repo.checkout))

    assert prepared["tracker"] == tracked["tracker"] == removed["tracker"] == {"kind": "disabled"}
    assert not worktree.exists()
    assert not (repo.common_dir / "handoff/task.json").exists()
    assert git.capture(["git", "show-ref", "--verify", "refs/heads/task"], cwd=repo.checkout).returncode != 0
    assert "session_kept" not in removed
    assert (state / "opencode.json").read_text() == opencode_before
    assert not (state / "hc.json").exists()


def test_review_cli_passes_exact_range_and_repeated_checks(
    repo: Repo, cli_env: dict[str, str], git: Commands, leaf: Path
) -> None:
    cli = Commands(environment={**cli_env, "PATH": f"{leaf.parent}:{cli_env['PATH']}"})
    argv = [sys.executable, str(Path(__file__).parents[1] / "handoff.py")]
    opened = json.loads(cli.run([*argv, "open", "task", "--recipe", "new-change"], cwd=repo.checkout))
    worktree = Path(opened["worktree"])
    git.run(["git", "commit", "--quiet", "--allow-empty", "-m", "change"], cwd=worktree)
    head = git.run(["git", "rev-parse", "HEAD"], cwd=worktree)
    scope = f"{opened['review']['merge_base']}..{head}"

    result = json.loads(
        cli.run(
            [
                *argv,
                "review",
                "task",
                "--range",
                scope,
                "--verification",
                "just check",
                "passed",
                "--verification",
                "git diff --check",
                "no errors",
            ],
            cwd=repo.checkout,
            stdin="worker narrative must not reach the reviewer",
        )
    )

    assert result == {"branch": "task", "range": scope, "report": "Review complete"}
    state = json.loads((Path(cli_env["FAKE_STATE"]) / "opencode.json").read_text())
    [run] = state["reviews"]
    assert Path(run["cwd"]).resolve() == repo.checkout.resolve()
    assert run["stdin"] == ""
    *flags, prompt = run["argv"]
    assert flags == ["run", "--agent", "reviewer", "--format", "json"]
    assert scope in prompt and str(worktree) in prompt
    verification_values = ("just check", "passed", "git diff --check", "no errors")
    positions = [prompt.index(value) for value in verification_values]
    assert positions == sorted(positions)
    assert "worker narrative" not in prompt

    hc_path = Path(cli_env["FAKE_STATE"]) / "hc.json"
    first = json.loads(hc_path.read_text())
    worker = opened["terminal"]
    [first_split] = first["terminals"].keys() - {worker}
    assert first["terminals"][first_split]["argv"] == [str(leaf), "diff", "--range", scope]
    assert first["terminals"][first_split]["cwd"] == str(worktree)

    cli.run([*argv, "review", "task", "--range", scope], cwd=repo.checkout)

    second = json.loads(hc_path.read_text())
    [second_split] = second["terminals"].keys() - {worker}
    assert second_split != first_split
    assert second["terminals"][second_split] == first["terminals"][first_split]
    [space] = second["document"]["value"]["spaces"]
    [tab] = space["tabs"]
    worker_column, diff_column = tab["root"]["children"]
    assert worker_column["children"][0]["content"]["terminal"] == worker
    assert diff_column["children"][0]["content"]["terminal"] == second_split

    git.run(["git", "push", "origin", "task"], cwd=repo.checkout)
    cli.run([*argv, "remove", "task"], cwd=repo.checkout)

    assert json.loads(hc_path.read_text())["terminals"] == {}
    assert not (repo.common_dir / "handoff/.workers/task").exists()


def test_split_cli_passes_command_suffix_verbatim_and_inserts_below_worker(repo: Repo, cli_env: dict[str, str]) -> None:
    cli = Commands(environment=cli_env)
    argv = [sys.executable, str(Path(__file__).parents[1] / "handoff.py")]
    opened = json.loads(cli.run([*argv, "open", "task", "--recipe", "new-change"], cwd=repo.checkout))
    command = ["tool", "--direction", "right", "--", "an argument"]

    result = json.loads(cli.run([*argv, "split", "task", "--direction", "down", "--", *command], cwd=repo.checkout))

    hc = json.loads((Path(cli_env["FAKE_STATE"]) / "hc.json").read_text())
    [space] = hc["document"]["value"]["spaces"]
    [tab] = space["tabs"]
    [column] = tab["root"]["children"]
    worker, split = column["children"]
    split_id = split["content"]["terminal"]
    assert result == {"branch": "task", "split_id": split_id}
    assert worker["content"]["terminal"] == opened["terminal"]
    assert hc["terminals"][split_id]["argv"] == command
    assert hc["terminals"][split_id]["cwd"] == opened["worktree"]


@pytest.mark.parametrize(
    ("scope", "checks", "error"),
    [
        ("origin/main..HEAD", [], "two full 40-character commit SHAs"),
        (f"{'a' * 40}..{'b' * 40}", ["--verification", "just check", " "], "non-blank command and result"),
    ],
)
def test_review_cli_refuses_invalid_input_before_review(
    repo: Repo, cli_env: dict[str, str], scope: str, checks: list[str], error: str
) -> None:
    cli = Commands(environment=cli_env)
    argv = [sys.executable, str(Path(__file__).parents[1] / "handoff.py")]

    result = cli.capture([*argv, "review", "task", "--range", scope, *checks], cwd=repo.checkout)

    assert result.returncode == 1
    assert error in json.loads(result.stderr)["error"]
    state = json.loads((Path(cli_env["FAKE_STATE"]) / "opencode.json").read_text())
    assert state == {"sessions": {"ses_coordinator": {"id": "ses_coordinator"}}}


def test_answer_submits_a_form_answer_from_stdin(repo: Repo, cli_env: dict[str, str]) -> None:
    script = str(Path(__file__).parents[1] / "handoff.py")
    state = Path(cli_env["FAKE_STATE"])
    opened = subprocess.run(
        [sys.executable, script, "open", "--recipe", "new-change", "task"],
        cwd=repo.checkout,
        env=cli_env,
        capture_output=True,
        text=True,
        check=True,
    )
    worker = json.loads(opened.stdout)["worker_session_id"]
    opencode = json.loads((state / "opencode.json").read_text())
    opencode["sessions"][worker]["form"] = [{"id": "frm_1", "title": "Which?"}]
    (state / "opencode.json").write_text(json.dumps(opencode))

    answered = subprocess.run(
        [sys.executable, script, "answer", "task", "frm_1", "submit"],
        cwd=repo.checkout,
        env=cli_env,
        input='{"choice": "a"}',
        capture_output=True,
        text=True,
        check=True,
    )

    assert json.loads(answered.stdout)["session_id"] == worker
    opencode = json.loads((state / "opencode.json").read_text())
    assert opencode["form_replies"] == [{"form": "frm_1", "answer": {"choice": "a"}}]
    assert opencode["sessions"][worker]["form"] == []


@pytest.mark.parametrize("reply", ["once", "submit"])
def test_answer_refuses_a_message_that_opencode_would_drop(repo: Repo, cli_env: dict[str, str], reply: str) -> None:
    script = str(Path(__file__).parents[1] / "handoff.py")

    refused = subprocess.run(
        [sys.executable, script, "answer", "task", "frm_1", reply, "--message", "why"],
        cwd=repo.checkout,
        env=cli_env,
        input="{}",
        capture_output=True,
        text=True,
    )

    assert refused.returncode == 1
    assert "--message" in json.loads(refused.stderr)["error"]
