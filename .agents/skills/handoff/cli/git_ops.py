"""Branch, worktree, handle, note and tracking-issue operations in the coordinator's checkout."""

import filecmp
import itertools
import json
import re
import shutil
from pathlib import Path

from models import CopiedNotes, Environment, Handle, HandoffError, PrHead, TrackerBoard
from processes import Commands


def load_tracker_board(commands: Commands, checkout: Path, issue: int) -> TrackerBoard:
    """Read issue `issue` of the checkout's GitHub repository."""
    view = commands.run(["gh", "issue", "view", str(issue), "--json", "body"], cwd=checkout)
    return TrackerBoard.from_issue_body(json.loads(view)["body"])


def save_tracker_board(commands: Commands, checkout: Path, issue: int, board: TrackerBoard) -> None:
    commands.run(["gh", "issue", "edit", str(issue), "--body-file", "-"], cwd=checkout, stdin=board.render())


def load_handle(env: Environment, branch: str) -> Handle:
    path = env.handle_path(branch)
    if not path.exists():
        raise HandoffError(f"no handoff for {branch}: {path} does not exist")
    try:
        return Handle.from_json(json.loads(path.read_text()))
    except (KeyError, TypeError, ValueError) as error:
        raise HandoffError(f"invalid handoff handle {path}: {error}") from error


def save_handle(env: Environment, handle: Handle) -> None:
    path = env.handle_path(handle.branch)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(handle.to_json(), indent=2) + "\n")


def prepare_new_branch(commands: Commands, checkout: Path, branch: str) -> str:
    default = default_branch(commands, checkout)
    oid = fetch_branch(commands, checkout, default)
    commands.run(["git", "-C", str(checkout), "branch", "--quiet", "--no-track", branch, oid])
    return f"origin/{default} {oid}"


def pr_head(commands: Commands, checkout: Path, pr: int) -> PrHead:
    head = json.loads(
        commands.run(["gh", "pr", "view", str(pr), "--json", "headRefName,headRefOid,isCrossRepository"], cwd=checkout)
    )
    # A fork's branch is not origin's branch with the same name.
    if head["isCrossRepository"]:
        raise HandoffError(f"PR {pr}'s head is in a fork; this skill does not check out fork heads")
    return PrHead(branch=head["headRefName"], oid=head["headRefOid"])


def prepare_pr_branch(commands: Commands, checkout: Path, head: PrHead) -> str:
    branch = head.branch
    remote_oid = fetch_branch(commands, checkout, branch)
    if remote_oid != head.oid:
        raise HandoffError(f"origin/{branch} is {remote_oid} but the PR's head is {head.oid}")
    if ref_exists(commands, checkout, f"refs/heads/{branch}"):
        local_oid = commands.run(["git", "-C", str(checkout), "rev-parse", f"refs/heads/{branch}"])
        if local_oid != remote_oid:
            raise HandoffError(f"local {branch} is {local_oid} but origin/{branch} is {remote_oid}; ask which to use")
    else:
        commands.run(["git", "-C", str(checkout), "branch", "--quiet", "--track", branch, f"origin/{branch}"])
    return f"origin/{branch} {remote_oid}"


def check_nothing_lost(commands: Commands, checkout: Path, branch: str) -> bool:
    """Refuse loss of commits; return whether the branch exists on origin."""
    default = default_branch(commands, checkout)
    fetch_branch(commands, checkout, default)
    on_origin = branch_on_origin(commands, checkout, branch)
    if on_origin:
        fetch_branch(commands, checkout, branch)
    tip = commands.run(["git", "-C", str(checkout), "rev-parse", f"refs/heads/{branch}"])
    prs = json.loads(
        commands.run(
            ["gh", "pr", "list", "--head", branch, "--state", "all", "--json", "number,state,headRefOid"],
            cwd=checkout,
        )
    )
    # A squash merge does not place the branch's commits on the default branch.
    if any(pr["state"] == "MERGED" and pr["headRefOid"] == tip for pr in prs):
        return on_origin
    base = f"origin/{branch}" if on_origin else f"origin/{default}"
    unpushed = commands.run(["git", "-C", str(checkout), "log", "--oneline", f"{base}..refs/heads/{branch}"])
    if unpushed:
        raise HandoffError(f"{branch} has commits that are not on {base} and no merged PR at its head:\n{unpushed}")
    return on_origin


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
