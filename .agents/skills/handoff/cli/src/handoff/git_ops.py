"""Worktree creation, review ranges, and safe removal."""

import filecmp
import itertools
import re
import shutil
from pathlib import Path
from typing import TYPE_CHECKING, Literal

from pydantic import BaseModel, Field, TypeAdapter

from handoff.models import BareHandle, BranchOrigin, Handle, HandoffError
from handoff.runtime import Env, Runner, output

if TYPE_CHECKING:
    from collections.abc import Sequence
    from subprocess import CompletedProcess


class PullRequestHead(BaseModel, frozen=True):
    """The advertised head and base used to prepare a PR worktree."""

    branch: str = Field(alias="headRefName")
    oid: str = Field(alias="headRefOid")
    base: str = Field(alias="baseRefName")
    fork: bool = Field(alias="isCrossRepository")


class PullRequestTip(BaseModel, frozen=True):
    """The PR tip and state checked before deleting a branch."""

    oid: str = Field(alias="headRefOid")
    state: Literal["OPEN", "CLOSED", "MERGED"]


class BranchStart(BaseModel, frozen=True):
    """The resolved commits and refs reported when preparing a worktree."""

    source: str
    head: str
    base: str
    base_sha: str
    merge_base: str


def _git(run: Runner, env: Env, cwd: Path, *args: str) -> str:
    return output(run(["git", *args], env, cwd, None))


def _found(result: CompletedProcess[str], missing: int) -> bool:
    if result.returncode != missing:
        output(result)
    return result.returncode == 0


def _has_ref(run: Runner, env: Env, checkout: Path, ref: str) -> bool:
    return _found(run(["git", "show-ref", "--verify", "--quiet", ref], env, checkout, None), 1)


def _default(run: Runner, env: Env, checkout: Path) -> str:
    first = _git(run, env, checkout, "ls-remote", "--symref", "origin", "HEAD").splitlines()
    if first and first[0].startswith("ref: refs/heads/") and first[0].endswith("\tHEAD"):
        return first[0].removeprefix("ref: refs/heads/").removesuffix("\tHEAD")
    raise HandoffError("origin did not name its default branch")


def _fetch(run: Runner, env: Env, checkout: Path, branch: str) -> str:
    ref = f"refs/remotes/origin/{branch}"
    _git(run, env, checkout, "fetch", "--quiet", "origin", f"+refs/heads/{branch}:{ref}")
    return _git(run, env, checkout, "rev-parse", ref)


def resolve_checkout(run: Runner, env: Env, repo: Path) -> tuple[Path, Path, Path]:
    """Return the selected checkout, shared Git directory and primary checkout."""
    checkout = Path(_git(run, env, repo, "rev-parse", "--show-toplevel"))
    common = Path(_git(run, env, checkout, "rev-parse", "--path-format=absolute", "--git-common-dir"))
    primary = _git(run, env, checkout, "worktree", "list", "--porcelain", "-z").partition("\0")[0]
    return checkout, common, Path(primary.removeprefix("worktree "))


def branch_name(run: Runner, env: Env, checkout: Path, raw: str) -> str:
    """Refuse names that are not literal Git branches."""
    if raw.startswith("-") or run(["git", "check-ref-format", f"refs/heads/{raw}"], env, checkout, None).returncode:
        raise HandoffError(f"invalid branch name {raw!r}")
    return raw


def read_pr(run: Runner, env: Env, checkout: Path, number: int) -> PullRequestHead:
    """Read a same-repository PR; reject fork heads before fetching."""
    if number <= 0:
        raise HandoffError("--pr requires a positive PR number")
    fields = "headRefName,headRefOid,baseRefName,isCrossRepository"
    pr = PullRequestHead.model_validate_json(
        output(run(["gh", "pr", "view", str(number), "--json", fields], env, checkout, None))
    )
    if pr.fork:
        raise HandoffError(f"PR {number}'s head is in a fork")
    return pr


def _add_worktree(run: Runner, env: Env, checkout: Path, handle: BareHandle, head: str, upstream: str | None) -> None:
    branch, tree = handle.branch, handle.worktree
    tree.parent.mkdir(parents=True, exist_ok=True)
    if upstream is not None and _has_ref(run, env, checkout, f"refs/heads/{branch}"):
        if _git(run, env, checkout, "rev-parse", f"refs/heads/{branch}") != head:
            raise HandoffError(f"local {branch} differs from {upstream}")
        _git(run, env, checkout, "worktree", "add", "--quiet", str(tree), branch)
        return
    _git(run, env, checkout, "worktree", "add", "--quiet", "--no-track", "-b", branch, str(tree), head)
    if upstream is not None:
        _git(run, env, checkout, "branch", "--set-upstream-to", upstream, branch)


def prepare_worktree(
    run: Runner,
    env: Env,
    checkout: Path,
    handle: BareHandle,
    saved: BareHandle | None,
    pr: PullRequestHead | None,
) -> BranchStart:
    """Create a checkout or adopt a matching bare handle without resetting it."""
    branch, tree = handle.branch, handle.worktree
    if saved is not None:
        same_origin = handle.origin == saved.origin or (
            handle.origin == BranchOrigin() and isinstance(saved.origin, BranchOrigin)
        )
        if not same_origin or _git(run, env, tree, "symbolic-ref", "HEAD") != f"refs/heads/{branch}":
            raise HandoffError(f"{tree} is not prepared for the requested branch and base or PR")
    elif tree.exists():
        raise HandoffError(f"{tree} already exists")
    origin = saved.origin if saved else handle.origin
    explicit = origin.base if isinstance(origin, BranchOrigin) else None
    base = branch_name(run, env, checkout, pr.base) if pr else explicit or _default(run, env, checkout)
    base_ref = f"refs/heads/{base}"
    local = explicit is not None and _has_ref(run, env, checkout, base_ref)
    base_sha = _git(run, env, checkout, "rev-parse", base_ref) if local else _fetch(run, env, checkout, base)
    source = base if local else f"origin/{base}"
    if saved:
        source, head = branch, _git(run, env, tree, "rev-parse", "HEAD")
    elif pr:
        source, head = f"origin/{branch}", _fetch(run, env, checkout, branch)
        if head != pr.oid:
            raise HandoffError(f"{source} no longer matches the PR head {pr.oid}")
    else:
        head = base_sha
    merge_base = _git(run, env, checkout, "merge-base", base_sha, head)
    if saved is None:
        _add_worktree(run, env, checkout, handle, head, source if pr else None)
    return BranchStart(source=source, head=head, base=base, base_sha=base_sha, merge_base=merge_base)


def verify_range(run: Runner, env: Env, tree: Path, scope: str, checks: list[list[str]]) -> None:
    """Require two distinct full commit IDs and an ancestor base."""
    match = re.fullmatch(r"([0-9a-f]{40})\.\.([0-9a-f]{40})", scope)
    if not match or match[1] == match[2]:
        raise HandoffError("--range requires two distinct full commit SHAs")
    if any(not all(part.strip() for part in pair) for pair in checks):
        raise HandoffError("--verification requires a non-blank command and result")
    base, head = match.groups()
    if any(_git(run, env, tree, "cat-file", "-t", sha) != "commit" for sha in (base, head)):
        raise HandoffError(f"{scope} must identify two commits in {tree}")
    if _git(run, env, tree, "merge-base", base, head) != base:
        raise HandoffError(f"{base} is not an ancestor of {head}")


def verify_removal(run: Runner, env: Env, checkout: Path, handle: Handle) -> str | None:
    """Check both tips against surviving refs; return any stale origin ref to drop."""
    rebase_paths = _git(
        run,
        env,
        handle.worktree,
        "rev-parse",
        "--path-format=absolute",
        "--git-path",
        "rebase-merge",
        "--git-path",
        "rebase-apply/rebasing",
    )
    if any(Path(path).exists() for path in rebase_paths.splitlines()):
        raise HandoffError(f"{handle.worktree} has a rebase in progress; finish or abort it before removing")
    branch = handle.branch
    refs = [_fetch(run, env, checkout, _default(run, env, checkout))]
    remote = run(["git", "ls-remote", "--exit-code", "origin", f"refs/heads/{branch}"], env, checkout, None)
    stale = None
    if _found(remote, 2):
        refs.append(_fetch(run, env, checkout, branch))
    elif _has_ref(run, env, checkout, f"refs/remotes/origin/{branch}"):
        stale = f"origin/{branch}"
    tip = _git(run, env, checkout, "rev-parse", f"refs/heads/{branch}")
    unique = _git(
        run, env, checkout, "log", "--oneline", tip, "--not", *refs, f"--exclude={branch}", "--branches", "--"
    )
    if unique:
        argv = ["gh", "pr", "list", "--head", branch, "--state", "merged", "--json", "state,headRefOid"]
        prs = TypeAdapter(list[PullRequestTip]).validate_json(output(run(argv, env, checkout, None)))
        if not any(pr.state == "MERGED" and pr.oid == tip for pr in prs):
            raise HandoffError(f"{branch} has commits not kept elsewhere:\n{unique}")
    detached = _git(run, env, handle.worktree, "log", "--oneline", "HEAD", "--not", tip, *refs, "--branches", "--")
    if detached:
        raise HandoffError(f"{handle.worktree} has commits at HEAD not kept elsewhere:\n{detached}")
    return stale


def copy_notes(run: Runner, env: Env, checkout: Path, handle: Handle, note_dirs: Sequence[str]) -> dict[str, object]:
    """Keep ignored notes from the given directories, renaming conflicting copies."""
    if not note_dirs:
        return {"copied_notes": [], "identical_notes": [], "renamed_notes": {}}
    ignored = _git(run, env, handle.worktree, "ls-files", "-oi", "--exclude-standard", "-z", "--", *note_dirs)
    copied, identical, renamed = [], [], {}
    tag = handle.branch.replace("/", "-")
    for note in map(Path, filter(None, ignored.split("\0"))):
        source = handle.worktree / note
        names = itertools.chain(
            [note, note.with_stem(f"{note.stem}.{tag}")],
            (note.with_stem(f"{note.stem}.{tag}-{n}") for n in itertools.count(2)),
        )
        for name in names:
            target = checkout / name
            if not target.exists():
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, target)
                if name == note:
                    copied.append(str(note))
                else:
                    renamed[str(note)] = str(name)
                break
            if filecmp.cmp(source, target, shallow=False):
                identical.append(str(note))
                break
    return {"copied_notes": copied, "identical_notes": identical, "renamed_notes": renamed}


def delete_worktree(run: Runner, env: Env, checkout: Path, handle: Handle, stale: str | None) -> None:
    """Discard the worktree and refs after the reachability check."""
    _git(run, env, checkout, "worktree", "remove", "--force", str(handle.worktree))
    _git(run, env, checkout, "branch", "-D", handle.branch)
    if stale is not None:
        _git(run, env, checkout, "branch", "-dr", stale)
