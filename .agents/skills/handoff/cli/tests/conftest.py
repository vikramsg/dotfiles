"""Disposable Git repositories and service state shared by the tests."""

from shutil import which
from typing import TYPE_CHECKING

import pytest

from handoff.runtime import Env, output, run_process

if TYPE_CHECKING:
    from pathlib import Path


@pytest.fixture
def env(tmp_path: Path) -> dict[str, str]:
    git = which("git")
    assert git is not None
    (tmp_path / "git").symlink_to(git)
    (tmp_path / "opencode-native").touch(mode=0o700)
    return {
        "HOME": str(tmp_path),
        "PATH": str(tmp_path),
        "GIT_CONFIG_GLOBAL": "/dev/null",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_AUTHOR_NAME": "Test",
        "GIT_AUTHOR_EMAIL": "test@example.com",
        "GIT_COMMITTER_NAME": "Test",
        "GIT_COMMITTER_EMAIL": "test@example.com",
        "HC_TERMINAL_ID": "coordinator",
        "OPENCODE_SESSION_ID": "coordinator",
    }


@pytest.fixture
def checkout(tmp_path: Path, env: Env) -> Path:
    origin, tree = tmp_path / "origin.git", tmp_path / "checkout"
    output(run_process(["git", "init", "-q", "--bare", "-b", "main", str(origin)], env, None, None))
    output(run_process(["git", "clone", "-q", str(origin), str(tree)], env, None, None))
    (tree / ".gitignore").write_text(".agents/*\n")
    output(run_process(["git", "add", ".gitignore"], env, tree, None))
    output(run_process(["git", "commit", "-qm", "initial"], env, tree, None))
    output(run_process(["git", "push", "-q", "origin", "main"], env, tree, None))
    return tree
