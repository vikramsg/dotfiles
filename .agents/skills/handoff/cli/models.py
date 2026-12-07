"""Immutable handoff identities, external-data parsing and snapshot decisions."""

import argparse
import dataclasses
import json
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Literal, final, override
from uuid import UUID

type Backend = Literal["herdr", "rex"]
type Outcome = Literal["succeeded", "failed", "interrupted"]
type WorkerStatus = Literal["idle", "running", "queued", "failed", "interrupted", "blocked", "booting", "exited"]
type AgyState = Literal["idle", "working", "tool_use", "reviewing", "error", "initializing", "authenticating"]
type AgyEditorMode = Literal["default", "NORMAL", "INSERT", "VISUAL", "VISUAL LINE"]


class HandoffError(Exception):
    """A refusal or failed command; the message identifies its cause and partial effects."""


class SessionNotFoundError(HandoffError):
    """The OpenCode API has no session with the requested identity."""


@dataclasses.dataclass(frozen=True)
class LivePane:
    evidence: dict[str, Any]
    kind: Literal["live"] = dataclasses.field(default="live", init=False)


@dataclasses.dataclass(frozen=True)
class ExitedPane:
    evidence: dict[str, Any]
    kind: Literal["exited"] = dataclasses.field(default="exited", init=False)


type PaneState = LivePane | ExitedPane


@dataclasses.dataclass(frozen=True)
class Environment:
    checkout: Path
    common_dir: Path
    home: Path
    cli_path: Path
    hc_terminal_id: str | None
    term_program: str | None
    rex_block: str | None
    opencode_session_id: str | None
    agy_conversation_id: str | None

    @classmethod
    def from_values(
        cls, checkout: Path, common_dir: Path, home: Path, cli_path: Path, variables: Mapping[str, str]
    ) -> Environment:
        return cls(
            checkout,
            common_dir,
            home,
            cli_path,
            variables.get("HC_TERMINAL_ID") or None,
            variables.get("TERM_PROGRAM") or None,
            variables.get("REX_BLOCK") or None,
            variables.get("OPENCODE_SESSION_ID") or None,
            variables.get("ANTIGRAVITY_CONVERSATION_ID") or None,
        )

    def backend(self, flag: Backend | None) -> Backend:
        if flag is not None:
            return flag
        herdr = self.hc_terminal_id is not None
        rex = self.term_program == "rex" and self.rex_block is not None
        if herdr == rex:
            found = "both Herdr (HC_TERMINAL_ID) and Rex (TERM_PROGRAM=rex, REX_BLOCK)" if herdr else "neither"
            raise HandoffError(f"found {found}; pass --backend herdr or --backend rex")
        return "herdr" if herdr else "rex"

    def worktree_for(self, branch: str) -> Path:
        main = self.common_dir.parent if self.common_dir.name == ".git" else self.common_dir
        slug = re.sub(r"[^\w.-]+", "-", branch).strip("-") or "branch"
        return self.home / ".herdr" / "worktrees" / main.name / slug

    def handle_path(self, branch: str) -> Path:
        return self.common_dir / "handoff" / f"{branch}.json"


@dataclasses.dataclass(frozen=True)
class OpenCodeCoordinator:
    backend: Backend
    session_id: str
    kind: Literal["opencode"] = dataclasses.field(default="opencode", init=False)

    def to_json(self) -> dict[str, Any]:
        return {"backend": self.backend, "session_id": self.session_id}


@dataclasses.dataclass(frozen=True)
class AgyCoordinator:
    backend: Backend
    conversation_id: str
    kind: Literal["agy"] = dataclasses.field(default="agy", init=False)

    def to_json(self) -> dict[str, Any]:
        return {"backend": self.backend, "coordinator": "agy", "conversation_id": self.conversation_id}


type Coordinator = OpenCodeCoordinator | AgyCoordinator


@dataclasses.dataclass(frozen=True)
class HerdrPlacement:
    terminal: str
    space_id: str

    @property
    def backend(self) -> Literal["herdr"]:
        return "herdr"


@dataclasses.dataclass(frozen=True)
class RexPlacement:
    window_id: str
    block_id: str

    @property
    def backend(self) -> Literal["rex"]:
        return "rex"


type Placement = HerdrPlacement | RexPlacement


@dataclasses.dataclass(frozen=True)
class OpenCodeWorkerRef:
    session_id: str
    kind: Literal["opencode"] = dataclasses.field(default="opencode", init=False)

    def to_json(self) -> dict[str, Any]:
        return {"kind": self.kind, "session_id": self.session_id}


@dataclasses.dataclass(frozen=True)
class HandoffFiles:
    handle_path: Path

    @property
    def directory(self) -> Path:
        # Git refs cannot have a dot-prefixed component, so no branch handle can occupy this namespace.
        return self.handle_path.parent / ".workers" / self.handle_path.stem

    @property
    def receipt_path(self) -> Path:
        return self.directory / f"{self.handle_path.stem}.wait.json"


@dataclasses.dataclass(frozen=True)
class AgyWorkerRef:
    settings_path: Path
    state_path: Path
    statusline_path: Path
    messages_path: Path
    kind: Literal["agy"] = dataclasses.field(default="agy", init=False)

    @classmethod
    def for_handle(cls, path: Path) -> AgyWorkerRef:
        path = HandoffFiles(path).directory / path.name
        return cls(
            path.with_suffix(".agy-settings.json"),
            path.with_suffix(".agy-state.json"),
            path.with_suffix(".agy-statusline.sh"),
            path.with_name(f"{path.stem}-messages"),
        )

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> AgyWorkerRef:
        if data["kind"] != "agy":
            raise HandoffError("agy worker reference has a different worker kind")
        return cls(
            Path(data["settings_path"]),
            Path(data["state_path"]),
            Path(data["statusline_path"]),
            Path(data["messages_path"]),
        )

    def to_json(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "settings_path": str(self.settings_path),
            "state_path": str(self.state_path),
            "statusline_path": str(self.statusline_path),
            "messages_path": str(self.messages_path),
        }


type WorkerRef = OpenCodeWorkerRef | AgyWorkerRef


@dataclasses.dataclass(frozen=True)
class NativeWorker:
    coordinator: OpenCodeCoordinator
    worker: OpenCodeWorkerRef


@dataclasses.dataclass(frozen=True)
class ExternalWorker:
    coordinator: AgyCoordinator
    worker: WorkerRef


@dataclasses.dataclass(frozen=True)
class Handle:
    branch: str
    worktree: Path
    ownership: NativeWorker | ExternalWorker
    placement: Placement

    @property
    def worker(self) -> WorkerRef:
        return self.ownership.worker

    def to_json(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            "branch": self.branch,
            "worktree": str(self.worktree),
            self.placement.backend: dataclasses.asdict(self.placement),
        }
        match self.ownership:
            case NativeWorker(coordinator=coordinator, worker=worker):
                result.update(worker_session_id=worker.session_id, coordinator_session_id=coordinator.session_id)
            case ExternalWorker(coordinator=coordinator, worker=worker):
                result.update(
                    coordinator={"kind": "agy", "conversation_id": coordinator.conversation_id},
                    worker=worker.to_json(),
                )
        return result

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> Handle:
        placement: Placement = HerdrPlacement(**data["herdr"]) if "herdr" in data else RexPlacement(**data["rex"])
        if "worker_session_id" in data:
            ownership: NativeWorker | ExternalWorker = NativeWorker(
                OpenCodeCoordinator(placement.backend, data["coordinator_session_id"]),
                OpenCodeWorkerRef(data["worker_session_id"]),
            )
        else:
            coordinator = data["coordinator"]
            if coordinator["kind"] != "agy":
                raise HandoffError(f"unknown coordinator kind {coordinator['kind']!r}")
            ref = data["worker"]
            match ref["kind"]:
                case "opencode":
                    worker: WorkerRef = OpenCodeWorkerRef(ref["session_id"])
                case "agy":
                    worker = AgyWorkerRef.from_json(ref)
                case _:
                    raise HandoffError(f"unknown worker kind {ref['kind']!r}")
            ownership = ExternalWorker(AgyCoordinator(placement.backend, coordinator["conversation_id"]), worker)
        return cls(data["branch"], Path(data["worktree"]), ownership, placement)


@dataclasses.dataclass(frozen=True)
class PrHead:
    branch: str
    oid: str


@dataclasses.dataclass(frozen=True)
class OpenCodeModel:
    provider_id: str
    model_id: str
    variant: str | None
    kind: Literal["opencode"] = dataclasses.field(default="opencode", init=False)

    @classmethod
    def from_cli(cls, value: str) -> OpenCodeModel:
        match = re.fullmatch(r"([^/#]+)/([^#]+)(?:#([^#]+))?", value)
        if match is None:
            raise argparse.ArgumentTypeError("expected provider/model[#variant]")
        return cls(match[1], match[2], match[3])

    def missing_from(self, models: list[dict[str, Any]]) -> str | None:
        found = [m for m in models if m["providerID"] == self.provider_id and m["id"] == self.model_id]
        if not found:
            return f"OpenCode offers no model {self.provider_id}/{self.model_id}"
        variants = [variant["id"] for variant in found[0].get("variants") or []]
        if self.variant is not None and self.variant not in variants:
            return f"{self.provider_id}/{self.model_id} has no variant {self.variant}; it has {variants}"
        return None

    def to_ref(self) -> dict[str, str]:
        result = {"providerID": self.provider_id, "id": self.model_id}
        if self.variant is not None:
            result["variant"] = self.variant
        return result

    @override
    def __str__(self) -> str:
        variant = f"#{self.variant}" if self.variant is not None else ""
        return f"{self.provider_id}/{self.model_id}{variant}"


@dataclasses.dataclass(frozen=True)
class AgyModel:
    id: str
    kind: Literal["agy"] = dataclasses.field(default="agy", init=False)

    @classmethod
    def from_inventory(cls, requested: str, output: str) -> AgyModel:
        ids = [line.split()[0] for line in output.splitlines() if line.strip()]
        if requested not in ids:
            raise HandoffError(f"agy offers no model {requested}; use an exact ID from `agy models`")
        return cls(requested)


type WorkerModel = OpenCodeModel | AgyModel


@dataclasses.dataclass(frozen=True)
class SessionState:
    session_id: str
    title: str
    running: bool
    outcome: Outcome | None
    time: dict[str, Any]
    permissions: list[dict[str, Any]]
    forms: list[dict[str, Any]]
    inbox: list[str]

    @classmethod
    def from_api(
        cls,
        session: dict[str, Any],
        active: dict[str, Any],
        permissions: list[dict[str, Any]],
        forms: list[dict[str, Any]],
        inbox: list[dict[str, Any]],
    ) -> SessionState:
        outcome = session.get("outcome")
        if outcome not in (None, "succeeded", "failed", "interrupted"):
            raise HandoffError(f"OpenCode reported an unknown session outcome {outcome!r}")
        return cls(
            session["id"],
            session.get("title", ""),
            session["id"] in active,
            outcome,
            session["time"],
            permissions,
            forms,
            [message["id"] for message in inbox],
        )

    def request_ids(self) -> list[str]:
        return sorted(request["id"] for request in self.permissions + self.forms)

    def status(self) -> WorkerStatus:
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

    def completed_outcome_since(self, idle: int | float) -> Outcome | None:
        completed = self.time.get("idle", 0)
        if completed > idle and completed >= self.time.get("busy", 0):
            return self.outcome
        return None

    def pending_json(self) -> dict[str, Any]:
        return {
            "session_id": self.session_id,
            "title": self.title,
            "status": self.status(),
            "permissions": self.permissions,
            "forms": self.forms,
        }


@dataclasses.dataclass(frozen=True)
class WatchStep:
    keep: str
    message: str | None


@dataclasses.dataclass(frozen=True)
class OpenCodeSnapshot:
    worker: SessionState
    subagents: list[SessionState]
    kind: Literal["opencode"] = dataclasses.field(default="opencode", init=False)

    def status(self) -> WorkerStatus:
        if any(subagent.request_ids() for subagent in self.subagents):
            return "blocked"
        return self.worker.status()

    def quiescent(self) -> bool:
        if self.status() in ("running", "queued", "blocked"):
            return False
        idle = self.worker.time.get("idle", 0)
        return all(
            not child.running
            and not child.inbox
            and child.time.get("idle", 0) >= child.time.get("busy", 0)
            and idle >= child.time.get("idle", 0)
            for child in self.subagents
        )

    def watch_step(self, branch: str, previous: str | None) -> WatchStep:
        waiting = [session for session in (self.worker, *self.subagents) if session.request_ids()]
        if waiting:
            names = ", ".join(
                "the worker" if session is self.worker else f"its subagent {session.session_id} ({session.title})"
                for session in waiting
            )
            blocked = " ".join(["blocked", *(i for session in waiting for i in session.request_ids())])
            text = f"HANDOFF {branch} watch: {names} waits for an answer. `diagnose {branch}` shows what it asks."
            return WatchStep(blocked, text if previous != blocked else None)
        if self.worker.inbox and not self.worker.running:
            seen = " ".join(["queued", *self.worker.inbox])
            reported = " ".join(["queued-reported", *self.worker.inbox])
            if previous == seen:
                text = (
                    f"HANDOFF {branch} watch: the worker is queued: messages have waited in its inbox since the last "
                    "check and it is not running."
                )
                return WatchStep(reported, text)
            return WatchStep(reported if previous == reported else seen, None)
        return WatchStep("clear", None)

    def to_json(self) -> dict[str, Any]:
        state = self.worker
        return {
            "status": self.status(),
            "outcome": state.outcome,
            "time": state.time,
            "permissions": state.permissions,
            "forms": state.forms,
            "inbox": len(state.inbox),
            "subagents": [child.pending_json() for child in self.subagents],
            "export_command": f"opencode session export {state.session_id} --sanitize",
        }


@dataclasses.dataclass(frozen=True)
class AgySubagent:
    data: dict[str, Any]
    confirmation_pending: bool
    lifecycle: Literal["running", "completed", "unknown"]

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> AgySubagent:
        status = data.get("status")
        if status is None:
            lifecycle: Literal["running", "completed", "unknown"] = "unknown"
        elif status in ("running", "completed"):
            lifecycle = status
        else:
            raise HandoffError(f"agy subagent has an unknown status {status!r}")
        return cls(
            data, data.get("tool_confirmation_pending") is True or data.get("agent_state") == "reviewing", lifecycle
        )


@dataclasses.dataclass(frozen=True)
class AgyStatusSnapshot:
    agent_state: AgyState
    tool_confirmation_pending: bool
    pending_input_count: int
    task_count: int
    editor_mode: AgyEditorMode
    subagents: list[AgySubagent]

    @classmethod
    def from_json(cls, data: dict[str, Any], home: Path) -> AgyLiveSnapshot | AgyStartupSnapshot:
        state = data["agent_state"]
        if state not in ("idle", "working", "tool_use", "reviewing", "error", "initializing", "authenticating"):
            raise HandoffError(f"agy reported an unknown agent_state {state!r}")
        conversation_id = data["conversation_id"]
        if not isinstance(conversation_id, str) or "/" in conversation_id:
            raise HandoffError("agy state has an invalid conversation_id")
        raw_path = data.get("transcript_path")
        if raw_path is not None and not isinstance(raw_path, str):
            raise HandoffError("agy state transcript_path must be a string or null")
        if raw_path is None or raw_path == "":
            path = None
        elif raw_path.startswith("~/"):
            path = home / raw_path[2:]
        else:
            path = Path(raw_path)
        pending = data.get("tool_confirmation_pending", False)
        if not isinstance(pending, bool):
            raise HandoffError("agy state tool_confirmation_pending must be a boolean")
        pending_input_count = data.get("pending_input_count", 0)
        if not isinstance(pending_input_count, int) or isinstance(pending_input_count, bool) or pending_input_count < 0:
            raise HandoffError("agy state pending_input_count must be a nonnegative integer")
        task_count = data.get("task_count", 0)
        if not isinstance(task_count, int) or isinstance(task_count, bool) or task_count < 0:
            raise HandoffError("agy state task_count must be a nonnegative integer")
        if "vim" not in data:
            editor_mode: AgyEditorMode = "default"
        else:
            vim = data["vim"]
            if not isinstance(vim, dict) or vim.get("mode") not in ("NORMAL", "INSERT", "VISUAL", "VISUAL LINE"):
                raise HandoffError("agy state vim must contain a supported editor mode")
            editor_mode = vim["mode"]
        subagents = data.get("subagents", [])
        if not isinstance(subagents, list) or not all(isinstance(child, dict) for child in subagents):
            raise HandoffError("agy state subagents must be an array of objects")
        children = [AgySubagent.from_json(child) for child in subagents]
        if conversation_id == "":
            return AgyStartupSnapshot(state, pending, pending_input_count, task_count, editor_mode, children)
        return AgyLiveSnapshot(
            state, pending, pending_input_count, task_count, editor_mode, children, conversation_id, path
        )

    def background_pending(self) -> bool:
        return self.task_count > 0 or any(child.lifecycle != "completed" for child in self.subagents)

    def status(self) -> WorkerStatus:
        if (
            self.tool_confirmation_pending
            or self.agent_state == "reviewing"
            or any(child.confirmation_pending for child in self.subagents)
        ):
            return "blocked"
        match self.agent_state:
            case "idle":
                if self.background_pending():
                    return "running"
                return "queued" if self.pending_input_count else "idle"
            case "initializing" | "authenticating":
                return "booting"
            case "error":
                return "failed"
            case _:
                return "running"

    def to_json(self) -> dict[str, Any]:
        return {
            "status": self.status(),
            "agent_state": self.agent_state,
            "tool_confirmation_pending": self.tool_confirmation_pending,
            "pending_input_count": self.pending_input_count,
            "task_count": self.task_count,
            "editor_mode": self.editor_mode,
            "subagents": [child.data for child in self.subagents],
        }


@final
@dataclasses.dataclass(frozen=True)
class AgyLiveSnapshot(AgyStatusSnapshot):
    conversation_id: str
    transcript_path: Path | None
    kind: Literal["agy-live"] = dataclasses.field(default="agy-live", init=False)

    @override
    def to_json(self) -> dict[str, Any]:
        return {**super().to_json(), "conversation_id": self.conversation_id}


@final
@dataclasses.dataclass(frozen=True)
class AgyStartupSnapshot(AgyStatusSnapshot):
    kind: Literal["agy-startup"] = dataclasses.field(default="agy-startup", init=False)


@final
@dataclasses.dataclass(frozen=True)
class AgyBootingSnapshot:
    kind: Literal["agy-booting"] = dataclasses.field(default="agy-booting", init=False)

    def status(self) -> WorkerStatus:
        return "booting"

    def to_json(self) -> dict[str, Any]:
        return {"status": self.status()}


@final
@dataclasses.dataclass(frozen=True)
class AgyExitedSnapshot:
    exit_evidence: dict[str, Any]
    kind: Literal["agy-exited"] = dataclasses.field(default="agy-exited", init=False)

    def status(self) -> WorkerStatus:
        return "exited"

    def to_json(self) -> dict[str, Any]:
        return {"status": self.status(), "exit": self.exit_evidence}


type WorkerSnapshot = OpenCodeSnapshot | AgyLiveSnapshot | AgyStartupSnapshot | AgyBootingSnapshot | AgyExitedSnapshot


@dataclasses.dataclass(frozen=True)
class OpenCodeReceipt:
    message_id: str
    idle: int | float
    result_path: Path
    kind: Literal["opencode"] = dataclasses.field(default="opencode", init=False)

    def to_json(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "message_id": self.message_id,
            "idle": self.idle,
            "result_path": str(self.result_path),
        }

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> OpenCodeReceipt:
        return cls(data["message_id"], data["idle"], Path(data["result_path"]))


@dataclasses.dataclass(frozen=True)
class AgyMessage:
    path: Path
    id: UUID

    @property
    def stopping_path(self) -> Path:
        return self.path.with_name(f"{self.path.stem}.{self.id}.stopping.json")

    @property
    def activity_path(self) -> Path:
        return self.path.with_name(f"{self.path.stem}.{self.id}.active.json")

    @property
    def binding_path(self) -> Path:
        return self.path.with_name(f"{self.path.stem}.{self.id}.binding.json")

    @property
    def result_path(self) -> Path:
        return self.path.with_name(f"{self.path.stem}.{self.id}.result.json")

    def to_json(self) -> dict[str, Any]:
        return {"message_path": str(self.path), "handoff_message_id": str(self.id)}

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> AgyMessage:
        raw_id = data["handoff_message_id"]
        if not isinstance(raw_id, str):
            raise HandoffError("handoff message ID must be a UUID string")
        return cls(Path(data["message_path"]), UUID(raw_id))


@dataclasses.dataclass(frozen=True)
class AgyReceipt:
    conversation_id: str
    step_index: int
    message: AgyMessage
    kind: Literal["agy"] = dataclasses.field(default="agy", init=False)

    def matches_snapshot(self, snapshot: AgyStatusSnapshot) -> bool:
        return isinstance(snapshot, AgyLiveSnapshot) and self.conversation_id == snapshot.conversation_id

    def to_json(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "conversation_id": self.conversation_id,
            "step_index": self.step_index,
            **self.message.to_json(),
        }


@dataclasses.dataclass(frozen=True)
class AgyInitialReceipt:
    """The first submitted input starts the conversation; its identity is not known yet."""

    message: AgyMessage
    kind: Literal["agy-initial"] = dataclasses.field(default="agy-initial", init=False)

    def to_json(self) -> dict[str, Any]:
        return {"kind": self.kind, **self.message.to_json()}


@dataclasses.dataclass(frozen=True)
class AgyActiveReceipt:
    message: AgyMessage
    evidence: dict[str, Any]
    kind: Literal["agy-active"] = dataclasses.field(default="agy-active", init=False)

    def to_json(self) -> dict[str, Any]:
        return {"kind": self.kind, **self.message.to_json(), "evidence": self.evidence}

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> AgyActiveReceipt:
        return cls(AgyMessage.from_json(data), data["evidence"])


@dataclasses.dataclass(frozen=True)
class AgyStoppingReceipt:
    message: AgyMessage
    evidence: dict[str, Any]
    kind: Literal["agy-stopping"] = dataclasses.field(default="agy-stopping", init=False)

    def to_json(self) -> dict[str, Any]:
        return {"kind": self.kind, **self.message.to_json(), "evidence": self.evidence}

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> AgyStoppingReceipt:
        return cls(AgyMessage.from_json(data), data["evidence"])


type WaitReceipt = (
    OpenCodeReceipt
    | OpenCodeResolvedReceipt
    | AgyReceipt
    | AgyInitialReceipt
    | AgyActiveReceipt
    | AgyStoppingReceipt
    | AgyResolvedReceipt
)


@dataclasses.dataclass(frozen=True)
class AgyTranscript:
    path: Path
    watermark: int
    reports: list[tuple[int, str]]

    @classmethod
    def from_text(cls, path: Path, text: str) -> AgyTranscript:
        watermark = -1
        reports = []
        for line in text.splitlines():
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                # agy can still be appending the final JSONL row.
                if line == text.splitlines()[-1] and not text.endswith("\n"):
                    break
                raise HandoffError(f"invalid transcript JSON in {path}") from None
            if not isinstance(row, dict):
                raise HandoffError(f"transcript row is not an object in {path}")
            step = row.get("step_index")
            if not isinstance(step, int) or isinstance(step, bool):
                raise HandoffError(f"invalid step_index in {path}")
            watermark = max(watermark, step)
            if (
                row.get("source") == "MODEL"
                and row.get("type") == "PLANNER_RESPONSE"
                and row.get("status") == "DONE"
                and row.get("content")
                and not row.get("tool_calls")
            ):
                content = row["content"]
                if not isinstance(content, str):
                    raise HandoffError(f"invalid planner content in {path}")
                reports.append((step, content))
        return cls(path, watermark, reports)

    def report_after(self, watermark: int) -> str | None:
        return next((content for step, content in reversed(self.reports) if step > watermark), None)


@dataclasses.dataclass(frozen=True)
class CompletedWait[R: WorkerRef]:
    worker: R
    report: str | None
    evidence: dict[str, Any]
    kind: Literal["completed"] = dataclasses.field(default="completed", init=False)

    def to_json(self) -> dict[str, Any]:
        return {"kind": self.kind, "worker": self.worker.to_json(), "report": self.report, **self.evidence}


@dataclasses.dataclass(frozen=True)
class BlockedWait[R: WorkerRef]:
    worker: R
    evidence: dict[str, Any]
    kind: Literal["blocked"] = dataclasses.field(default="blocked", init=False)

    def to_json(self) -> dict[str, Any]:
        return {"kind": self.kind, "worker": self.worker.to_json(), **self.evidence}


@dataclasses.dataclass(frozen=True)
class FailedWait[R: WorkerRef]:
    worker: R
    error: str
    evidence: dict[str, Any]
    kind: Literal["failed"] = dataclasses.field(default="failed", init=False)

    def to_json(self) -> dict[str, Any]:
        return {"kind": self.kind, "worker": self.worker.to_json(), "error": self.error, **self.evidence}


@dataclasses.dataclass(frozen=True)
class ExitedWait[R: WorkerRef]:
    worker: R
    evidence: dict[str, Any]
    kind: Literal["exited"] = dataclasses.field(default="exited", init=False)

    def to_json(self) -> dict[str, Any]:
        return {"kind": self.kind, "worker": self.worker.to_json(), **self.evidence}


type WaitResult[R: WorkerRef] = CompletedWait[R] | BlockedWait[R] | FailedWait[R] | ExitedWait[R]
type OpenCodeTerminalResult = (
    CompletedWait[OpenCodeWorkerRef] | FailedWait[OpenCodeWorkerRef] | ExitedWait[OpenCodeWorkerRef]
)
type AgyTerminalResult = CompletedWait[AgyWorkerRef] | FailedWait[AgyWorkerRef] | ExitedWait[AgyWorkerRef]


@dataclasses.dataclass(frozen=True)
class OpenCodeResolvedReceipt:
    turn: OpenCodeReceipt
    result: OpenCodeTerminalResult
    kind: Literal["opencode-resolved"] = dataclasses.field(default="opencode-resolved", init=False)

    def to_json(self) -> dict[str, Any]:
        return {"kind": self.kind, "turn": self.turn.to_json(), "result": self.result.to_json()}

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> OpenCodeResolvedReceipt:
        turn = OpenCodeReceipt.from_json(data["turn"])
        result = data["result"]
        if result["worker"]["kind"] != "opencode":
            raise HandoffError("resolved OpenCode receipt has a different worker kind")
        worker = OpenCodeWorkerRef(result["worker"]["session_id"])
        evidence = {key: value for key, value in result.items() if key not in ("kind", "worker", "report", "error")}
        match result["kind"]:
            case "completed":
                terminal: OpenCodeTerminalResult = CompletedWait(worker, result["report"], evidence)
            case "failed":
                terminal = FailedWait(worker, result["error"], evidence)
            case "exited":
                terminal = ExitedWait(worker, evidence)
            case _:
                raise HandoffError("an unresolved OpenCode result cannot settle a receipt")
        return cls(turn, terminal)


@dataclasses.dataclass(frozen=True)
class AgyResolvedReceipt:
    turn: AgyReceipt | AgyInitialReceipt
    result: AgyTerminalResult
    kind: Literal["agy-resolved"] = dataclasses.field(default="agy-resolved", init=False)

    def to_json(self) -> dict[str, Any]:
        return {"kind": self.kind, "turn": self.turn.to_json(), "result": self.result.to_json()}

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> AgyResolvedReceipt:
        turn = data["turn"]
        match turn["kind"]:
            case "agy":
                pending: AgyReceipt | AgyInitialReceipt = AgyReceipt(
                    turn["conversation_id"], turn["step_index"], AgyMessage.from_json(turn)
                )
            case "agy-initial":
                pending = AgyInitialReceipt(AgyMessage.from_json(turn))
            case _:
                raise HandoffError("resolved agy receipt has an invalid pending turn")
        result = data["result"]
        worker = AgyWorkerRef.from_json(result["worker"])
        evidence = {key: value for key, value in result.items() if key not in ("kind", "worker", "report", "error")}
        match result["kind"]:
            case "completed":
                terminal: AgyTerminalResult = CompletedWait(worker, result["report"], evidence)
            case "failed":
                terminal = FailedWait(worker, result["error"], evidence)
            case "exited":
                terminal = ExitedWait(worker, evidence)
            case _:
                raise HandoffError("an unresolved agy result cannot settle a receipt")
        return cls(pending, terminal)


@dataclasses.dataclass(frozen=True)
class CopiedNotes:
    copied: list[Path]
    identical: list[Path]
    renamed: dict[Path, Path]
