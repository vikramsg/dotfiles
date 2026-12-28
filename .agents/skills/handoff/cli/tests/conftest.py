"""Reusable disposable Git repositories and typed service boundaries."""

import os
import shutil
from datetime import date
from pathlib import Path

import pytest
from fakes import Clock, GitHubScript, Repo, ScriptedCommands, SessionScript

from actions import Handoff
from models import Environment
from services import Commands, GitHub, OpenCode
from workers import Timing


@pytest.fixture(scope="session")
def git(tmp_path_factory: pytest.TempPathFactory) -> Commands:
    home = tmp_path_factory.mktemp("git-home")
    (home / "opencode-native").touch(mode=0o700)
    return Commands(
        environment={
            "PATH": f"{home}:{os.environ['PATH']}",
            "HOME": str(home),
            "GIT_CONFIG_GLOBAL": "/dev/null",
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_AUTHOR_NAME": "Test",
            "GIT_AUTHOR_EMAIL": "test@example.com",
            "GIT_COMMITTER_NAME": "Test",
            "GIT_COMMITTER_EMAIL": "test@example.com",
        }
    )


@pytest.fixture(scope="session")
def repo_template(tmp_path_factory: pytest.TempPathFactory, git: Commands) -> Path:
    root = tmp_path_factory.mktemp("template")
    origin, checkout = root / "origin.git", root / "checkout"
    git.run(["git", "init", "--quiet", "--bare", "-b", "main", str(origin)])
    git.run(["git", "clone", "--quiet", str(origin), str(checkout)])
    (checkout / ".gitignore").write_text(".agents/*\n!.agents/skills/\n")
    (checkout / "README.md").write_text("repository")
    git.run(["git", "add", "."], cwd=checkout)
    git.run(["git", "commit", "--quiet", "-m", "initial"], cwd=checkout)
    git.run(["git", "push", "--quiet", "origin", "main"], cwd=checkout)
    git.run(["git", "remote", "set-url", "origin", "../origin.git"], cwd=checkout)
    return root


@pytest.fixture
def repo(tmp_path: Path, repo_template: Path) -> Repo:
    for name in ("origin.git", "checkout"):
        shutil.copytree(repo_template / name, tmp_path / name, symlinks=True)
    return Repo(tmp_path, tmp_path / "origin.git", tmp_path / "checkout")


@pytest.fixture
def github_script() -> GitHubScript:
    return GitHubScript()


@pytest.fixture
def sessions() -> SessionScript:
    return SessionScript()


@pytest.fixture
def api_commands(sessions: SessionScript) -> ScriptedCommands:
    return ScriptedCommands(environment={}, reply=sessions.reply)


@pytest.fixture
def api(api_commands: ScriptedCommands) -> OpenCode:
    return OpenCode(api_commands)


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def timing(clock: Clock) -> Timing:
    return Timing(clock.pause, clock.now)


@pytest.fixture
def context(repo: Repo, git: Commands, api: OpenCode, timing: Timing, github_script: GitHubScript) -> Handoff:
    env = Environment(
        repo.checkout,
        repo.checkout,
        repo.checkout / ".git",
        repo.root,
        Path(__file__).resolve().parents[1] / "handoff.py",
    )
    github = GitHub(ScriptedCommands(environment=git.environment, reply=github_script.reply), repo.checkout)
    return Handoff(env, git, github, api, timing, date(2026, 12, 28))
