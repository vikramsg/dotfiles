#!/usr/bin/env -S uv run --no-project --script
# /// script
# requires-python = ">=3.14"
# dependencies = []
# ///
"""Open, message, watch and remove a handoff worker in Herdr or Rex.

A worker is an OpenCode child session of the coordinator, in its own git worktree, shown next to the coordinator: as a
Herdr space or as a Rex tab, each holding one pane with OpenCode mini attached to the worker. Instructions use the
OpenCode API; OpenCode delivers the worker's replies natively to its parent.

Effects:
    - `open` creates a branch, a worktree at `~/.herdr/worktrees/<repo>/<slug>`, an OpenCode session and the worker's
      pane, and saves a handle in `<git common dir>/handoff/<branch>.json` that later commands read.
    - `watch` creates an OpenCode automation named `handoff watch <handle path>` on the coordinator's session; every
      5 minutes it runs `notify`, which messages the coordinator when the worker or one of its subagents becomes
      blocked, or the worker stays queued from one run to the next, keeping what it last saw in
      `<git common dir>/handoff/<branch>.watch-status`.
      `unwatch`, `stop` and `remove` delete the automation and that file.
    - `remove` interrupts the worker, copies its gitignored notes under `.agents/` into the checkout it runs from,
      closes the pane, removes the worktree, and deletes the branch and the worker's OpenCode session.

Prerequisites:
    `git`, `gh`, `opencode` connected to the OpenCode service that runs the coordinator's session (its
    `OPENCODE_SESSION_ID`), and `hc` (Herdr) or `rex` (Rex). Run it from a checkout of the repository, never from the
    worker's worktree.

Every command prints one JSON object on stdout. A failed check or command prints `{"error": ...}` on stderr and exits 1.

Usage:
    .agents/skills/handoff/cli/handoff.py check
    .agents/skills/handoff/cli/handoff.py open research-watch-gaps
    .agents/skills/handoff/cli/handoff.py open research-watch-gaps --model claude-agent/sonnet#low
    .agents/skills/handoff/cli/handoff.py open --pr 491
    .agents/skills/handoff/cli/handoff.py send research-watch-gaps < brief.md
    .agents/skills/handoff/cli/handoff.py watch research-watch-gaps
    .agents/skills/handoff/cli/handoff.py unwatch research-watch-gaps
    .agents/skills/handoff/cli/handoff.py diagnose research-watch-gaps
    .agents/skills/handoff/cli/handoff.py stop research-watch-gaps
    .agents/skills/handoff/cli/handoff.py remove research-watch-gaps
"""

import argparse
import dataclasses
import filecmp
import itertools
import json
import os
import re
import secrets
import shlex
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any, Literal, override

type Backend = Literal["herdr", "rex"]
type Outcome = Literal["succeeded", "failed", "interrupted"]
type WorkerStatus = Literal["idle", "running", "queued", "failed", "interrupted", "blocked"]


class HandoffError(Exception):
    """A check failed or a command it ran returned an error; the message says which."""


class SessionNotFoundError(HandoffError):
    """OpenCode has no session with the ID the request named."""


@dataclasses.dataclass(frozen=True)
class Environment:
    """The variables and checkout the script runs with, read once at start."""

    checkout: Path
    home: Path
    hc_terminal_id: str | None
    term_program: str | None
    rex_block: str | None
    opencode_session_id: str | None

    @classmethod
    def from_process(cls) -> Environment:
        """Read the environment of this process and the top of the git checkout it runs in."""
        return cls(
            checkout=Path(_run(["git", "rev-parse", "--show-toplevel"])),
            home=Path.home(),
            hc_terminal_id=os.environ.get("HC_TERMINAL_ID") or None,
            term_program=os.environ.get("TERM_PROGRAM") or None,
            rex_block=os.environ.get("REX_BLOCK") or None,
            opencode_session_id=os.environ.get("OPENCODE_SESSION_ID") or None,
        )

    def worktree_for(self, branch: str) -> Path:
        """`~/.herdr/worktrees/<repo>/<slug>`, where the Herdr app's New worktree dialog puts the branch.

        `<repo>` is the folder name of the main checkout. The slug is the `herdr` skill's `worktree` script's `slug()`,
        so this CLI, the app and that script agree on a branch's folder.
        """
        common = Path(
            _run(["git", "-C", str(self.checkout), "rev-parse", "--path-format=absolute", "--git-common-dir"])
        )
        main_checkout = common.parent if common.name == ".git" else common
        slug = re.sub(r"[^\w.-]+", "-", branch).strip("-") or "branch"
        return Path(os.path.normpath(self.home / ".herdr" / "worktrees" / main_checkout.name / slug))


@dataclasses.dataclass(frozen=True)
class HerdrPlacement:
    """The worker's pane as Herdr terminal `terminal`, the only pane of space `space_id` in the `herdr-app` document."""

    terminal: str
    space_id: str


@dataclasses.dataclass(frozen=True)
class RexPlacement:
    """The worker's pane as Rex block `block_id`, the only block of tab `window_id`."""

    window_id: str
    block_id: str


type Placement = HerdrPlacement | RexPlacement


@dataclasses.dataclass(frozen=True)
class Handle:
    """What `open` created for a branch, saved so later commands take only the branch name."""

    branch: str
    worktree: Path
    worker_session_id: str
    coordinator_session_id: str
    placement: Placement

    def to_json(self) -> dict[str, Any]:
        """The handle as stored on disk; the placement is keyed by its backend."""
        backend = "herdr" if isinstance(self.placement, HerdrPlacement) else "rex"
        return {
            "branch": self.branch,
            "worktree": str(self.worktree),
            "worker_session_id": self.worker_session_id,
            "coordinator_session_id": self.coordinator_session_id,
            backend: dataclasses.asdict(self.placement),
        }

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> Handle:
        """Read a handle written by `to_json`."""
        placement: Placement = HerdrPlacement(**data["herdr"]) if "herdr" in data else RexPlacement(**data["rex"])
        return cls(
            branch=data["branch"],
            worktree=Path(data["worktree"]),
            worker_session_id=data["worker_session_id"],
            coordinator_session_id=data["coordinator_session_id"],
            placement=placement,
        )


@dataclasses.dataclass(frozen=True)
class Coordinator:
    """The coordinator that `check` confirmed: its backend and OpenCode session."""

    backend: Backend
    session_id: str


@dataclasses.dataclass(frozen=True)
class PrHead:
    """A PR's head branch on origin and the commit GitHub reports for it."""

    branch: str
    oid: str


@dataclasses.dataclass(frozen=True)
class WorkerModel:
    """An explicit worker model, shared by the session API and mini's launch argument."""

    provider_id: str
    model_id: str
    variant: str | None

    @classmethod
    def from_cli(cls, value: str) -> WorkerModel:
        """Parse `provider/model[#variant]`; whether OpenCode offers it is checked by `missing_from`."""
        match = re.fullmatch(r"([^/#]+)/([^#]+)(?:#([^#]+))?", value)
        if match is None:
            raise argparse.ArgumentTypeError("expected provider/model[#variant]")
        return cls(provider_id=match[1], model_id=match[2], variant=match[3])

    def missing_from(self, models: list[dict[str, Any]]) -> str | None:
        """Why `models`, as `GET /api/model` lists them, lacks this model or variant; `None` when it has both."""
        found = [m for m in models if m["providerID"] == self.provider_id and m["id"] == self.model_id]
        if not found:
            return f"OpenCode offers no model {self.provider_id}/{self.model_id}"
        variants = [variant["id"] for variant in found[0].get("variants") or []]
        if self.variant is not None and self.variant not in variants:
            return f"{self.provider_id}/{self.model_id} has no variant {self.variant}; it has {variants}"
        return None

    def to_ref(self) -> dict[str, str]:
        """Serialize the model for the session model API."""
        result = {"providerID": self.provider_id, "id": self.model_id}
        if self.variant is not None:
            result["variant"] = self.variant
        return result

    @override
    def __str__(self) -> str:
        variant = f"#{self.variant}" if self.variant is not None else ""
        return f"{self.provider_id}/{self.model_id}{variant}"


@dataclasses.dataclass(frozen=True)
class SessionState:
    """One snapshot of an OpenCode session: the worker's or one of its subagents'.

    Attributes:
        outcome: How the last finished run ended (`succeeded`, `failed` or `interrupted`); `None` before the first
            run. It keeps that value while a new run is active.
        inbox: IDs of messages queued for the agent and not yet delivered to it.
    """

    session_id: str
    title: str
    running: bool
    outcome: Outcome | None
    time: dict[str, Any]
    permissions: list[dict[str, Any]]
    forms: list[dict[str, Any]]
    inbox: list[str]

    def request_ids(self) -> list[str]:
        """The IDs of its pending permission requests and questions."""
        return sorted(request["id"] for request in self.permissions + self.forms)

    def status(self) -> WorkerStatus:
        """The one status a coordinator acts on, in the order `blocked` > `running` > `queued` > outcome > `idle`."""
        if self.permissions or self.forms:
            return "blocked"
        if self.running:
            return "running"
        if self.inbox:
            return "queued"
        match self.outcome:
            case "failed" | "interrupted":
                return self.outcome
        return "idle"


@dataclasses.dataclass(frozen=True)
class WatchStep:
    """What one `notify` run does: the state it keeps for the next run, and the message it sends, if any."""

    keep: str
    message: str | None


@dataclasses.dataclass(frozen=True)
class WorkerSnapshot:
    """The worker's session and the sessions of the subagents it started, such as its reviewer."""

    worker: SessionState
    subagents: list[SessionState]

    def status(self) -> WorkerStatus:
        """The worker's status, `blocked` also when only a subagent waits for an answer."""
        if any(subagent.request_ids() for subagent in self.subagents):
            return "blocked"
        return self.worker.status()

    def watch_step(self, branch: str, previous: str | None) -> WatchStep:
        """The watch's step after the state `previous` that the last run kept (`None` before the first run).

        - Blocked, in the worker or a subagent: reported on first sighting, and again when the pending requests
          change. A subagent's request can leave the worker idle with no native result, so the message names the
          sessions that wait.
        - Queued: reported only when the same inbox messages were already queued at the last run, so it means they
          waited at least one watch interval; a worker between two runs is queued for a moment. Reported once; a
          changed inbox starts over.
        - Anything else is left to native results and reported never.
        """
        waiting = [session for session in (self.worker, *self.subagents) if session.request_ids()]
        if waiting:
            names = ", ".join(
                "the worker" if session is self.worker else f"its subagent {session.session_id} ({session.title})"
                for session in waiting
            )
            blocked = " ".join(["blocked", *(i for session in waiting for i in session.request_ids())])
            text = f"HANDOFF {branch} watch: {names} waits for an answer. `diagnose {branch}` shows what it asks."
            return WatchStep(keep=blocked, message=text if previous != blocked else None)
        if self.worker.inbox and not self.worker.running:
            seen = " ".join(["queued", *self.worker.inbox])
            reported = " ".join(["queued-reported", *self.worker.inbox])
            if previous == seen:
                text = (
                    f"HANDOFF {branch} watch: the worker is queued: messages have waited in its inbox since the last "
                    "check and it is not running."
                )
                return WatchStep(keep=reported, message=text)
            return WatchStep(keep=reported if previous == reported else seen, message=None)
        return WatchStep(keep="clear", message=None)


@dataclasses.dataclass(frozen=True)
class CopiedNotes:
    """Where `remove` put each of the worker's notes, as paths relative to the worktree and the checkout.

    Attributes:
        copied: Notes copied to the same path in the checkout.
        identical: Notes skipped because an identical file was already in the checkout.
        renamed: Notes copied under a name with the branch in it, because a different file held the same path.
    """

    copied: list[Path]
    identical: list[Path]
    renamed: dict[Path, Path]


def check(env: Environment, backend_flag: Backend | None) -> Coordinator:
    """Pick the backend and read the coordinator's OpenCode session. Changes nothing.

    The backend is `backend_flag` when given; otherwise Herdr when `HC_TERMINAL_ID` is set and Rex when `TERM_PROGRAM`
    is `rex` and `REX_BLOCK` is set.

    Raises:
        HandoffError: Both or neither backend is detected without a flag, or `OPENCODE_SESSION_ID` is unset or names
            no session of the OpenCode service; the worker needs it as its parent session.
    """
    backend = backend_flag or _detect_backend(env)
    if env.opencode_session_id is None:
        raise HandoffError("OPENCODE_SESSION_ID is not set: the worker would have no session to report to")
    try:
        _api("get", f"/api/session/{env.opencode_session_id}")
    except SessionNotFoundError as error:
        raise HandoffError(f"OPENCODE_SESSION_ID {env.opencode_session_id} is not a session of this service") from error
    return Coordinator(backend=backend, session_id=env.opencode_session_id)


def open_worker(
    env: Environment, backend_flag: Backend | None, target: str | int, title: str, model: WorkerModel | None
) -> dict[str, Any]:
    """Prepare a branch and its worktree, create and move its child session, then attach mini and save a handle.

    `target` is a new branch name or a PR number. A new branch starts from origin's default branch, fetched now, with
    no upstream. A PR's head branch must be on origin at the PR's head commit; it is tracked locally, and an existing
    local branch must point at the same commit. An explicit model must be one OpenCode offers; it is set before
    attachment and passed to mini. Without one, no model is set and mini selects its own default and variant.

    Mini shows the session's folder from when it starts, so it attaches only after the move.

    Raises:
        HandoffError: A check failed; raised before anything is created. A later step failed; the message lists what
            had already been created (branch, worktree, session, terminal), which is kept.
    """
    coordinator = check(env, backend_flag)
    if model is not None:
        # Checked before anything is created, so a typo leaves no branch, worktree, session or pane behind.
        missing = model.missing_from(_api("get", "/api/model")["data"])
        # `GET /api/model` has answered once without a provider's models; a second read tells that from a typo.
        if missing is not None:
            missing = model.missing_from(_api("get", "/api/model")["data"])
        if missing is not None:
            raise HandoffError(missing)
    head = _pr_head(env.checkout, target) if isinstance(target, int) else None
    branch = head.branch if head else str(target)
    handle_path = _handle_path(env.checkout, branch)
    if handle_path.exists():
        raise HandoffError(f"a handoff for {branch} already exists: {handle_path}")
    worktree = env.worktree_for(branch)
    if worktree.exists():
        raise HandoffError(f"{worktree} already exists")

    branch_existed = _ref_exists(env.checkout, f"refs/heads/{branch}")
    start = _prepare_pr_branch(env.checkout, head) if head else _prepare_new_branch(env.checkout, branch)
    created = [] if branch_existed else [f"branch {branch}"]
    try:
        worktree.parent.mkdir(parents=True, exist_ok=True)
        _run(["git", "-C", str(env.checkout), "worktree", "add", "--quiet", str(worktree), branch])
        created.append(f"worktree {worktree}")
        session = _api("post", "/api/session", {"title": title or branch, "parentID": coordinator.session_id})
        worker_session_id = session["data"]["id"]
        created.append(f"OpenCode session {worker_session_id}")
        _api("post", f"/api/session/{worker_session_id}/move", {"directory": str(worktree)})
        if model is not None:
            _api("post", f"/api/session/{worker_session_id}/model", {"model": model.to_ref()})
        match coordinator.backend:
            case "herdr":
                terminal = _herdr_start(worktree, worker_session_id, model)
                created.append(f"Herdr terminal {terminal}")
                space_id = _herdr_add_space(worktree, terminal)
                placement: Placement = HerdrPlacement(terminal=terminal, space_id=space_id)
            case "rex":
                placement = _rex_open(env, branch, worktree, worker_session_id, model)
                created.append(f"Rex tab {placement.window_id}")
        handle = Handle(branch, worktree, worker_session_id, coordinator.session_id, placement)
        handle_path.parent.mkdir(parents=True, exist_ok=True)
        handle_path.write_text(json.dumps(handle.to_json(), indent=2) + "\n")
    except HandoffError as error:
        raise HandoffError(f"{error}. Already created and kept: {'; '.join(created) or 'nothing'}") from error
    return {
        "backend": coordinator.backend,
        "branch": branch,
        "from": start,
        "worktree": str(worktree),
        "worker_session_id": worker_session_id,
        "coordinator_session_id": coordinator.session_id,
        **dataclasses.asdict(placement),
    }


def send(env: Environment, branch: str, text: str) -> dict[str, Any]:
    """Deliver `text` to the worker's session as a steer message, read before its next model call even mid-turn.

    Returns once the message is queued, not when the worker has read it.
    """
    handle = _load_handle(env.checkout, branch)
    message = _api("post", f"/api/session/{handle.worker_session_id}/prompt", {"text": text, "delivery": "steer"})
    return {"message_id": message["data"]["id"]}


def watch(env: Environment, branch: str) -> dict[str, Any]:
    """Start an OpenCode automation that runs `notify <branch>` from this checkout every 5 minutes.

    A shell automation, because Code Mode in the coordinator's harness may have no shell tool. It belongs to the
    coordinator's session and is named `handoff watch <handle path>`, which is how `unwatch`, `stop`, `remove` and an
    orphaned `notify` find it, from any checkout of the repository. When one already exists, it is kept and none is
    created.
    """
    handle = _load_handle(env.checkout, branch)
    name = f"handoff watch {_handle_path(env.checkout, branch)}"
    existing = _watches(name)
    if existing:
        return {"automation_id": existing[0]}
    script = shlex.quote(str(Path(__file__).resolve()))
    command = (
        f"cd {shlex.quote(str(env.checkout))} && uv run --no-project --script {script} notify {shlex.quote(branch)}"
    )
    automation = _api(
        "post",
        "/api/experimental/automation",
        {
            "sessionID": handle.coordinator_session_id,
            "name": name,
            "trigger": {"type": "every", "every": "5 minutes"},
            "action": {"type": "shell", "command": command},
        },
    )
    return {"automation_id": automation["data"]["id"]}


def unwatch(env: Environment, branch: str) -> dict[str, Any]:
    """Delete the branch's watch automations and its status file; with none, deletes nothing and succeeds."""
    return {"deleted_watches": _unwatch(env.checkout, branch)}


def notify(env: Environment, branch: str) -> dict[str, Any]:
    """Message the coordinator when the worker or a subagent becomes blocked, or the worker stays queued.

    The watch automation runs this every 5 minutes; coordinators do not. Native results report the worker's replies,
    errors and cancellations, so every other status is left to them. `WorkerSnapshot.watch_step` decides what to
    report from the state the last run kept in `<branch>.watch-status` next to the handle: `blocked` on first
    sighting, `queued` only when the same messages were already queued at the last run. The file is written only after
    the message is posted, so a failed post is retried on the next run. When the handle is gone, it deletes the
    branch's watches instead, so an orphaned watch stops itself.
    """
    handle_path = _handle_path(env.checkout, branch)
    if not handle_path.exists():
        return {"deleted_watches": _unwatch(env.checkout, branch)}
    handle = _load_handle(env.checkout, branch)
    snapshot = _worker_snapshot(handle.worker_session_id)
    status_path = handle_path.with_suffix(".watch-status")
    previous = status_path.read_text() if status_path.exists() else None
    step = snapshot.watch_step(branch, previous)
    if step.message is not None:
        _api(
            "post", f"/api/session/{handle.coordinator_session_id}/prompt", {"text": step.message, "delivery": "steer"}
        )
    if step.keep != previous:
        status_path.write_text(step.keep)
    return {"status": snapshot.status(), "reported": step.message is not None}


def diagnose(env: Environment, branch: str) -> dict[str, Any]:
    """One read-only snapshot of the worker: its status, session state, subagents and the last 40 lines of its screen.

    A Herdr terminal that no longer exists gives an empty screen and `terminal_live: false`, not an error.
    """
    handle = _load_handle(env.checkout, branch)
    snapshot = _worker_snapshot(handle.worker_session_id)
    state = snapshot.worker
    match handle.placement:
        case HerdrPlacement(terminal=terminal):
            read = subprocess.run(["hc", "read", terminal, "--lines", "0"], capture_output=True, text=True, check=False)
            # A removed terminal has no screen; the session snapshot is still the answer.
            if read.returncode != 0 and not _hc_not_found(read.stderr):
                raise HandoffError(f"hc read {terminal}: {read.stderr.strip() or read.stdout.strip()}")
            screen = read.stdout if read.returncode == 0 else ""
        case RexPlacement(block_id=block_id):
            screen = _run(["rex", "capture", "-b", block_id, "--trim"])
    return {
        "status": snapshot.status(),
        **_terminal_live(handle.placement),
        "outcome": state.outcome,
        "time": state.time,
        "permissions": state.permissions,
        "forms": state.forms,
        "inbox": len(state.inbox),
        "subagents": [
            {
                "session_id": subagent.session_id,
                "title": subagent.title,
                "status": subagent.status(),
                "permissions": subagent.permissions,
                "forms": subagent.forms,
            }
            for subagent in snapshot.subagents
        ],
        "screen": [line for line in screen.splitlines() if line.strip()][-40:],
        "export_command": f"opencode session export {handle.worker_session_id} --sanitize",
    }


def stop(env: Environment, branch: str) -> dict[str, Any]:
    """Delete the branch's watch, interrupt the worker's running turn, if any, and tell it to stay idle.

    Closes nothing.
    """
    handle = _load_handle(env.checkout, branch)
    deleted_watches = _unwatch(env.checkout, branch)
    interrupted = _api("post", f"/api/session/{handle.worker_session_id}/interrupt")["interrupted"]
    text = "Stop working on this task now and stay idle until you get a new message."
    _api("post", f"/api/session/{handle.worker_session_id}/prompt", {"text": text, "delivery": "steer"})
    return {"interrupted": interrupted, "deleted_watches": deleted_watches}


def remove(env: Environment, branch: str, force: bool) -> dict[str, Any]:
    """Interrupt the worker, copy its notes, close its pane, and delete its worktree, branch, handle and session.

    In order:
        1. Refuse when the worker's Herdr space or Rex tab shows another pane, since closing it would close that too.
        2. Delete the branch's watch and interrupt the worker and its subagents as `_interrupt_worker` describes, so
           none commits or writes after the checks below. Unlike `stop`, it sends no message, which would start a new
           turn.
        3. Refuse when a commit on the branch would be lost: unless a merged PR's head equals the local branch, every
           local commit must be on `origin/<branch>`, or, when the branch is not on origin, on origin's default branch.
        4. Without `force`, refuse when the worktree has changes or untracked files (gitignored files do not count).
        5. Copy the notes as `_copy_notes` describes.
        6. Drop the handle's Herdr space and end its terminal, or close the handle's Rex tab; remove the worktree;
           delete the branch, and `origin/<branch>` when the branch is gone from origin; delete the handle.
        7. Delete the worker's OpenCode session, which also deletes its subagents' sessions.

    Raises:
        HandoffError: A refusal at step 1 changed nothing; at step 3 or 4, the worker is left as `stop` leaves it:
            interrupted, unwatched, with its worktree, branch and pane in place. A failed later step keeps the steps
            before it done.
    """
    handle = _load_handle(env.checkout, branch)
    worktree = handle.worktree
    others = _other_panes(handle.placement)
    if others:
        raise HandoffError(f"the worker's space or tab also shows {', '.join(others)}; close them first")
    deleted_watches = _unwatch(env.checkout, branch)
    interrupted = _interrupt_worker(handle.worker_session_id)
    on_origin = _check_nothing_lost(env.checkout, branch)
    if not force:
        changes = _run(["git", "-C", str(worktree), "status", "--porcelain"])
        if changes:
            raise HandoffError(f"{worktree} has changes or untracked files:\n{changes}")

    notes = _copy_notes(worktree, env.checkout, branch)
    match handle.placement:
        case HerdrPlacement():
            _herdr_close(handle.placement)
        case RexPlacement(window_id=window_id):
            _run(["rex", "window", "close", window_id])
    _run(["git", "-C", str(env.checkout), "worktree", "remove", *(["--force"] if force else []), str(worktree)])
    _run(["git", "-C", str(env.checkout), "branch", "-D", branch])
    remote_ref = f"refs/remotes/origin/{branch}"
    drop_remote_ref = not on_origin and _ref_exists(env.checkout, remote_ref)
    if drop_remote_ref:
        _run(["git", "-C", str(env.checkout), "branch", "-dr", f"origin/{branch}"])
    _handle_path(env.checkout, branch).unlink()
    _api("delete", f"/api/session/{handle.worker_session_id}")
    return {
        "worktree": str(worktree),
        "interrupted": interrupted,
        "copied_notes": [str(note) for note in notes.copied],
        "identical_notes": [str(note) for note in notes.identical],
        "renamed_notes": {str(source): str(target) for source, target in notes.renamed.items()},
        "branch_deleted": branch,
        "remote_ref_dropped": drop_remote_ref,
        "deleted_watches": deleted_watches,
        "session_deleted": handle.worker_session_id,
    }


def _detect_backend(env: Environment) -> Backend:
    herdr = env.hc_terminal_id is not None
    rex = env.term_program == "rex" and env.rex_block is not None
    if herdr == rex:
        found = "both Herdr (HC_TERMINAL_ID) and Rex (TERM_PROGRAM=rex, REX_BLOCK)" if herdr else "neither"
        raise HandoffError(f"found {found}; pass --backend herdr or --backend rex")
    return "herdr" if herdr else "rex"


def _prepare_new_branch(checkout: Path, branch: str) -> str:
    default = _default_branch(checkout)
    oid = _fetch_branch(checkout, default)
    _run(["git", "-C", str(checkout), "branch", "--quiet", "--no-track", branch, oid])
    return f"origin/{default} {oid}"


def _pr_head(checkout: Path, pr: int) -> PrHead:
    head = json.loads(
        _run(["gh", "pr", "view", str(pr), "--json", "headRefName,headRefOid,isCrossRepository"], cwd=checkout)
    )
    # A fork's head is not on origin: a branch of the same name there is a different branch.
    if head["isCrossRepository"]:
        raise HandoffError(f"PR {pr}'s head is in a fork; this skill does not check out fork heads")
    return PrHead(branch=head["headRefName"], oid=head["headRefOid"])


def _prepare_pr_branch(checkout: Path, head: PrHead) -> str:
    branch = head.branch
    remote_oid = _fetch_branch(checkout, branch)
    if remote_oid != head.oid:
        raise HandoffError(f"origin/{branch} is {remote_oid} but the PR's head is {head.oid}")
    if _ref_exists(checkout, f"refs/heads/{branch}"):
        local_oid = _run(["git", "-C", str(checkout), "rev-parse", f"refs/heads/{branch}"])
        if local_oid != remote_oid:
            raise HandoffError(f"local {branch} is {local_oid} but origin/{branch} is {remote_oid}; ask which to use")
    else:
        _run(["git", "-C", str(checkout), "branch", "--quiet", "--track", branch, f"origin/{branch}"])
    return f"origin/{branch} {remote_oid}"


def _check_nothing_lost(checkout: Path, branch: str) -> bool:
    """Raise unless deleting the local branch loses no commit; return whether the branch is on origin."""
    default = _default_branch(checkout)
    _fetch_branch(checkout, default)
    on_origin = _branch_on_origin(checkout, branch)
    if on_origin:
        _fetch_branch(checkout, branch)
    tip = _run(["git", "-C", str(checkout), "rev-parse", f"refs/heads/{branch}"])
    prs = json.loads(
        _run(
            ["gh", "pr", "list", "--head", branch, "--state", "all", "--json", "number,state,headRefOid"], cwd=checkout
        )
    )
    # A squash merge leaves the branch's commits out of the default branch, so only the PR can show they were merged.
    if any(pr["state"] == "MERGED" and pr["headRefOid"] == tip for pr in prs):
        return on_origin
    base = f"origin/{branch}" if on_origin else f"origin/{default}"
    unpushed = _run(["git", "-C", str(checkout), "log", "--oneline", f"{base}..refs/heads/{branch}"])
    if unpushed:
        raise HandoffError(f"{branch} has commits that are not on {base} and no merged PR at its head:\n{unpushed}")
    return on_origin


def _copy_notes(worktree: Path, checkout: Path, branch: str) -> CopiedNotes:
    """Copy every gitignored file under the worktree's `.agents/`, outside `.agents/skills/`, into `checkout`.

    A note goes to the first free path of `<path>`, `<stem>.<b><suffix>`, `<stem>.<b>-2<suffix>`, `-3`, …, with `<b>`
    the branch with `/` as `-`. It is skipped when one of those paths before the free one holds an identical file, so a
    note an earlier `remove` of the branch copied is not copied again.
    """
    ignored = _run(
        ["git", "-C", str(worktree), "ls-files", "--others", "--ignored", "--exclude-standard", "-z", "--", ".agents"]
    )
    # Caches such as __pycache__ under the tracked skills are not notes.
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


def _other_panes(placement: Placement) -> list[str]:
    """The terminals or blocks, other than the worker's, in the space or tab that `remove` closes."""
    match placement:
        case HerdrPlacement(terminal=terminal, space_id=space_id):
            reply = _hc_rpc("doc.get", {"name": "herdr-app"})
            if "error" in reply:
                raise HandoffError(f"doc.get herdr-app: {reply['error']}")
            value = reply["result"]["value"]
            spaces = value.get("spaces") if isinstance(value, dict) else None
            if not isinstance(spaces, list):
                raise HandoffError(f"the herdr-app document has a shape this CLI does not know: {value!r}")
            shown = [
                t
                for space in spaces
                if isinstance(space, dict) and space.get("id") == space_id
                for t in _space_terminals(space)
            ]
            return [t for t in shown if t != terminal]
        case RexPlacement(window_id=window_id, block_id=block_id):
            window = json.loads(_run(["rex", "window", "inspect", window_id, "--json"]))
            blocks = [block["block_id"] for layer in window["layers"] for block in layer["blocks"]]
            return [b for b in blocks if b != block_id]


def _space_terminals(space: object) -> list[str]:
    """The terminals a `herdr-app` space shows in its tabs.

    The document is the Herdr app's own format, not a public API, so any shape this does not know fails rather than
    being guessed at, as the `herdr` skill's `worktree` script does.

    Raises:
        HandoffError: The space, a tab or a layout node has a shape this does not know.
    """
    tabs = space.get("tabs") if isinstance(space, dict) else None
    if not isinstance(tabs, list) or not all(isinstance(tab, dict) for tab in tabs):
        raise HandoffError(f"a herdr-app space has a shape this CLI does not know: {space!r}")
    return [terminal for tab in tabs for terminal in _terminals(tab.get("root"))]


def _terminals(node: object) -> list[str]:
    """The terminals of a `herdr-app` layout node and its children; see `_space_terminals` for unknown shapes."""
    if isinstance(node, dict):
        children = node.get("children")
        if node.get("type") in ("row", "column") and isinstance(children, list):
            return [terminal for child in children for terminal in _terminals(child)]
        content = node.get("content")
        if node.get("type") == "block" and isinstance(content, dict) and isinstance(content.get("terminal"), str):
            return [content["terminal"]]
    raise HandoffError(f"a herdr-app layout node has a shape this CLI does not know: {node!r}")


def _terminal_live(placement: Placement) -> dict[str, bool]:
    match placement:
        case HerdrPlacement(terminal=terminal):
            result = subprocess.run(["hc", "get", terminal, "--json"], capture_output=True, text=True, check=False)
            # A removed terminal is not found; that is an answer, not a failure.
            if result.returncode != 0 and not _hc_not_found(result.stderr):
                raise HandoffError(f"hc get {terminal}: {result.stderr.strip() or result.stdout.strip()}")
            return {"terminal_live": result.returncode == 0 and json.loads(result.stdout)["state"] == "live"}
        case RexPlacement():
            # Rex documents no command that reports a block's liveness as JSON; diagnose shows its screen instead.
            return {}


def _interrupt_worker(worker_session_id: str) -> list[str]:
    """Interrupt the worker's running subagents, then the worker, waiting for each to stop; return the interrupted IDs.

    A subagent that stops reports its cancellation to the worker, and that report wakes an idle worker. So the worker
    is interrupted only after its subagents have stopped, and whether or not it was running before.
    """
    snapshot = _worker_snapshot(worker_session_id)
    running = [subagent.session_id for subagent in snapshot.subagents if subagent.running]
    interrupted = []
    for session_id in [*running, worker_session_id]:
        if _api("post", f"/api/session/{session_id}/interrupt")["interrupted"]:
            interrupted.append(session_id)
        # The interrupt returns before the run has stopped.
        _api("post", f"/api/experimental/session/{session_id}/wait")
    return interrupted


def _worker_snapshot(worker_session_id: str) -> WorkerSnapshot:
    active = _api("get", "/api/session/active")["data"]
    subagents = []
    for child in _api("get", f"/api/session?parentID={worker_session_id}")["data"]:
        try:
            subagents.append(_session_state(child["id"], active))
        except SessionNotFoundError:
            # Deleted between the list and its read; the worker itself is still there.
            continue
    return WorkerSnapshot(worker=_session_state(worker_session_id, active), subagents=subagents)


def _session_state(session_id: str, active: dict[str, Any]) -> SessionState:
    session = _api("get", f"/api/session/{session_id}")["data"]
    return SessionState(
        session_id=session_id,
        title=session.get("title", ""),
        running=session_id in active,
        outcome=_outcome(session.get("outcome")),
        time=session["time"],
        permissions=_api("get", f"/api/session/{session_id}/permission")["data"],
        forms=_api("get", f"/api/session/{session_id}/form")["data"],
        inbox=[message["id"] for message in _api("get", f"/api/session/{session_id}/inbox")["data"]],
    )


def _watches(name: str) -> list[str]:
    # Unfiltered, because the automation belongs to the coordinator session's project, which can be another
    # repository's; the name holds the handle's path, so it is unique per repository and branch.
    automations = _api("get", "/api/experimental/automation")["data"]
    return [automation["id"] for automation in automations if automation["name"] == name]


def _unwatch(checkout: Path, branch: str) -> list[str]:
    handle_path = _handle_path(checkout, branch)
    deleted = _watches(f"handoff watch {handle_path}")
    for automation_id in deleted:
        _api("delete", f"/api/experimental/automation/{automation_id}")
    handle_path.with_suffix(".watch-status").unlink(missing_ok=True)
    return deleted


def _outcome(value: object) -> Outcome | None:
    match value:
        case None:
            return None
        case "succeeded":
            return "succeeded"
        case "failed":
            return "failed"
        case "interrupted":
            return "interrupted"
    raise HandoffError(f"OpenCode reported an unknown session outcome {value!r}")


def _herdr_start(worktree: Path, session_id: str, model: WorkerModel | None) -> str:
    # --no-parent: the worker must outlive the coordinator's terminal.
    argv = ["hc", "run", "--json", "--bg", "--no-parent", "--cwd", str(worktree), "--", "opencode", "mini", "--session"]
    model_args = ["--model", str(model)] if model is not None else []
    return str(json.loads(_run([*argv, session_id, *model_args]))["address"])


def _herdr_add_space(worktree: Path, terminal: str) -> str:
    """Add a space showing only `terminal` to the `herdr-app` document and return its ID."""
    tab_id = "tb" + secrets.token_hex(16)
    space_id = "sp" + secrets.token_hex(16)
    block = {
        "id": "p" + secrets.token_hex(16),
        "type": "block",
        "content": {"terminal": terminal},
        "size": {"weight": 1.0},
    }
    column = {"id": "s" + secrets.token_hex(16), "type": "column", "size": {"weight": 1.0}, "children": [block]}
    # Row, column, block is the nesting the app writes for its own spaces; an empty name shows the folder's name.
    root = {"id": tab_id, "type": "row", "children": [column]}
    space = {"folder": str(worktree), "id": space_id, "name": "", "tabs": [{"id": tab_id, "name": "", "root": root}]}
    _herdr_update_spaces(lambda spaces: [*spaces, space])
    return space_id


def _herdr_close(placement: HerdrPlacement) -> None:
    _herdr_update_spaces(lambda spaces: [space for space in spaces if space["id"] != placement.space_id])
    _herdr_end_terminal(placement.terminal)


def _herdr_end_terminal(terminal: str) -> None:
    for command in ("kill", "rm"):
        result = subprocess.run(["hc", command, terminal], capture_output=True, text=True, check=False)
        if result.returncode != 0 and not _hc_not_found(result.stderr):
            raise HandoffError(f"hc {command} {terminal}: {result.stderr.strip() or result.stdout.strip()}")


def _hc_not_found(stderr: str) -> bool:
    try:
        return bool(json.loads(stderr)["error"]["kind"] == "not_found")
    except ValueError, KeyError, TypeError:
        return False


def _herdr_update_spaces(change: Callable[[list[dict[str, Any]]], list[dict[str, Any]]]) -> None:
    """Replace the `herdr-app` document's spaces with `change(spaces)` in one versioned write.

    The app writes the document whenever the user changes focus or layout, so a rejected `doc.set` is read again and
    retried, up to 5 attempts in all, as the `herdr` skill's `worktree` script does.
    """
    error = None
    for _ in range(5):
        reply = _hc_rpc("doc.get", {"name": "herdr-app"})
        if "error" in reply:
            raise HandoffError(f"doc.get herdr-app: {reply['error']}")
        value, version = reply["result"]["value"], reply["result"]["version"]
        # A VM's session has no document until its first space; the app shows the one this creates.
        if value is None:
            value = {"spaces": []}
        if not isinstance(value, dict) or not isinstance(value.get("spaces"), list):
            raise HandoffError(f"the herdr-app document has a shape this CLI does not know: {value!r}")
        value["spaces"] = change(value["spaces"])
        reply = _hc_rpc("doc.set", {"name": "herdr-app", "value": value, "version": version})
        if "error" not in reply:
            return
        error = reply["error"]
    raise HandoffError(f"doc.set herdr-app kept losing to other writes: {error}")


def _hc_rpc(method: str, params: dict[str, Any]) -> dict[str, Any]:
    """One JSON-RPC call through `hc connect`, after the hello it requires."""
    calls = [
        {"jsonrpc": "2.0", "id": 0, "method": "hello", "params": {}},
        {"jsonrpc": "2.0", "id": 1, "method": method, "params": params},
    ]
    result = subprocess.run(
        ["hc", "connect"], input="".join(json.dumps(call) + "\n" for call in calls), capture_output=True, text=True
    )
    replies = {reply.get("id"): reply for reply in map(json.loads, filter(str.strip, result.stdout.splitlines()))}
    if 1 not in replies:
        raise HandoffError(f"hc connect gave no reply to {method}: {result.stderr.strip()}")
    reply: dict[str, Any] = replies[1]
    return reply


def _rex_open(
    env: Environment, branch: str, worktree: Path, session_id: str, model: WorkerModel | None
) -> RexPlacement:
    if env.rex_block is None:
        raise HandoffError("REX_BLOCK is not set: this is not a Rex block")
    opencode = shutil.which("opencode")
    if opencode is None:
        raise HandoffError("opencode is not on PATH")
    # `rex session inspect` rejects a block ID; the block names its session.
    rex_session = json.loads(_run(["rex", "block", "inspect", env.rex_block, "--json"]))["session_id"]
    model_args = ["--model", str(model)] if model is not None else []
    # --keep-open keeps the screen readable if OpenCode exits; --shell none starts OpenCode directly.
    window = json.loads(
        _run(
            [
                "rex",
                "window",
                "new",
                "-s",
                rex_session,
                branch,
                "--cwd",
                str(worktree),
                "--focus=false",
                "--keep-open",
                "--shell",
                "none",
                "--json",
                "--",
                opencode,
                "mini",
                "--session",
                session_id,
                *model_args,
            ]
        )
    )
    return RexPlacement(window_id=window["window_id"], block_id=window["block_ids"][0])


def _api(method: str, path: str, body: dict[str, Any] | None = None) -> Any:
    """Call the OpenCode service through `opencode api`, which finds it and authenticates; `None` for no content.

    Raises:
        SessionNotFoundError: The path names a session OpenCode does not have.
        HandoffError: Any other failure.
    """
    argv = ["opencode", "api", method, path, *(["--data", json.dumps(body)] if body is not None else [])]
    try:
        result = subprocess.run(argv, capture_output=True, text=True, check=False)
    except FileNotFoundError as error:
        raise HandoffError("opencode is not on PATH") from error
    if result.returncode != 0:
        # `opencode api` prints the error body on stdout and the HTTP status on stderr.
        message = f"{' '.join(argv)}: {result.stdout.strip()} {result.stderr.strip()}"
        if '"SessionNotFoundError"' in result.stdout:
            raise SessionNotFoundError(message)
        raise HandoffError(message)
    output = result.stdout.strip()
    return json.loads(output) if output else None


def _handle_path(checkout: Path, branch: str) -> Path:
    # The git common dir is shared by every checkout of the repository and is never committed.
    common = Path(_run(["git", "-C", str(checkout), "rev-parse", "--path-format=absolute", "--git-common-dir"]))
    return common / "handoff" / f"{branch}.json"


def _load_handle(checkout: Path, branch: str) -> Handle:
    path = _handle_path(checkout, branch)
    if not path.exists():
        raise HandoffError(f"no handoff for {branch}: {path} does not exist")
    return Handle.from_json(json.loads(path.read_text()))


def _default_branch(checkout: Path) -> str:
    """Origin's default branch, asked from origin: `refs/remotes/origin/HEAD` is unset in many clones."""
    symref = _run(["git", "-C", str(checkout), "ls-remote", "--symref", "origin", "HEAD"]).splitlines()[0]
    match = re.fullmatch(r"ref: refs/heads/(\S+)\tHEAD", symref)
    if match is None:
        raise HandoffError(f"origin did not name its default branch: {symref}")
    return str(match.group(1))


def _fetch_branch(checkout: Path, branch: str) -> str:
    """Fetch origin's `branch` into `origin/<branch>` and return its commit."""
    _run(
        ["git", "-C", str(checkout), "fetch", "--quiet", "origin", f"+refs/heads/{branch}:refs/remotes/origin/{branch}"]
    )
    return _run(["git", "-C", str(checkout), "rev-parse", f"refs/remotes/origin/{branch}"])


def _branch_on_origin(checkout: Path, branch: str) -> bool:
    result = subprocess.run(
        ["git", "-C", str(checkout), "ls-remote", "--exit-code", "origin", f"refs/heads/{branch}"],
        capture_output=True,
        text=True,
        check=False,
    )
    # Exit code 2 is git's answer for "no matching ref"; anything else non-zero is a failure to ask.
    if result.returncode not in (0, 2):
        raise HandoffError(f"git ls-remote origin {branch}: {result.stderr.strip()}")
    return result.returncode == 0


def _ref_exists(checkout: Path, ref: str) -> bool:
    result = subprocess.run(
        ["git", "-C", str(checkout), "show-ref", "--verify", "--quiet", ref],
        capture_output=True,
        text=True,
        check=False,
    )
    # Exit code 1 is git's answer for "no such ref"; anything else non-zero is a failure to ask.
    if result.returncode not in (0, 1):
        raise HandoffError(f"git show-ref {ref}: {result.stderr.strip()}")
    return result.returncode == 0


def _run(argv: list[str], *, cwd: Path | None = None) -> str:
    """Run a command and return its stripped stdout.

    Raises:
        HandoffError: The command exited non-zero, or is not on `PATH`; the message holds its stderr.
    """
    try:
        result = subprocess.run(argv, cwd=cwd, capture_output=True, text=True, check=False)
    except FileNotFoundError as error:
        raise HandoffError(f"{argv[0]} is not on PATH") from error
    if result.returncode != 0:
        raise HandoffError(f"{' '.join(argv)}: {result.stderr.strip() or result.stdout.strip()}")
    return result.stdout.strip()


def main() -> None:
    """Parse the command line, run one command and print its JSON result."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    commands = parser.add_subparsers(dest="command", required=True)
    check_parser = commands.add_parser("check", help="pick the backend and read the coordinator's session")
    open_parser = commands.add_parser("open", help="prepare the branch and open the worker")
    for command_parser in (check_parser, open_parser):
        command_parser.add_argument("--backend", choices=["herdr", "rex"], help="override backend detection")
    target = open_parser.add_mutually_exclusive_group(required=True)
    target.add_argument("branch", nargs="?", help="a new branch, started from origin's default branch")
    target.add_argument("--pr", type=int, help="open the head branch of this PR")
    open_parser.add_argument("--title", default="", help="title of the worker's OpenCode session (default: branch)")
    open_parser.add_argument(
        "--model",
        type=WorkerModel.from_cli,
        help="worker and mini model: provider/model[#variant] (default: mini's selection)",
    )
    for name, help_text in (
        ("send", "send the message on stdin to the worker"),
        ("watch", "message the coordinator when the worker or a subagent is blocked, or the worker stays queued"),
        ("unwatch", "stop the watch"),
        ("notify", "run by the watch: message the coordinator if the worker became blocked or stayed queued"),
        ("diagnose", "show the worker's state, its subagents and its screen"),
        ("stop", "stop the watch, interrupt the worker and tell it to stay idle"),
        ("remove", "interrupt the worker, copy notes, close the pane, delete the worktree, branch and session"),
    ):
        commands.add_parser(name, help=help_text).add_argument("branch")
    commands.choices["remove"].add_argument(
        "--force", action="store_true", help="discard the worktree's changes and untracked files"
    )
    args = parser.parse_args()

    try:
        env = Environment.from_process()
        match args.command:
            case "check":
                coordinator = check(env, args.backend)
                result: dict[str, Any] = {**dataclasses.asdict(coordinator), "checkout": str(env.checkout)}
            case "open":
                result = open_worker(
                    env, args.backend, args.pr if args.pr is not None else args.branch, args.title, args.model
                )
            case "send":
                result = send(env, args.branch, sys.stdin.read())
            case "watch":
                result = watch(env, args.branch)
            case "unwatch":
                result = unwatch(env, args.branch)
            case "notify":
                result = notify(env, args.branch)
            case "diagnose":
                result = diagnose(env, args.branch)
            case "stop":
                result = stop(env, args.branch)
            case "remove":
                result = remove(env, args.branch, args.force)
            case _:
                parser.error(f"unknown command {args.command}")
    except HandoffError as error:
        print(json.dumps({"error": str(error)}), file=sys.stderr)
        sys.exit(1)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
