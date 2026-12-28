"""Branch, worktree, handle and note operations in the coordinator's checkout."""

import filecmp
import itertools
import json
import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile

from pydantic import ValidationError

from models import (
    BranchOrigin,
    BranchStart,
    CopiedNotes,
    DefaultBranchStart,
    Environment,
    ExplicitBranchStart,
    Handle,
    HandoffError,
    PrHead,
    PullRequestTarget,
    ReviewRange,
    ReviewSession,
    SavedHandle,
    WorktreeHandle,
)
from processes import Commands
from services import GitHub


def load_saved_handle(env: Environment, branch: str) -> SavedHandle:
    path = env.handle_path(branch)
    if not path.exists():
        raise HandoffError(f"no handoff for {branch}: {path} does not exist")
    try:
        data = json.loads(path.read_text())
        handle = WorktreeHandle.model_validate(data) if data.get("kind") == "worktree" else Handle.from_json(data)
        if handle.branch != branch:
            raise ValueError(f"saved branch is {handle.branch}, expected {branch}")
        return handle
    except (AttributeError, KeyError, TypeError, ValueError) as error:
        raise HandoffError(f"invalid handoff handle {path}: {error}") from error


def load_handle(env: Environment, branch: str) -> Handle:
    handle = load_saved_handle(env, branch)
    if isinstance(handle, WorktreeHandle):
        raise HandoffError(f"{branch} has no worker; use open to attach one, or use track or remove")
    return handle


def save_handle(env: Environment, handle: SavedHandle) -> None:
    path = env.handle_path(handle.branch)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(handle.to_json(), indent=2) + "\n")


def load_review(path: Path) -> ReviewSession | None:
    try:
        return ReviewSession.model_validate_json(path.read_bytes())
    except FileNotFoundError:
        return None
    except ValidationError as error:
        raise HandoffError.from_validation(f"review session {path}", error) from error


def save_review(path: Path, review: ReviewSession) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(mode="w", dir=path.parent, delete_on_close=False) as stream:
        stream.write(review.model_dump_json() + "\n")
        stream.close()
        Path(stream.name).replace(path)


def validate_branch(commands: Commands, branch: str) -> None:
    result = commands.capture(["git", "check-ref-format", f"refs/heads/{branch}"])
    if branch.startswith("-") or result.returncode != 0:
        raise HandoffError(f"invalid branch name {branch!r}")


@dataclass(frozen=True)
class ResolvedBase:
    branch: str
    source: str
    oid: str


def _branch_base(commands: Commands, checkout: Path, origin: BranchOrigin | PrHead) -> ResolvedBase:
    match origin:
        case DefaultBranchStart():
            base = default_branch(commands, checkout)
        case PrHead(base=base):
            pass
        case ExplicitBranchStart(branch=base):
            local_ref = f"refs/heads/{base}"
            if ref_exists(commands, checkout, local_ref):
                return ResolvedBase(base, base, commands.run(["git", "rev-parse", local_ref], cwd=checkout))
            if not branch_on_origin(commands, checkout, base):
                raise HandoffError(f"base branch {base!r} does not exist locally or on origin")
    return ResolvedBase(base, f"origin/{base}", fetch_branch(commands, checkout, base))


def prepare_new_branch(
    commands: Commands, checkout: Path, branch: str, origin: BranchOrigin, created: list[str]
) -> BranchStart:
    base = _branch_base(commands, checkout, origin)
    commands.run(["git", "-C", str(checkout), "branch", "--quiet", "--no-track", branch, base.oid])
    created.append(f"branch {branch}")
    return BranchStart(
        source=base.source, start_sha=base.oid, base_branch=base.branch, base_sha=base.oid, merge_base=base.oid
    )


def pr_head(github: GitHub, target: PullRequestTarget) -> PrHead:
    head = github.pull_request(target.number)
    # A fork's branch is not origin's branch with the same name.
    if head["isCrossRepository"]:
        raise HandoffError(f"PR {target.number}'s head is in a fork; this skill does not check out fork heads")
    return PrHead(target=target, branch=head["headRefName"], oid=head["headRefOid"], base=head["baseRefName"])


def prepare_pr_branch(commands: Commands, checkout: Path, head: PrHead, created: list[str]) -> BranchStart:
    """Check out the PR's verified head, after its base is fetched and its merge base found, so a failure creates
    no branch."""
    branch = head.branch
    remote_oid = fetch_branch(commands, checkout, branch)
    if remote_oid != head.oid:
        raise HandoffError(f"origin/{branch} is {remote_oid} but the PR's head is {head.oid}")
    local_exists = ref_exists(commands, checkout, f"refs/heads/{branch}")
    if local_exists:
        local_oid = commands.run(["git", "-C", str(checkout), "rev-parse", f"refs/heads/{branch}"])
        if local_oid != remote_oid:
            raise HandoffError(f"local {branch} is {local_oid} but origin/{branch} is {remote_oid}; ask which to use")
    base_oid = fetch_branch(commands, checkout, head.base)
    merge_base = commands.run(["git", "-C", str(checkout), "merge-base", base_oid, remote_oid])
    if not local_exists:
        commands.run(["git", "-C", str(checkout), "branch", "--quiet", "--track", branch, f"origin/{branch}"])
        created.append(f"branch {branch}")
    return BranchStart(
        source=f"origin/{branch}", start_sha=remote_oid, base_branch=head.base, base_sha=base_oid, merge_base=merge_base
    )


def existing_worktree_start(
    commands: Commands, checkout: Path, handle: WorktreeHandle, origin: BranchOrigin | PrHead
) -> BranchStart:
    worktree = handle.worktree
    ref = commands.capture(["git", "-C", str(worktree), "symbolic-ref", "--quiet", "HEAD"])
    if ref.returncode != 0 or ref.stdout.strip() != f"refs/heads/{handle.branch}":
        raise HandoffError(f"{worktree} is not on branch {handle.branch}")
    head = commands.run(["git", "rev-parse", "HEAD"], cwd=worktree)
    base = _branch_base(commands, checkout, origin)
    merge_base = commands.run(["git", "merge-base", base.oid, head], cwd=worktree)
    return BranchStart(
        source=handle.branch, start_sha=head, base_branch=base.branch, base_sha=base.oid, merge_base=merge_base
    )


def check_review_range(commands: Commands, worktree: Path, commits: ReviewRange) -> None:
    for sha in (commits.merge_base, commits.head):
        result = commands.capture(["git", "cat-file", "-t", sha], cwd=worktree)
        if result.returncode != 0 or result.stdout.strip() != "commit":
            raise HandoffError(f"{sha} is not a commit in {worktree}")
    if commands.run(["git", "merge-base", commits.merge_base, commits.head], cwd=worktree) != commits.merge_base:
        raise HandoffError(f"{commits.merge_base} is not an ancestor of {commits.head}")


def check_nothing_lost(commands: Commands, github: GitHub, checkout: Path, branch: str) -> bool:
    """Refuse loss of commits; return whether the branch exists on origin."""
    default = default_branch(commands, checkout)
    fetch_branch(commands, checkout, default)
    on_origin = branch_on_origin(commands, checkout, branch)
    if on_origin:
        fetch_branch(commands, checkout, branch)
    tip = commands.run(["git", "-C", str(checkout), "rev-parse", f"refs/heads/{branch}"])
    prs = github.pull_requests_for_head(branch)
    # A squash merge does not place the branch's commits on the default branch.
    if any(pr["state"] == "MERGED" and pr["headRefOid"] == tip for pr in prs):
        return on_origin
    base = f"origin/{branch}" if on_origin else f"origin/{default}"
    unpushed = commands.run(["git", "-C", str(checkout), "log", "--oneline", f"{base}..refs/heads/{branch}"])
    if unpushed:
        raise HandoffError(f"{branch} has commits that are not on {base} and no merged PR at its head:\n{unpushed}")
    return on_origin


def check_head_kept(commands: Commands, worktree: Path, branch: str, on_origin: bool) -> None:
    """Refuse when the worktree's HEAD has commits no branch or remote ref keeps, as in a rebase in progress.

    The branch counts, as `check_nothing_lost` has vetted it; `origin/<branch>` counts only while the branch is on
    origin, as `remove` drops it otherwise.
    """
    dropped = [] if on_origin else [f"--exclude=origin/{branch}"]
    detached = commands.run(
        ["git", "-C", str(worktree), "log", "--oneline", "HEAD", "--not", "--branches", *dropped, "--remotes"]
    )
    if detached:
        raise HandoffError(f"{worktree} has commits at HEAD that no branch keeps:\n{detached}")


def copy_notes(commands: Commands, worktree: Path, checkout: Path, branch: str) -> CopiedNotes:
    """Copy gitignored .agents files except skill caches, preserving differing coordinator notes."""
    ignored = commands.run(
        ["git", "-C", str(worktree), "ls-files", "--others", "--ignored", "--exclude-standard", "-z", "--", ".agents"]
    )
    notes = [Path(path) for path in ignored.split("\0") if path and not Path(path).is_relative_to(".agents/skills")]
    copied: list[Path] = []
    identical: list[Path] = []
    renamed: dict[Path, Path] = {}
    tag = branch.replace("/", "-")
    for note in notes:
        candidates = itertools.chain(
            [note, note.with_name(f"{note.stem}.{tag}{note.suffix}")],
            (note.with_name(f"{note.stem}.{tag}-{n}{note.suffix}") for n in itertools.count(2)),
        )
        target = next(
            path
            for path in candidates
            if not (checkout / path).exists() or filecmp.cmp(worktree / note, checkout / path, shallow=False)
        )
        if (checkout / target).exists():
            identical.append(note)
            continue
        (checkout / target).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(worktree / note, checkout / target)
        if target == note:
            copied.append(note)
        else:
            renamed[note] = target
    return CopiedNotes(copied=copied, identical=identical, renamed=renamed)


def default_branch(commands: Commands, checkout: Path) -> str:
    """Ask origin; many clones do not have refs/remotes/origin/HEAD."""
    symref = commands.run(["git", "-C", str(checkout), "ls-remote", "--symref", "origin", "HEAD"]).splitlines()[0]
    match = re.fullmatch(r"ref: refs/heads/(\S+)\tHEAD", symref)
    if match is None:
        raise HandoffError(f"origin did not name its default branch: {symref}")
    return str(match.group(1))


def fetch_branch(commands: Commands, checkout: Path, branch: str) -> str:
    commands.run(
        ["git", "-C", str(checkout), "fetch", "--quiet", "origin", f"+refs/heads/{branch}:refs/remotes/origin/{branch}"]
    )
    return commands.run(["git", "-C", str(checkout), "rev-parse", f"refs/remotes/origin/{branch}"])


def branch_on_origin(commands: Commands, checkout: Path, branch: str) -> bool:
    result = commands.capture(
        ["git", "-C", str(checkout), "ls-remote", "--exit-code", "origin", f"refs/heads/{branch}"]
    )
    if result.returncode not in (0, 2):
        raise HandoffError(f"git ls-remote origin {branch}: {result.stderr.strip()}")
    return result.returncode == 0


def ref_exists(commands: Commands, checkout: Path, ref: str) -> bool:
    result = commands.capture(["git", "-C", str(checkout), "show-ref", "--verify", "--quiet", ref])
    if result.returncode not in (0, 1):
        raise HandoffError(f"git show-ref {ref}: {result.stderr.strip()}")
    return result.returncode == 0
