"""Fakes for every service, and a real git repository with a bare `origin`, for in-process action tests."""

import os
import shutil
from pathlib import Path

import pytest
from fake_services import Calls, Clock, FakeAgy, FakeApp, FakeGitHub, FakeOpenCode

from models import Environment, FrozenModel
from processes import Commands
from services import Services
from workers import WaitTiming


class Repo(FrozenModel):
    """A checkout of a bare `origin` with one commit on `main`; worktrees go under `root`, the test's home."""

    root: Path
    origin: Path
    checkout: Path

    @property
    def common_dir(self) -> Path:
        return self.checkout / ".git"

    @property
    def tracker_file(self) -> Path:
        return self.checkout / ".agents/skills/handoff/tracker.json"


@pytest.fixture(scope="session")
def git(tmp_path_factory: pytest.TempPathFactory) -> Commands:
    """Commands for real git, with an empty configuration and a fixed author."""
    home = tmp_path_factory.mktemp("git-home")
    (home / "gitconfig").write_text("")
    return Commands(
        environment={
            "PATH": os.environ["PATH"],
            "HOME": str(home),
            "GIT_CONFIG_GLOBAL": str(home / "gitconfig"),
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_AUTHOR_NAME": "Test",
            "GIT_AUTHOR_EMAIL": "test@example.com",
            "GIT_COMMITTER_NAME": "Test",
            "GIT_COMMITTER_EMAIL": "test@example.com",
        }
    )


@pytest.fixture
def leaf(tmp_path: Path) -> Path:
    bin_dir = tmp_path / "leaf-bin"
    bin_dir.mkdir()
    executable = bin_dir / "leaf"
    executable.symlink_to("/usr/bin/true")
    return executable


@pytest.fixture(scope="session")
def repo_template(tmp_path_factory: pytest.TempPathFactory, git: Commands) -> Path:
    """`origin.git` and `checkout`, built once; the checkout names origin by a relative path so copies stay apart."""
    root = tmp_path_factory.mktemp("template")
    origin, checkout = str(root / "origin.git"), str(root / "checkout")
    git.run(["git", "init", "--quiet", "--bare", "-b", "main", origin])
    git.run(["git", "clone", "--quiet", origin, checkout])
    (root / "checkout/.gitignore").write_text(".agents/*\n!.agents/skills/\n__pycache__\n")
    (root / "checkout/README.md").write_text("repository")
    git.run(["git", "-C", checkout, "add", "."])
    git.run(["git", "-C", checkout, "commit", "--quiet", "-m", "initial"])
    git.run(["git", "-C", checkout, "push", "--quiet", "origin", "main"])
    git.run(["git", "-C", checkout, "remote", "set-url", "origin", "../origin.git"])
    return root


@pytest.fixture
def repo(tmp_path: Path, repo_template: Path) -> Repo:
    """A copy of the template; git commands that reach origin must run in the checkout, where its path resolves."""
    for name in ("origin.git", "checkout"):
        shutil.copytree(repo_template / name, tmp_path / name, symlinks=True)
    return Repo(root=tmp_path, origin=tmp_path / "origin.git", checkout=tmp_path / "checkout")


@pytest.fixture
def calls() -> Calls:
    return []


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def timing(clock: Clock) -> WaitTiming:
    return WaitTiming(pause=clock.pause, now=clock.now)


@pytest.fixture
def opencode(calls: Calls) -> FakeOpenCode:
    return FakeOpenCode(
        calls=calls,
        sessions={"ses_coordinator": {"id": "ses_coordinator", "title": "coordinator", "time": {}}},
        offered=[{"providerID": "claude-agent", "id": "sonnet", "variants": [{"id": "low"}, {"id": "high"}]}],
    )


@pytest.fixture
def github(calls: Calls) -> FakeGitHub:
    return FakeGitHub(calls=calls)


@pytest.fixture
def herdr(calls: Calls) -> FakeApp:
    return FakeApp(backend="herdr", calls=calls)


@pytest.fixture
def rex(calls: Calls) -> FakeApp:
    return FakeApp(backend="rex", calls=calls)


@pytest.fixture
def services(
    git: Commands, opencode: FakeOpenCode, github: FakeGitHub, calls: Calls, herdr: FakeApp, rex: FakeApp
) -> Services:
    return Services(commands=git, opencode=opencode, github=github, agy=FakeAgy(calls=calls), herdr=herdr, rex=rex)


@pytest.fixture
def env(repo: Repo) -> Environment:
    """An OpenCode coordinator in a Herdr terminal."""
    return Environment.from_values(
        repo.checkout,
        repo.common_dir,
        repo.root,
        Path("/cli/handoff.py"),
        {"HC_TERMINAL_ID": "t0", "OPENCODE_SESSION_ID": "ses_coordinator"},
        repo.tracker_file,
    )


@pytest.fixture
def agy_env(repo: Repo) -> Environment:
    """An agy coordinator in a Herdr terminal."""
    return Environment.from_values(
        repo.checkout,
        repo.common_dir,
        repo.root,
        Path("/cli/handoff.py"),
        {"HC_TERMINAL_ID": "t0", "ANTIGRAVITY_CONVERSATION_ID": "conv-coordinator"},
        repo.tracker_file,
    )
