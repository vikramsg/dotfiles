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


@pytest.mark.parametrize("command", [["open", "--recipe", "new-change"], ["worktree"]])
def test_starts_from_an_unpushed_local_base_in_another_worktree(
    repo: Repo, cli_env: dict[str, str], git: Commands, local_base: str, command: list[str]
) -> None:
    # GIVEN
    cli = Commands(environment=cli_env)
    script = str(Path(__file__).parents[1] / "handoff.py")

    # WHEN
    output = cli.run([sys.executable, script, *command, "task", "--base", "base"], cwd=repo.checkout)

    # THEN
    result = json.loads(output)
    assert git.run(["git", "rev-parse", "HEAD"], cwd=Path(result["worktree"])) == local_base
    assert result["base"] == {"branch": "base", "sha": local_base}
    assert result["start_sha"] == result["review"]["merge_base"] == local_base
    assert git.run(["git", "symbolic-ref", "--short", "HEAD"], cwd=repo.checkout) == "main"


def test_explicit_local_base_wins_over_a_different_origin_tip(
    repo: Repo, cli_env: dict[str, str], git: Commands, local_base: str
) -> None:
    # GIVEN
    cli = Commands(environment=cli_env)
    script = str(Path(__file__).parents[1] / "handoff.py")
    git.run(["git", "push", "--quiet", "origin", "main:refs/heads/base"], cwd=repo.checkout)

    # WHEN
    output = cli.run([sys.executable, script, "worktree", "task", "--base", "base"], cwd=repo.checkout)

    # THEN
    result = json.loads(output)
    assert result["start_sha"] == local_base
    assert result["start_sha"] != git.run(["git", "rev-parse", "origin/base"], cwd=repo.checkout)


@pytest.mark.parametrize("command", [["open", "--recipe", "new-change"], ["worktree"]])
def test_starts_from_an_unfetched_origin_base(
    repo: Repo, cli_env: dict[str, str], git: Commands, command: list[str]
) -> None:
    # GIVEN
    cli = Commands(environment=cli_env)
    script = str(Path(__file__).parents[1] / "handoff.py")
    remote_base = git.run(["git", "commit-tree", "main^{tree}", "-p", "main", "-m", "base change"], cwd=repo.origin)
    git.run(["git", "update-ref", "refs/heads/base", remote_base], cwd=repo.origin)

    # WHEN
    output = cli.run([sys.executable, script, *command, "task", "--base", "base"], cwd=repo.checkout)

    # THEN
    result = json.loads(output)
    assert git.run(["git", "rev-parse", "HEAD"], cwd=Path(result["worktree"])) == remote_base
    assert result["base"] == {"branch": "base", "sha": remote_base}
    assert result["start_sha"] == result["review"]["merge_base"] == remote_base


@pytest.mark.parametrize("command", [["open", "--recipe", "continue-pr"], ["worktree"]])
def test_base_and_pr_are_mutually_exclusive(repo: Repo, cli_env: dict[str, str], command: list[str]) -> None:
    # GIVEN
    cli = Commands(environment=cli_env)
    script = str(Path(__file__).parents[1] / "handoff.py")

    # WHEN
    result = cli.capture([sys.executable, script, *command, "--pr", "7", "--base", "base"], cwd=repo.checkout)

    # THEN
    assert result.returncode == 1
    assert "--base cannot be used with --pr" in json.loads(result.stderr)["error"]
    assert not (repo.common_dir / "handoff").exists()
    assert not (Path(cli_env["FAKE_STATE"]) / "hc.json").exists()


@pytest.mark.parametrize("command", [["open", "--recipe", "new-change"], ["worktree"]])
@pytest.mark.parametrize("base", ["missing", "bad..base"])
def test_unusable_base_leaves_no_branch_or_worker(
    repo: Repo, cli_env: dict[str, str], git: Commands, command: list[str], base: str
) -> None:
    # GIVEN
    cli = Commands(environment=cli_env)
    script = str(Path(__file__).parents[1] / "handoff.py")

    # WHEN
    result = cli.capture([sys.executable, script, *command, "task", "--base", base], cwd=repo.checkout)

    # THEN
    assert result.returncode == 1
    assert base in json.loads(result.stderr)["error"]
    assert git.run(["git", "branch", "--list", "task"], cwd=repo.checkout) == ""
    assert not (repo.root / ".herdr" / "worktrees").exists()
    assert not (repo.common_dir / "handoff").exists()
    assert not (Path(cli_env["FAKE_STATE"]) / "hc.json").exists()


def test_repo_selects_the_target_checkout_from_outside_it(repo: Repo, cli_env: dict[str, str], git: Commands) -> None:
    cli = Commands(environment=cli_env)
    nested = repo.checkout / "subdir"
    nested.mkdir()
    argv = [sys.executable, str(Path(__file__).parents[1] / "handoff.py"), "--repo", str(nested.relative_to(repo.root))]

    checked = json.loads(cli.run([*argv, "check"], cwd=repo.root))
    prepared = json.loads(cli.run([*argv, "worktree", "task"], cwd=repo.root))

    assert checked["checkout"] == str(repo.checkout)
    assert prepared["start_sha"] == git.run(["git", "rev-parse", "main"], cwd=repo.checkout)
    assert git.run(["git", "symbolic-ref", "--short", "HEAD"], cwd=Path(prepared["worktree"])) == "task"
    assert (repo.common_dir / "handoff/task.json").is_file()


def test_repo_does_not_bypass_refusal_to_review_or_remove_from_inside_the_worktree(
    repo: Repo, cli_env: dict[str, str], git: Commands
) -> None:
    git.run(["git", "commit", "--quiet", "--allow-empty", "-m", "change"], cwd=repo.checkout)
    git.run(["git", "push", "--quiet", "origin", "main"], cwd=repo.checkout)
    cli = Commands(environment=cli_env)
    argv = [sys.executable, str(Path(__file__).parents[1] / "handoff.py"), "--repo", str(repo.checkout)]
    opened = json.loads(cli.run([*argv, "open", "task", "--recipe", "new-change"], cwd=repo.checkout))
    worktree = Path(opened["worktree"])
    caller = worktree / "subdir"
    caller.mkdir()
    base = git.run(["git", "rev-parse", "HEAD^"], cwd=worktree)
    scope = f"{base}..{opened['start_sha']}"
    state_file = Path(cli_env["FAKE_STATE"]) / "opencode.json"
    state_before = state_file.read_text()

    reviewed = cli.capture([*argv, "review", "task", "--range", scope], cwd=caller)
    removed = cli.capture([*argv, "remove", "task"], cwd=caller)

    assert (reviewed.returncode, removed.returncode) == (1, 1)
    assert f"outside {worktree}" in json.loads(reviewed.stderr)["error"]
    assert f"outside {worktree}" in json.loads(removed.stderr)["error"]
    assert caller.is_dir()
    assert (repo.common_dir / "handoff/task.json").is_file()
    assert state_file.read_text() == state_before


def test_review_cli_passes_exact_range_and_repeated_checks(repo: Repo, cli_env: dict[str, str], git: Commands) -> None:
    cli = Commands(environment=cli_env)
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
    state = Path(cli_env["FAKE_STATE"])
    opencode = json.loads((state / "opencode.json").read_text())
    [sent] = opencode["prompts"]
    reviewer = opencode["sessions"][sent["session"]]
    assert "agent" not in reviewer
    assert "permissions" not in reviewer
    assert reviewer["location"] == {"directory": str(worktree)}
    assert "parentID" not in reviewer
    hc = json.loads((state / "hc.json").read_text())
    assert hc["terminals"]["t101"]["argv"] == [cli.executable("opencode-native"), "--session", reviewer["id"]]
    assert hc["terminals"]["t101"]["cwd"] == str(worktree)
    prompt = sent["text"]
    assert scope in prompt and str(worktree) in prompt
    verification_values = ("just check", "passed", "git diff --check", "no errors")
    positions = [prompt.index(value) for value in verification_values]
    assert positions == sorted(positions)
    assert "worker narrative" not in prompt

    git.run(["git", "commit", "--quiet", "--allow-empty", "-m", "follow-up"], cwd=worktree)
    new_scope = f"{opened['review']['merge_base']}..{git.run(['git', 'rev-parse', 'HEAD'], cwd=worktree)}"
    continued = json.loads(
        cli.run(
            [*argv, "review", "task", "--continue", "--range", new_scope, "--verification", "just check", "reran"],
            cwd=repo.checkout,
        )
    )

    assert continued == {"branch": "task", "range": new_scope, "report": "Review complete"}
    opencode = json.loads((state / "opencode.json").read_text())
    _, follow_up = opencode["prompts"]
    assert follow_up["session"] == reviewer["id"]
    assert new_scope in follow_up["text"] and "`just check` → reran" in follow_up["text"]
    assert json.loads((state / "hc.json").read_text())["terminals"] == hc["terminals"]


def test_review_prefers_worktree_guidance_and_falls_back_to_the_script_repository(
    repo: Repo, cli_env: dict[str, str], git: Commands
) -> None:
    cli = Commands(environment=cli_env)
    argv = [sys.executable, str(Path(__file__).parents[1] / "handoff.py"), "--repo", "checkout"]
    checkout_review = repo.checkout / "REVIEW.md"
    checkout_review.write_text("# Coordinator checkout review guidance\n")
    opened = json.loads(cli.run([*argv, "open", "task", "--recipe", "new-change"], cwd=repo.root))
    worktree = Path(opened["worktree"])
    git.run(["git", "commit", "--quiet", "--allow-empty", "-m", "change"], cwd=worktree)
    head = git.run(["git", "rev-parse", "HEAD"], cwd=worktree)
    scope = f"{opened['review']['merge_base']}..{head}"
    fallback = Path(__file__).resolve().parents[5] / "REVIEW.md"

    cli.run([*argv, "review", "task", "--range", scope], cwd=repo.root)
    worktree_review = worktree / "REVIEW.md"
    worktree_review.write_text("# Worktree review guidance\n")
    cli.run([*argv, "review", "task", "--continue", "--range", scope], cwd=repo.root)

    state = json.loads((Path(cli_env["FAKE_STATE"]) / "opencode.json").read_text())
    first, follow_up = state["prompts"]
    assert str(fallback) in first["text"]
    assert str(checkout_review) not in first["text"]
    assert str(worktree_review) in follow_up["text"]
    assert str(fallback) not in follow_up["text"]
    assert str(checkout_review) not in follow_up["text"]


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


@pytest.fixture
def cli_env(repo: Repo, git: Commands) -> dict[str, str]:
    """An OpenCode coordinator in a Herdr terminal, with the fakes first on `PATH`."""
    state = repo.root / "state"
    state.mkdir()
    (state / "opencode.json").write_text(json.dumps({"sessions": {"ses_coordinator": {"id": "ses_coordinator"}}}))
    return {
        **git.environment,
        "PATH": f"{Path(__file__).parent / 'fakes'}:{git.environment['PATH']}",
        "HOME": str(repo.root),
        "FAKE_STATE": str(state),
        "HC_TERMINAL_ID": "t1",
        "OPENCODE_SESSION_ID": "ses_coordinator",
        # The fakes run through uv, which keeps its cache and Pythons under the real home, not the test's.
        "UV_CACHE_DIR": os.environ.get("UV_CACHE_DIR", str(Path.home() / ".cache/uv")),
        "UV_PYTHON_INSTALL_DIR": os.environ.get("UV_PYTHON_INSTALL_DIR", str(Path.home() / ".local/share/uv/python")),
    }


@pytest.fixture
def local_base(repo: Repo, git: Commands) -> str:
    """An unpublished base branch with a commit in its own worktree."""
    worktree = repo.root / "base-worktree"
    git.run(["git", "worktree", "add", "--quiet", "-b", "base", str(worktree)], cwd=repo.checkout)
    git.run(["git", "commit", "--quiet", "--allow-empty", "-m", "base change"], cwd=worktree)
    return git.run(["git", "rev-parse", "HEAD"], cwd=worktree)
