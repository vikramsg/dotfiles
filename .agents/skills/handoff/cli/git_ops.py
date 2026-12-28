"""Resolve Git inputs before applying worktree plans and destructive effects."""

import filecmp
import itertools
import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import override

from models import BranchName, BranchOrigin, Environment, HandoffError, PrOrigin, WorkerHandle, WorktreeHandle
from services import Commands, GitHub
from tracker import TrackerBoard, TrackerEntry


@dataclass(frozen=True)
class BranchStart:
    source: str
    head: str
    base: BranchName
    base_sha: str
    merge_base: str

    def fields(self) -> dict[str, object]:
        """Project the CLI's start and review metadata."""
        return {
            "from": f"{self.source} {self.head}",
            "start_sha": self.head,
            "base": {"branch": self.base, "sha": self.base_sha},
            "review": {"merge_base": self.merge_base},
        }


@dataclass(frozen=True)
class WorktreePlan:
    branch: BranchName
    worktree: Path
    start: BranchStart
    entry: TrackerEntry
    origin: BranchOrigin | PrOrigin

    def _add(self, commands: Commands, env: Environment, created: list[str]) -> None:
        self.worktree.parent.mkdir(parents=True, exist_ok=True)
        commands.run(["git", "worktree", "add", "--quiet", str(self.worktree), self.branch], cwd=env.checkout)
        created.append(f"worktree {self.worktree}")

    def track(self, board: TrackerBoard, _issue: int) -> None:
        """Write the planned row at its existing position, if any."""
        board.entries[self.branch] = self.entry


@dataclass(frozen=True)
class NewBranchPlan(WorktreePlan):
    def apply(self, commands: Commands, env: Environment, created: list[str]) -> None:
        """Create an untracked branch at the resolved base and check it out."""
        commands.run(["git", "branch", "--quiet", "--no-track", self.branch, self.start.head], cwd=env.checkout)
        created.append(f"branch {self.branch}")
        self._add(commands, env, created)


@dataclass(frozen=True)
class PrBranchPlan(WorktreePlan):
    upstream: str | None

    def apply(self, commands: Commands, env: Environment, created: list[str]) -> None:
        """Use the matching local branch or create a branch tracking the PR head."""
        if self.upstream is not None:
            commands.run(["git", "branch", "--quiet", "--no-track", self.branch, self.start.head], cwd=env.checkout)
            created.append(f"branch {self.branch}")
            commands.run(["git", "branch", "--set-upstream-to", self.upstream, self.branch], cwd=env.checkout)
        self._add(commands, env, created)


@dataclass(frozen=True)
class AdoptWorktreePlan(WorktreePlan):
    def apply(self, commands: Commands, env: Environment, created: list[str]) -> None:
        """The saved worktree is already checked out."""

    @override
    def track(self, board: TrackerBoard, _issue: int) -> None:
        """Keep issue metadata omitted from the adoption command."""
        if current := board.entries.get(self.branch):
            entry = self.entry
            board.entries[self.branch] = current.updated_with(
                entry.updated, recipe=entry.recipe, pr=entry.pr, issue=entry.issue, stage=entry.stage
            )
        else:
            super().track(board, _issue)


@dataclass(frozen=True)
class VerifiedRemoval:
    branch: BranchName
    worktree: Path
    stale_ref: str | None


def _has_ref(commands: Commands, checkout: Path, ref: str) -> bool:
    result = commands.capture(["git", "show-ref", "--verify", "--quiet", ref], cwd=checkout)
    if result.returncode not in (0, 1):
        raise HandoffError(f"git show-ref {ref}: {result.stderr.strip()}")
    return result.returncode == 0


def _default(commands: Commands, checkout: Path) -> BranchName:
    lines = commands.run(["git", "ls-remote", "--symref", "origin", "HEAD"], cwd=checkout).splitlines()
    match = re.fullmatch(r"ref: refs/heads/(\S+)\tHEAD", next(iter(lines), ""))
    if match is None:
        raise HandoffError("origin did not name its default branch")
    return branch_name(commands, match[1])


def _fetch(commands: Commands, checkout: Path, branch: BranchName) -> str:
    remote = f"refs/remotes/origin/{branch}"
    commands.run(["git", "fetch", "--quiet", "origin", f"+refs/heads/{branch}:{remote}"], cwd=checkout)
    return commands.run(["git", "rev-parse", remote], cwd=checkout)


def branch_name(commands: Commands, raw: str) -> BranchName:
    """Validate a literal local branch name for Git and state paths."""
    if raw.startswith("-") or commands.capture(["git", "check-ref-format", f"refs/heads/{raw}"]).returncode:
        raise HandoffError(f"invalid branch name {raw!r}")
    return BranchName(raw)


def branch_base(commands: Commands, checkout: Path, origin: BranchOrigin) -> BranchStart:
    """Prefer a named local base; the default base always comes from origin."""
    base = origin.base or _default(commands, checkout)
    if origin.base is not None and _has_ref(commands, checkout, ref := f"refs/heads/{base}"):
        sha = commands.run(["git", "rev-parse", ref], cwd=checkout)
        return BranchStart(base, sha, base, sha, sha)
    sha = _fetch(commands, checkout, base)
    return BranchStart(f"origin/{base}", sha, base, sha, sha)


def remote_base(commands: Commands, checkout: Path, base: BranchName) -> BranchStart:
    """Fetch a PR base from origin, regardless of the local branch."""
    sha = _fetch(commands, checkout, base)
    return BranchStart(f"origin/{base}", sha, base, sha, sha)


def plan_pr(
    commands: Commands,
    env: Environment,
    branch: BranchName,
    worktree: Path,
    entry: TrackerEntry,
    origin: PrOrigin,
    head: str,
    base: BranchName,
) -> PrBranchPlan:
    """Verify the origin and local PR head before planning a checkout."""
    remote = _fetch(commands, env.checkout, branch)
    if remote != head:
        raise HandoffError(f"origin/{branch} is {remote} but the PR's head is {head}")
    ref = f"refs/heads/{branch}"
    upstream = None
    if _has_ref(commands, env.checkout, ref):
        local = commands.run(["git", "rev-parse", ref], cwd=env.checkout)
        if local != remote:
            raise HandoffError(f"local {branch} is {local} but origin/{branch} is {remote}; ask which to use")
    else:
        upstream = f"origin/{branch}"
    base_sha = _fetch(commands, env.checkout, base)
    merge = commands.run(["git", "merge-base", base_sha, head], cwd=env.checkout)
    start = BranchStart(f"origin/{branch}", head, base, base_sha, merge)
    return PrBranchPlan(branch, worktree, start, entry, origin, upstream)


def adopt_start(commands: Commands, branch: BranchName, tree: Path, base: BranchStart) -> BranchStart:
    """Measure the current worktree HEAD against its freshly resolved base."""
    ref = commands.capture(["git", "symbolic-ref", "--quiet", "HEAD"], cwd=tree)
    if ref.returncode or ref.stdout.strip() != f"refs/heads/{branch}":
        raise HandoffError(f"{tree} is not on branch {branch}")
    head = commands.run(["git", "rev-parse", "HEAD"], cwd=tree)
    merge = commands.run(["git", "merge-base", base.base_sha, head], cwd=tree)
    return BranchStart(branch, head, base.base, base.base_sha, merge)


def verify_removal(
    commands: Commands, github: GitHub, env: Environment, handle: WorkerHandle | WorktreeHandle
) -> VerifiedRemoval:
    """Require the named branch and worktree HEAD to survive cleanup."""
    branch, tree = handle.branch, handle.worktree
    default = _default(commands, env.checkout)
    refs = [_fetch(commands, env.checkout, default)]
    remote = commands.capture(["git", "ls-remote", "--exit-code", "origin", f"refs/heads/{branch}"], cwd=env.checkout)
    if remote.returncode not in (0, 2):
        raise HandoffError(f"git ls-remote origin {branch}: {remote.stderr.strip()}")
    tracking = f"refs/remotes/origin/{branch}"
    stale = None
    if remote.returncode == 0:
        refs.append(_fetch(commands, env.checkout, branch))
    elif _has_ref(commands, env.checkout, tracking):
        stale = f"origin/{branch}"
    tip = commands.run(["git", "rev-parse", f"refs/heads/{branch}"], cwd=env.checkout)
    prs = github.pull_requests_for_head(branch)
    if not any(pr.state == "MERGED" and pr.oid == tip for pr in prs):
        unique = commands.run(
            ["git", "log", "--oneline", tip, "--not", *refs, f"--exclude={branch}", "--branches", "--"],
            cwd=env.checkout,
        )
        if unique:
            raise HandoffError(f"{branch} has commits not kept by origin or any surviving local branch:\n{unique}")
    detached = commands.run(["git", "log", "--oneline", "HEAD", "--not", *refs, "--branches", "--"], cwd=tree)
    if detached:
        raise HandoffError(f"{tree} has commits at HEAD not kept by origin or any local branch:\n{detached}")
    return VerifiedRemoval(branch, tree, stale)


def delete_worktree(commands: Commands, env: Environment, proof: VerifiedRemoval) -> None:
    """Discard the verified worktree, branch, and any stale tracking ref."""
    commands.run(["git", "worktree", "remove", "--force", str(proof.worktree)], cwd=env.checkout)
    commands.run(["git", "branch", "-D", proof.branch], cwd=env.checkout)
    if proof.stale_ref is not None:
        commands.run(["git", "branch", "-dr", proof.stale_ref], cwd=env.checkout)
    env.handle_path(proof.branch).unlink()


def copy_notes(commands: Commands, env: Environment, proof: VerifiedRemoval) -> dict[str, object]:
    """Keep ignored notes, choosing a different name for conflicting copies."""
    ignored = commands.run(
        ["git", "ls-files", "--others", "--ignored", "--exclude-standard", "-z", "--", ".agents"], cwd=proof.worktree
    )
    copied, identical, renamed = [], [], {}
    tag = proof.branch.replace("/", "-")
    for note in map(Path, filter(None, ignored.split("\0"))):
        if note.is_relative_to(".agents/skills"):
            continue
        source = proof.worktree / note
        names = itertools.chain(
            [note, note.with_name(f"{note.stem}.{tag}{note.suffix}")],
            (note.with_name(f"{note.stem}.{tag}-{n}{note.suffix}") for n in itertools.count(2)),
        )
        target = next(
            path
            for path in names
            if not (env.checkout / path).exists() or filecmp.cmp(source, env.checkout / path, shallow=False)
        )
        destination = env.checkout / target
        if destination.exists():
            identical.append(str(note))
        else:
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, destination)
            if target == note:
                copied.append(str(note))
            else:
                renamed[str(note)] = str(target)
    return {"copied_notes": copied, "identical_notes": identical, "renamed_notes": renamed}
