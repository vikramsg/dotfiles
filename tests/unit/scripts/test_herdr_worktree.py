import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from .fakes import make_space

SCRIPT = Path(__file__).parents[3] / "skills" / "herdr" / "scripts" / "worktree"

# A stand-in for `hc`: the herdr-app document and the terminals live in a JSON file.
STUB_HC = r"""
import json, os, sys

STATE = os.environ["HC_STUB_STATE"]
state = json.load(open(STATE))
args = sys.argv[1:]
state["calls"].append({"argv": args, "session": os.environ.get("HC_SESSION")})


def save():
    json.dump(state, open(STATE, "w"))


def not_found(address):
    save()
    print(json.dumps({"error": {"kind": "not_found", "message": f"no terminal {address!r}"}}), file=sys.stderr)
    sys.exit(3)


if args[0] == "connect":
    for line in filter(str.strip, sys.stdin):
        call = json.loads(line)
        method, params = call["method"], call["params"]
        if method == "hello":
            reply = {"result": {}}
        elif method == "doc.get":
            reply = {"result": {"value": state["doc"], "version": state["version"]}}
        elif state["conflicts"] or params["version"] != state["version"]:
            if state["conflicts"]:
                state["conflicts"] -= 1
                state["doc"]["spaces"].append(state.pop("other_write"))
                state["version"] += 1
            reply = {"error": {"code": "version_conflict"}}
        else:
            state["doc"], state["version"] = params["value"], state["version"] + 1
            reply = {"result": {"version": state["version"]}}
        print(json.dumps({"jsonrpc": "2.0", "id": call["id"], **reply}))
elif args[0] == "run":
    address = f"t{len(state['terminals']) + 100}"
    state["terminals"][address] = "live"
    print(json.dumps({"address": address}))
elif args[0] == "kill":
    if args[1] not in state["terminals"]:
        not_found(args[1])
    state["terminals"][args[1]] = "finished"
elif args[0] == "rm":
    if args[1] not in state["terminals"]:
        not_found(args[1])
    del state["terminals"][args[1]]
save()
"""


def test_new_then_remove_round_trip(env: Env) -> None:
    # GIVEN
    sibling = make_space("sp-other", "/elsewhere", ["t1", "t2"])
    env.write_state({"spaces": [sibling]}, terminals={"t1": "live", "t2": "live"})

    # WHEN
    made = env.worktree("new", "feature/x", "--session", "friday")

    # THEN
    assert made.returncode == 0, made.stderr
    opened = json.loads(made.stdout)
    path = env.worktrees / "feature-x"
    assert opened["path"] == str(path)
    assert path.is_dir()
    assert opened["session"] == "friday"
    state = env.state()
    assert [s["folder"] for s in state["doc"]["spaces"]] == ["/elsewhere", str(path)]
    added = state["doc"]["spaces"][1]
    assert {c["session"] for c in state["calls"]} == {"friday"}

    # WHEN
    removed = env.worktree("remove", "feature/x", "--session", "friday")

    # THEN
    assert removed.returncode == 0, removed.stderr
    assert json.loads(removed.stdout) == {
        "path": str(path),
        "session": "friday",
        "git_worktree_removed": True,
        "spaces": [added["id"]],
        "terminals": [opened["opencode"], opened["shell"]],
        "errors": [],
    }
    assert not path.exists()
    assert env.git(env.repo, "branch", "--list", "feature/x").strip() == "feature/x"
    state = env.state()
    assert state["doc"] == {"spaces": [sibling]}
    assert state["terminals"] == {"t1": "live", "t2": "live"}


def test_dirty_worktree_is_refused_without_force(env: Env) -> None:
    # GIVEN
    path = env.add_worktree("dirty")
    (path / "scratch.txt").write_text("unsaved\n")
    doc = {"spaces": [make_space("sp-dirty", str(path), ["t1"])]}
    env.write_state(doc, terminals={"t1": "live"})

    # WHEN
    refused = env.worktree("remove", "dirty")

    # THEN
    assert refused.returncode == 1
    assert "git worktree remove" in refused.stderr
    assert path.is_dir()
    state = env.state()
    assert state["doc"] == doc
    assert state["version"] == env.initial_version
    assert env.mutating_calls() == []

    # WHEN
    forced = env.worktree("remove", "dirty", "--force")

    # THEN
    assert forced.returncode == 0, forced.stderr
    assert not path.exists()
    assert json.loads(forced.stdout)["terminals"] == ["t1"]
    assert env.state()["doc"] == {"spaces": []}


def test_deleted_registered_folder_is_unregistered_so_new_works_again(env: Env) -> None:
    # GIVEN
    path = env.add_worktree("vanished")
    shutil.rmtree(path)
    env.write_state({"spaces": [make_space("sp-vanished", str(path), ["t1"])]}, terminals={"t1": "live"})

    # WHEN
    r = env.worktree("remove", "vanished")

    # THEN
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout)["git_worktree_removed"] is True
    assert str(path) not in env.git(env.repo, "worktree", "list")
    assert env.state()["doc"] == {"spaces": []}

    # WHEN
    again = env.worktree("new", "vanished")

    # THEN
    assert again.returncode == 0, again.stderr
    assert path.is_dir()


def test_folder_holding_another_branch_is_refused(env: Env) -> None:
    # GIVEN
    path = env.add_worktree("feature/x", folder="feature-x")
    doc = {"spaces": [make_space("sp-x", str(path), ["t1"])]}
    env.write_state(doc, terminals={"t1": "live"})

    # WHEN
    r = env.worktree("remove", "feature-x", "--force")

    # THEN
    assert r.returncode == 1
    assert "feature/x checked out" in r.stderr
    assert path.is_dir()
    state = env.state()
    assert state["doc"] == doc
    assert state["version"] == env.initial_version
    assert env.mutating_calls() == []


def test_folder_that_is_not_a_worktree_is_refused(env: Env) -> None:
    # GIVEN
    path = env.worktrees / "stray"
    path.mkdir(parents=True)
    env.write_state({"spaces": []})

    # WHEN
    r = env.worktree("remove", "stray")

    # THEN
    assert r.returncode == 1
    assert "not a worktree" in r.stderr
    assert path.is_dir()


def test_deleted_folder_still_removes_space_and_terminals(env: Env) -> None:
    # GIVEN
    path = env.worktrees / "gone"
    doc = {"spaces": [make_space("sp-gone", str(path), ["t1"], ["t2", "t3"])]}
    env.write_state(doc, terminals={"t1": "live", "t2": "live"})  # t3 is already gone

    # WHEN
    r = env.worktree("remove", "gone")

    # THEN
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout)
    assert out["git_worktree_removed"] is False
    assert out["spaces"] == ["sp-gone"]
    assert out["terminals"] == ["t1", "t2", "t3"]
    assert out["errors"] == []
    state = env.state()
    assert state["doc"] == {"spaces": []}
    assert state["terminals"] == {}


def test_version_conflict_is_retried_and_keeps_the_other_write(env: Env) -> None:
    # GIVEN
    path = env.add_worktree("busy")
    other = make_space("sp-new", "/new", ["t9"])
    env.write_state(
        {"spaces": [make_space("sp-busy", str(path), ["t1"])]},
        terminals={"t1": "live", "t9": "live"},
        conflicts=1,
        other_write=other,
    )

    # WHEN
    r = env.worktree("remove", "busy")

    # THEN
    assert r.returncode == 0, r.stderr
    state = env.state()
    assert state["doc"] == {"spaces": [other]}
    assert state["terminals"] == {"t9": "live"}
    expected_connections = 5  # Initial read, read and failed set, then read and successful set.
    assert sum(c["argv"][0] == "connect" for c in state["calls"]) == expected_connections


@pytest.mark.parametrize(
    "doc",
    [
        ["not", "a", "dict"],
        {"spaces": {"sp": {}}},
        {
            "spaces": [
                {
                    "id": "sp-x",
                    "folder": "/x",
                    "tabs": [{"id": "tb", "root": {"id": "n", "type": "browser", "url": "x"}}],
                }
            ]
        },
        {
            "spaces": [
                {
                    "id": "sp-x",
                    "folder": "/x",
                    "tabs": [{"id": "tb", "root": {"id": "n", "type": "block", "content": {"web": "x"}}}],
                }
            ]
        },
    ],
)
def test_unknown_doc_shape_changes_nothing(env: Env, doc: object) -> None:
    # GIVEN
    path = env.add_worktree("shape")
    env.write_state(doc, terminals={"t1": "live"})

    # WHEN
    r = env.worktree("remove", "shape")

    # THEN
    assert r.returncode == 1
    assert "format may have changed" in r.stderr
    assert path.is_dir()
    state = env.state()
    assert state["doc"] == doc
    assert state["version"] == env.initial_version
    assert env.mutating_calls() == []


def test_siblings_extra_keys_and_shared_terminals_are_untouched(env: Env) -> None:
    # GIVEN
    path = env.add_worktree("mine")
    first = make_space("sp-a", "/a", ["t1", "shared"])
    last = make_space("sp-b", "/b", ["t4"])
    doc = {
        "activeSpaceId": "sp-a",
        "spaces": [
            first,
            make_space("sp-mine", str(path) + "/", ["t2", "shared"]),
            make_space("sp-mine-2", str(path), ["t3"]),
            last,
        ],
    }
    live = dict.fromkeys(("t1", "shared", "t2", "t3", "t4"), "live")
    env.write_state(doc, terminals=live)

    # WHEN
    r = env.worktree("remove", "mine")

    # THEN
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout)
    assert out["spaces"] == ["sp-mine", "sp-mine-2"]
    assert out["terminals"] == ["t2", "t3"]
    state = env.state()
    assert state["doc"] == {"activeSpaceId": "sp-a", "spaces": [first, last]}
    assert state["terminals"] == {"t1": "live", "shared": "live", "t4": "live"}


def test_refuses_from_a_terminal_in_the_space(env: Env) -> None:
    # GIVEN
    path = env.add_worktree("self")
    doc = {"spaces": [make_space("sp-self", str(path), ["t1", "t2"])]}
    env.write_state(doc, terminals={"t1": "live", "t2": "live"})

    # WHEN
    r = env.worktree("remove", "self", HC_TERMINAL_ID="t2")

    # THEN
    assert r.returncode == 1
    assert "t2" in r.stderr
    assert path.is_dir()
    assert env.state()["doc"] == doc
    assert env.mutating_calls() == []


def test_caller_added_to_the_space_during_a_retry_is_refused(env: Env) -> None:
    # GIVEN
    path = env.add_worktree("race")
    joined = make_space("sp-race-2", str(path), ["t5"])
    env.write_state(
        {"spaces": [make_space("sp-race", str(path), ["t1"])]},
        terminals={"t1": "live", "t5": "live"},
        conflicts=1,
        other_write=joined,
    )

    # WHEN
    r = env.worktree("remove", "race", HC_TERMINAL_ID="t5")

    # THEN
    assert r.returncode == 1
    assert "t5" in r.stderr
    state = env.state()
    assert [s["id"] for s in state["doc"]["spaces"]] == ["sp-race", "sp-race-2"]
    assert state["terminals"] == {"t1": "live", "t5": "live"}


def test_refuses_from_inside_the_worktree(env: Env) -> None:
    # GIVEN
    path = env.add_worktree("here")
    (path / "sub").mkdir()
    env.write_state({"spaces": [make_space("sp-here", str(path), ["t1"])]}, terminals={"t1": "live"})

    # WHEN
    r = env.worktree("remove", "here", "--repo", str(env.repo), cwd=path / "sub")

    # THEN
    assert r.returncode == 1
    assert "current directory" in r.stderr
    assert path.is_dir()
    assert env.mutating_calls() == []


def test_nothing_to_remove(env: Env) -> None:
    # GIVEN
    missing_branch = "never"

    # WHEN
    r = env.worktree("remove", missing_branch)

    # THEN
    assert r.returncode == 1
    assert "no worktree or space" in r.stderr


class Env:
    initial_version = 7

    def __init__(self, tmp_path: Path, git: str, uv: str) -> None:
        self.git_executable = git
        self.home = tmp_path / "home"
        self.home.mkdir()
        self.state_file = tmp_path / "hc-state.json"
        hc = tmp_path / "hc"
        hc.write_text(f"#!{sys.executable}\n{STUB_HC}")
        hc.chmod(0o755)
        self.env = {
            "PATH": os.pathsep.join((str(Path(git).parent), str(Path(uv).absolute().parent))),
            "HOME": str(self.home),
            "HC_BIN": str(hc),
            "HC_STUB_STATE": str(self.state_file),
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_AUTHOR_NAME": "t",
            "GIT_AUTHOR_EMAIL": "t@example.com",
            "GIT_COMMITTER_NAME": "t",
            "GIT_COMMITTER_EMAIL": "t@example.com",
        }

        origin = tmp_path / "origin.git"
        seed = tmp_path / "seed"
        self.git(tmp_path, "init", "--quiet", "--bare", "-b", "main", str(origin))
        self.git(tmp_path, "init", "--quiet", "-b", "main", str(seed))
        (seed / "README").write_text("hi\n")
        self.git(seed, "add", "README")
        self.git(seed, "commit", "--quiet", "-m", "seed")
        self.git(seed, "push", "--quiet", str(origin), "main")
        self.repo = tmp_path / "src" / "app"
        self.git(tmp_path, "clone", "--quiet", str(origin), str(self.repo))
        self.worktrees = self.home / ".herdr" / "worktrees" / "app"
        self.write_state({"spaces": []})

    def git(self, cwd: Path, *args: str) -> str:
        return subprocess.run(
            [self.git_executable, *args], cwd=cwd, env=self.env, check=True, capture_output=True, text=True
        ).stdout

    def write_state(
        self,
        doc: object,
        terminals: dict[str, str] | None = None,
        conflicts: int = 0,
        other_write: dict[str, object] | None = None,
    ) -> None:
        state = {
            "doc": doc,
            "version": self.initial_version,
            "conflicts": conflicts,
            "terminals": terminals or {},
            "calls": [],
        }
        if other_write is not None:
            state["other_write"] = other_write
        self.state_file.write_text(json.dumps(state))

    def state(self) -> dict[str, Any]:
        return json.loads(self.state_file.read_text())

    def mutating_calls(self) -> list[list[str]]:
        return [call["argv"] for call in self.state()["calls"] if call["argv"][0] in ("kill", "rm", "run")]

    def worktree(self, *args: str, cwd: Path | None = None, **env: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [str(SCRIPT), *args],
            cwd=cwd or self.repo,
            env={**self.env, **env},
            capture_output=True,
            text=True,
            check=False,
        )

    def add_worktree(self, branch: str, folder: str | None = None) -> Path:
        path = self.worktrees / (folder or branch)
        self.git(self.repo, "worktree", "add", "--quiet", "-b", branch, str(path))
        return path


@pytest.fixture
def env(tmp_path: Path, git: str) -> Env:
    uv = shutil.which("uv")
    if uv is None:
        pytest.fail("uv is required for worktree script tests")
    return Env(tmp_path, git, uv)
