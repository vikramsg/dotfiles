"""`handoff.py` as a process: its uv entrypoint, and one open, send and remove through fake `hc`, `opencode` and `gh`.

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
