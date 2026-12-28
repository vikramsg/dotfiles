"""Worker launch, observation, and turn lifecycle."""

import json
import re
import shlex
from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Literal, override
from uuid import UUID, uuid4

from pydantic import BaseModel, Field, JsonValue, StrictBool, StrictInt, TypeAdapter, ValidationError

from apps import Pane
from models import (
    AgyHandle,
    BranchName,
    ExternalOpenCodeHandle,
    FrozenModel,
    HandoffError,
    NativeOpenCodeHandle,
    atomic_write,
)
from services import Commands, ModelId, OfferedModel, OpenCode, Request, Session, SessionNotFoundError, WireModel


@dataclass(frozen=True)
class Timing:
    pause: Callable[[float], None]
    now: Callable[[], float]


class Reply(FrozenModel):
    decision: Literal["once", "reject", "submit", "cancel"]
    message: str | None
    answer: dict[str, JsonValue] = Field(default_factory=dict)


class Completed(FrozenModel):
    kind: Literal["completed"] = "completed"
    report: str | None


class Failed(FrozenModel):
    kind: Literal["failed"] = "failed"
    error: str


class Exited(FrozenModel):
    kind: Literal["exited"] = "exited"


type Terminal = Annotated[Completed | Failed | Exited, Field(discriminator="kind")]


class OpenCodeInput(FrozenModel):
    message_id: str
    idle: int | float

    def fields(self) -> dict[str, JsonValue]:
        """Identify the submitted input in public wait results."""
        return {"message_id": self.message_id}


class Conversation(FrozenModel):
    id: str
    watermark: int


class AgyInput(FrozenModel):
    message_id: UUID
    message_path: Path
    conversation: Conversation | None

    def fields(self) -> dict[str, JsonValue]:
        """Identify the agy brief independently of its conversation."""
        return {"message_path": str(self.message_path), "handoff_message_id": str(self.message_id)}


type Input = OpenCodeInput | AgyInput


class Submitted[T: Input](FrozenModel):
    input: T


class Pending[T: Input](Submitted[T]):
    phase: Literal["pending"] = "pending"


class Observed[T: Input](Submitted[T]):
    phase: Literal["observed"] = "observed"


class Stopping[T: Input](Submitted[T]):
    phase: Literal["stopping"] = "stopping"


class Resolved[T: Input](Submitted[T]):
    phase: Literal["resolved"] = "resolved"
    result: Terminal
    evidence: dict[str, JsonValue]


type Turn[T: Input] = Annotated[Pending[T] | Observed[T] | Stopping[T] | Resolved[T], Field(discriminator="phase")]


@dataclass(frozen=True)
class TurnStore[T: Input]:
    path: Path
    adapter: TypeAdapter[Turn[T]]

    def read(self) -> Turn[T] | None:
        """Read the current turn, if any."""
        try:
            return self.adapter.validate_json(self.path.read_bytes())
        except FileNotFoundError:
            return None
        except ValidationError as error:
            raise HandoffError.from_validation(f"turn {self.path}", error) from error

    def start(self, turn: Pending[T]) -> None:
        """Replace a finished turn in the prepared state directory."""
        atomic_write(self.path, turn.model_dump_json())

    def advance(self, expected: Turn[T], next_turn: Turn[T]) -> Turn[T] | None:
        """Apply an atomic update only while the observed phase is still current."""
        current = self.read()
        if current == expected:
            try:
                atomic_write(self.path, next_turn.model_dump_json())
            except FileNotFoundError:
                return None
            return next_turn
        return current


@dataclass(frozen=True)
class Worker(ABC):
    pane: Pane
    timing: Timing

    def diagnostic(self) -> dict[str, object]:
        """Add terminal evidence and the last 40 nonblank screen lines."""
        return {
            **self.snapshot_fields(),
            **self.pane.diagnostic_fields(),
            "screen": [line for line in self.pane.capture().splitlines() if line.strip()][-40:],
        }

    @abstractmethod
    def snapshot_fields(self) -> dict[str, object]:
        """Read the worker's diagnostic fields."""

    def unwatch(self) -> list[str]:
        """External workers have no OpenCode watch."""
        return []

    def cleanup(self) -> dict[str, object]:
        """OpenCode has no additional local worker files."""
        return {}


@dataclass(frozen=True)
class SessionState:
    session: Session
    running: bool
    permissions: list[Request]
    forms: list[Request]
    inbox: list[str]

    @property
    def status(self) -> str:
        """Prefer actionable requests over execution and queue status."""
        if self.permissions or self.forms:
            return "blocked"
        if self.running:
            return "running"
        if self.inbox:
            return "queued"
        return "idle" if self.session.outcome in (None, "succeeded") else self.session.outcome

    def fields(self) -> dict[str, JsonValue]:
        """Expose the pending requests and state of this session."""
        return {
            "session_id": self.session.id,
            "title": self.session.title,
            "status": self.status,
            "permissions": [p.model_dump(mode="json") for p in self.permissions],
            "forms": [f.model_dump(mode="json") for f in self.forms],
        }


@dataclass(frozen=True)
class OpenCodeSnapshot:
    worker: SessionState
    children: list[SessionState]

    @property
    def status(self) -> str:
        """A child's pending request also blocks the handoff."""
        return "blocked" if any(child.status == "blocked" for child in self.children) else self.worker.status

    def quiescent(self) -> bool:
        """An idle worker can still be waiting on a child's completion."""
        return self.status not in ("running", "queued", "blocked") and all(
            not child.running
            and not child.inbox
            and child.session.time.busy <= child.session.time.idle <= self.worker.session.time.idle
            for child in self.children
        )

    def fields(self) -> dict[str, JsonValue]:
        """Project snapshot fields used by diagnose and wait."""
        session = self.worker.session
        fields = self.worker.fields()
        return {
            "status": self.status,
            "outcome": session.outcome,
            "time": session.time.model_dump(exclude_unset=True),
            "permissions": fields["permissions"],
            "forms": fields["forms"],
            "inbox": len(self.worker.inbox),
            "subagents": [child.fields() for child in self.children],
            "export_command": f"opencode session export {session.id} --sanitize",
        }


@dataclass(frozen=True)
class OpenCodeWorker(Worker):
    api: OpenCode
    session: str

    def _state(self, session: str, active: set[str]) -> SessionState:
        return SessionState(
            self.api.session(session),
            session in active,
            self.api.requests(session, "permission"),
            self.api.requests(session, "form"),
            self.api.inbox(session),
        )

    def _descendants(self) -> list[str]:
        found: list[str] = []
        level = [self.session]
        while level:
            level = [child for parent in level for child in self.api.children(parent)]
            found = level + found
        return found

    def snapshot(self) -> OpenCodeSnapshot:
        """Skip children removed between listing and reading."""
        active = self.api.active()
        children = []
        for child in self.api.children(self.session):
            try:
                children.append(self._state(child, active))
            except SessionNotFoundError:
                continue
        return OpenCodeSnapshot(self._state(self.session, active), children)

    @override
    def snapshot_fields(self) -> dict[str, object]:
        """Project the live session independently of its pane."""
        return dict(self.snapshot().fields())

    def answer(self, request: str, reply: Reply) -> dict[str, object]:
        """Answer only a pending request in this worker's session tree."""
        for session in [self.session, *self._descendants()]:
            try:
                permissions = self.api.requests(session, "permission")
                forms = self.api.requests(session, "form")
            except SessionNotFoundError:
                continue
            if any(item.id == request for item in permissions):
                kind: Literal["permission", "form"] = "permission"
                if reply.decision not in ("once", "reject"):
                    raise HandoffError(f"{request} is a permission request; reply once or reject")
            elif any(item.id == request for item in forms):
                kind = "form"
                if reply.decision not in ("submit", "cancel"):
                    raise HandoffError(f"{request} is a form; reply submit or cancel")
            else:
                continue
            self.api.reply(session, request, kind, reply.decision, reply.message, reply.answer)
            return {"session_id": session, "request_id": request, "kind": kind, "reply": reply.decision}
        raise HandoffError(f"no pending request {request} in the worker or its subagents")

    def interrupt(self) -> list[str]:
        """Stop descendants deepest first, then the parent they may have woken."""
        stopped = []
        for session in [*self._descendants(), self.session]:
            if self.api.interrupt(session):
                stopped.append(session)
            self.api.wait_idle(session)
        return stopped

    def keep(self, checkout: Path) -> dict[str, object]:
        """Preserve the session outside the worktree being removed."""
        self.api.move(self.session, checkout)
        return {"session_kept": self.session, "session_directory": str(checkout)}


@dataclass(frozen=True)
class Watches:
    api: OpenCode
    handle: Path

    def ids(self) -> list[str]:
        """Find watches even when another checkout owns the coordinator session."""
        return [item.id for item in self.api.automations() if item.name == f"handoff watch {self.handle}"]

    def delete(self) -> list[str]:
        """Delete matching watches and their notification watermark."""
        watches = self.ids()
        for watch in watches:
            self.api.unwatch(watch)
        self.handle.with_suffix(".watch-status").unlink(missing_ok=True)
        return watches


@dataclass(frozen=True)
class NativeOpenCode(OpenCodeWorker):
    coordinator: str
    watches: Watches

    def send(self, text: str) -> dict[str, object]:
        """Steer the child; OpenCode reports the result natively."""
        return {"message_id": self.api.steer(self.session, text)}

    def stop(self) -> bool:
        """Interrupt and instruct the child to remain idle."""
        stopped = self.api.interrupt(self.session)
        self.api.steer(self.session, "Stop working on this task now and stay idle until you get a new message.")
        return stopped

    @override
    def unwatch(self) -> list[str]:
        """Remove the coordinator's watch for this worker."""
        return self.watches.delete()

    def watch(self, checkout: Path, cli: Path, branch: BranchName) -> dict[str, object]:
        """Install one recurring notification for this handoff."""
        existing = self.watches.ids()
        command = f"cd {shlex.quote(str(checkout))} && " + shlex.join(
            ["uv", "run", "--no-project", "--script", str(cli), "notify", branch]
        )
        return {
            "automation_id": existing[0]
            if existing
            else self.api.watch(self.coordinator, f"handoff watch {self.watches.handle}", command)
        }

    def notify(self, branch: BranchName) -> dict[str, object]:
        """Report changed blockers or input queued across consecutive checks."""
        snapshot = self.snapshot()
        path = self.watches.handle.with_suffix(".watch-status")
        previous = path.read_text().rstrip("\n") if path.exists() else ""
        waiting = [state for state in (snapshot.worker, *snapshot.children) if state.status == "blocked"]
        text, next_state = None, "clear"
        if waiting:
            names = ", ".join(
                "the worker" if state is snapshot.worker else f"its subagent {state.session.id} ({state.session.title})"
                for state in waiting
            )
            ids = [item.id for state in waiting for item in sorted(state.permissions + state.forms, key=lambda r: r.id)]
            next_state = " ".join(["blocked", *ids])
            if next_state != previous:
                text = f"{names} waits for an answer. `diagnose {branch}` shows what it asks."
        elif snapshot.worker.inbox and not snapshot.worker.running:
            next_state = " ".join(["queued", *snapshot.worker.inbox])
            if previous == next_state:
                text = (
                    "the worker is queued: messages have waited in its inbox since the last "
                    "check and it is not running."
                )
            if previous in (next_state, f"reported {next_state}"):
                next_state = f"reported {next_state}"
        if text is not None:
            self.api.steer(self.coordinator, f"HANDOFF {branch} watch: {text}")
        if next_state != previous:
            atomic_write(path, next_state)
        return {"status": snapshot.status, "reported": text is not None}


def _outcome[T: Input](
    store: TurnStore[T],
    turn: Turn[T] | None,
    result: Terminal,
    evidence: dict[str, JsonValue],
) -> dict[str, object]:
    if turn is None:
        return {**result.model_dump(), **evidence}
    finished = Resolved[T](input=turn.input, result=result, evidence=evidence)
    current = store.advance(turn, finished)
    if isinstance(current, Resolved) and current.input.message_id == turn.input.message_id:
        return {**current.result.model_dump(), **current.evidence, **current.input.fields()}
    if current is None and isinstance(result, Exited):
        return {**result.model_dump(), **evidence, **turn.input.fields()}
    return _changed(turn) if current is None or current.input.message_id != turn.input.message_id else {}


def _changed[T: Input](turn: Turn[T]) -> dict[str, object]:
    return {
        "kind": "failed",
        "error": "handoff turn was replaced before wait recorded its result",
        **turn.input.fields(),
    }


def _block[T: Input](turn: Turn[T] | None, evidence: dict[str, JsonValue]) -> dict[str, object]:
    return {"kind": "blocked", **evidence, **(turn.input.fields() if turn else {})}


def _failed[T: Input](
    turn: Turn[T] | None, error: str, evidence: dict[str, JsonValue] | None = None
) -> dict[str, object]:
    return {"kind": "failed", "error": error, **(evidence or {}), **(turn.input.fields() if turn else {})}


def _wait[T: Input](
    store: TurnStore[T], timing: Timing, observe: Callable[[Turn[T] | None], dict[str, object]]
) -> dict[str, object]:
    turn = store.read()
    while True:
        current = store.read() if turn else None
        if turn:
            if current is None:
                return {"kind": "exited", **turn.input.fields()}
            if turn.input.message_id != current.input.message_id:
                return _changed(turn)
        if isinstance(current, Resolved):
            return {**current.result.model_dump(), **current.evidence, **current.input.fields()}
        try:
            if result := observe(current):
                return result
        except HandoffError as error:
            return _failed(turn, str(error))
        timing.pause(1)


@dataclass(frozen=True)
class ExternalOpenCode(OpenCodeWorker):
    turns: TurnStore[OpenCodeInput]

    def _completed(self, snapshot: OpenCodeSnapshot, turn: Turn[OpenCodeInput] | None) -> Terminal | None:
        session = snapshot.worker.session
        if not snapshot.quiescent() or (
            turn is not None
            and (
                session.outcome is None or session.time.idle <= turn.input.idle or session.time.idle < session.time.busy
            )
        ):
            return None
        if snapshot.status in ("failed", "interrupted"):
            return Failed(error=f"OpenCode turn {snapshot.status}")
        message = self.api.latest(self.session)
        return Completed(
            report=message.text if message and message.completed and message.finish != "tool-calls" else None
        )

    def _observe(self, turn: Turn[OpenCodeInput] | None) -> dict[str, object]:
        try:
            snapshot = self.snapshot()
            if snapshot.status == "blocked":
                return _block(turn, snapshot.fields())
            if terminal := self._completed(snapshot, turn):
                return _outcome(self.turns, turn, terminal, snapshot.fields())
        except SessionNotFoundError as error:
            return _outcome(self.turns, turn, Exited(), {"error": str(error)})
        return {}

    def send(self, text: str) -> dict[str, object]:
        """Submit a turn only after its predecessor has settled."""
        previous = self.turns.read()
        if previous is not None and not isinstance(previous, Resolved):
            raise HandoffError("previous OpenCode handoff turn is pending; run wait or stop before sending")
        idle = self.api.session(self.session).time.idle
        self.turns.path.parent.mkdir(parents=True, exist_ok=True)
        message = self.api.steer(self.session, text)
        try:
            self.turns.start(Pending[OpenCodeInput](input=OpenCodeInput(message_id=message, idle=idle)))
        except OSError as error:
            raise HandoffError(
                f"OpenCode accepted message {message}, but its turn could not be recorded: {error}"
            ) from error
        return {"message_id": message}

    def wait(self) -> dict[str, object]:
        """Wait for the submitted turn or inspect a worker with no submission."""
        return {
            "worker": {"kind": "opencode", "session_id": self.session},
            **_wait(self.turns, self.timing, self._observe),
        }

    @override
    def interrupt(self) -> list[str]:
        """Cancel queued delivery and settle interruption only after confirmation."""
        turn = self.turns.read()
        if turn is None or isinstance(turn, Resolved):
            return super().interrupt()
        snapshot = self.snapshot()
        if completed := self._completed(snapshot, turn):
            _outcome(self.turns, turn, completed, snapshot.fields())
            return super().interrupt()
        cancelled = turn.input.message_id in snapshot.worker.inbox
        self.api.cancel(self.session, turn.input.message_id)
        stopped = super().interrupt()
        if self.session not in stopped:
            snapshot = self.snapshot()
            if completed := self._completed(snapshot, turn):
                _outcome(self.turns, turn, completed, snapshot.fields())
                return stopped
            if not cancelled:
                raise HandoffError("OpenCode handoff turn is still pending; wait for its result or active state")
        _outcome(self.turns, turn, Failed(error="OpenCode turn interrupted by stop"), {"status": "interrupted"})
        return stopped

    def stop(self) -> bool:
        """Leave the session and report whether it interrupted execution."""
        return bool(self.interrupt())

    @override
    def cleanup(self) -> dict[str, object]:
        """Discard the turn record after the worker is removed."""
        self.turns.path.unlink(missing_ok=True)
        return {}


class Vim(BaseModel):
    mode: Literal["NORMAL", "INSERT", "VISUAL", "VISUAL LINE"]


class AgyChild(WireModel):
    status: Literal["running", "completed"] | None = None
    tool_confirmation_pending: StrictBool = False
    agent_state: str | None = None


class AgyStatus(BaseModel):
    agent_state: Literal["idle", "working", "tool_use", "reviewing", "error", "initializing", "authenticating"]
    conversation_id: str = Field(pattern=r"^[^/]*$")
    transcript_path: str | None = None
    tool_confirmation_pending: StrictBool = False
    pending_input_count: Annotated[StrictInt, Field(ge=0)] = 0
    task_count: Annotated[StrictInt, Field(ge=0)] = 0
    vim: Vim | None = None
    subagents: list[AgyChild] = Field(default_factory=list)

    @property
    def background(self) -> bool:
        """Missing child status is not evidence of completion."""
        return self.task_count > 0 or any(child.status != "completed" for child in self.subagents)

    @property
    def editor(self) -> str:
        """Default editor is the only mode that accepts automated input."""
        return self.vim.mode if self.vim else "default"

    @property
    def status(self) -> str:
        """Prioritize confirmations over execution and queued input."""
        if (
            self.tool_confirmation_pending
            or self.agent_state == "reviewing"
            or any(child.tool_confirmation_pending or child.agent_state == "reviewing" for child in self.subagents)
        ):
            return "blocked"
        match self.agent_state:
            case "idle":
                return "running" if self.background else "queued" if self.pending_input_count else "idle"
            case "error":
                return "failed"
            case "initializing" | "authenticating":
                return "booting"
            case _:
                return "running"

    def fields(self) -> dict[str, JsonValue]:
        """Preserve raw child fields and omit unavailable conversation identity."""
        fields: dict[str, JsonValue] = {
            "agent_state": self.agent_state,
            "tool_confirmation_pending": self.tool_confirmation_pending,
            "pending_input_count": self.pending_input_count,
            "task_count": self.task_count,
            "subagents": [child.model_dump(exclude_unset=True) for child in self.subagents],
            "editor_mode": self.editor,
            "status": self.status,
        }
        if self.conversation_id:
            fields["conversation_id"] = self.conversation_id
        return fields


class TranscriptRow(BaseModel):
    step_index: StrictInt
    source: str | None = None
    type: str | None = None
    status: str | None = None
    content: JsonValue = None
    tool_calls: JsonValue = None

    def report(self) -> str | None:
        """Return only finished planner text, never tool-call prose."""
        if (
            (self.source, self.type, self.status) != ("MODEL", "PLANNER_RESPONSE", "DONE")
            or bool(self.tool_calls)
            or not bool(self.content)
        ):
            return None
        if not isinstance(self.content, str):
            raise HandoffError("invalid agy planner content")
        return self.content


@dataclass(frozen=True)
class AgyFiles:
    directory: Path

    @property
    def state(self) -> Path:
        """Statusline mirror read by diagnostics."""
        return self.directory / "agy-state.json"

    @property
    def settings(self) -> Path:
        """Per-worker trusted workspace overlay."""
        return self.directory / "agy-settings.json"

    @property
    def script(self) -> Path:
        """Statusline command installed for this worker."""
        return self.directory / "agy-statusline.sh"

    @property
    def messages(self) -> Path:
        """Briefs referenced by the worker's submitted input."""
        return self.directory / "messages"

    def fields(self) -> dict[str, JsonValue]:
        """Project agy file paths for open and wait."""
        return {
            "settings_path": str(self.settings),
            "state_path": str(self.state),
            "statusline_path": str(self.script),
            "messages_path": str(self.messages),
        }


@dataclass(frozen=True)
class AgyBooting:
    status: Literal["booting"] = "booting"

    def fields(self) -> dict[str, JsonValue]:
        """Report a live pane with no statusline snapshot yet."""
        return {"status": self.status}


@dataclass(frozen=True)
class AgyExited:
    evidence: dict[str, JsonValue]
    status: Literal["exited"] = "exited"

    def fields(self) -> dict[str, JsonValue]:
        """Report the pane's exit evidence."""
        return {"status": self.status, "exit": self.evidence}


@dataclass(frozen=True)
class AgyWorker(Worker):
    home: Path
    files: AgyFiles
    turns: TurnStore[AgyInput]

    def _snapshot(self) -> AgyStatus | AgyBooting | AgyExited:
        pane = self.pane.process_state()
        if not pane.live:
            return AgyExited(pane.evidence)
        try:
            return AgyStatus.model_validate_json(self.files.state.read_bytes())
        except FileNotFoundError:
            return AgyBooting()
        except ValidationError as error:
            raise HandoffError.from_validation(f"agy state {self.files.state}", error) from error

    def _transcript(self, state: AgyStatus) -> tuple[Path | None, list[TranscriptRow]]:
        if not state.conversation_id:
            return None, []
        raw = state.transcript_path or ""
        path = (self.home / raw[2:] if raw.startswith("~/") else Path(raw)) if raw else None
        if path is None or not path.is_file():
            path = (
                self.home
                / ".gemini/antigravity-cli/brain"
                / state.conversation_id
                / ".system_generated/logs/transcript.jsonl"
            )
        if not path.is_file():
            return None, []
        text = path.read_text()
        lines = text.splitlines()
        rows = []
        for count, line in enumerate(lines, 1):
            if not line.strip():
                continue
            try:
                rows.append(TranscriptRow.model_validate_json(line))
            except ValidationError as error:
                if count == len(lines) and not text.endswith("\n") and error.errors()[0]["type"] == "json_invalid":
                    break
                raise HandoffError.from_validation(f"transcript {path}", error) from error
        return path, rows

    def _settle(self, turn: Turn[AgyInput] | None, state: AgyStatus) -> dict[str, object]:
        path, rows = self._transcript(state)
        bound = turn.input.conversation if turn else None
        watermark = bound.watermark if bound else -1
        report = next(
            (report for row in reversed(rows) if row.step_index > watermark and (report := row.report()) is not None),
            None,
        )
        if turn is None or isinstance(turn, Observed) or report is not None:
            return _outcome(
                self.turns,
                turn,
                Completed(report=report),
                {
                    **state.fields(),
                    **({"transcript_path": str(path) if path else None} if state.conversation_id else {}),
                },
            )
        return {}

    def _bind(self, turn: Turn[AgyInput] | None, state: AgyStatus) -> Turn[AgyInput] | None:
        if turn is None or isinstance(turn, Resolved):
            return turn
        if bound := turn.input.conversation:
            if bound.id != state.conversation_id:
                raise HandoffError("agy conversation changed since send; inspect its pane")
        elif state.conversation_id:
            bound_input = turn.input.model_copy(
                update={"conversation": Conversation(id=state.conversation_id, watermark=-1)}
            )
            current = self.turns.advance(turn, turn.model_copy(update={"input": bound_input}))
            if current and current.input.message_id == turn.input.message_id:
                if current.input.conversation and current.input.conversation.id != state.conversation_id:
                    raise HandoffError("agy conversation changed since send; inspect its pane")
                return current
            raise HandoffError("agy handoff turn was replaced")
        return turn

    def _observe(self, turn: Turn[AgyInput] | None) -> dict[str, object]:
        state = self._snapshot()
        if isinstance(state, AgyExited):
            return _outcome(self.turns, turn, Exited(), state.fields())
        if isinstance(state, AgyBooting):
            return {}
        try:
            turn = self._bind(turn, state)
        except HandoffError as error:
            return _failed(turn, str(error), state.fields())
        if isinstance(turn, Resolved):
            return {**turn.result.model_dump(), **turn.evidence, **turn.input.fields()}
        status = state.status
        if isinstance(turn, Pending) and status in ("running", "blocked"):
            self.turns.advance(turn, Observed[AgyInput](input=turn.input))
        if status == "blocked":
            return _block(turn, state.fields())
        if status == "failed":
            return _outcome(self.turns, turn, Failed(error="agy agent_state is error"), state.fields())
        if status == "idle" and not isinstance(turn, Stopping):
            return self._settle(turn, state)
        return {}

    def _ready(self, first: bool) -> AgyStatus:
        deadline = self.timing.now() + 15
        while True:
            state = self._snapshot()
            status = state.status
            if isinstance(state, AgyStatus) and status == "idle":
                if state.editor != "default":
                    raise HandoffError(f"agy Vim mode is {state.editor}; select the default editor in /settings")
                return state
            if not first or status in ("failed", "blocked", "exited"):
                raise HandoffError(f"agy is {status}; delivery requires idle with no queued input")
            if self.timing.now() >= deadline:
                raise HandoffError("agy did not become idle within 15 seconds; no input sent")
            self.timing.pause(1)

    def send(self, text: str) -> dict[str, object]:
        """Save the brief and reserve its turn before entering input."""
        self.files.messages.mkdir(parents=True, exist_ok=True)
        number = 1
        while (path := self.files.messages / f"msg-{number}.md").exists():
            number += 1
        with path.open("x") as stream:
            stream.write(text)
        try:
            previous = self.turns.read()
            if previous is not None and not isinstance(previous, Resolved):
                raise HandoffError("previous agy handoff turn is pending; run wait or confirm interruption with stop")
            state = self._ready(previous is None)
            _, rows = self._transcript(state)
            bound = Conversation(id=state.conversation_id, watermark=max((r.step_index for r in rows), default=-1))
            brief = AgyInput(
                message_id=uuid4(), message_path=path, conversation=bound if state.conversation_id else None
            )
            self.turns.start(Pending[AgyInput](input=brief))
            self.pane.send_line(f"Read and follow {path}")
        except HandoffError as error:
            raise HandoffError(f"{error}; kept message {path}") from error
        return {**brief.fields(), **({"conversation_id": bound.id} if brief.conversation else {})}

    @override
    def snapshot_fields(self) -> dict[str, object]:
        """Read the latest state and planner report without changing the turn."""
        state = self._snapshot()
        fields = state.fields()
        if not isinstance(state, AgyStatus):
            return dict(fields)
        if state.conversation_id:
            path, rows = self._transcript(state)
            fields.update(
                transcript_path=str(path) if path else None,
                report=next((report for row in reversed(rows) if (report := row.report()) is not None), None),
            )
        return dict(fields)

    def wait(self) -> dict[str, object]:
        """Observe the current submitted turn, preserving its message identity."""
        return {"worker": {"kind": "agy", **self.files.fields()}, **_wait(self.turns, self.timing, self._observe)}

    def interrupt(self) -> list[str]:
        """Interrupt only a known conversation with no queued or background work."""
        turn = self.turns.read()
        if isinstance(turn, Resolved):
            turn = None
        stopped = []
        while True:
            state = self._snapshot()
            if isinstance(state, AgyExited):
                _outcome(self.turns, turn, Exited(), state.fields())
                return stopped
            if isinstance(state, AgyBooting):
                if turn:
                    raise HandoffError("agy handoff turn is still pending")
                return stopped
            turn = self._bind(turn, state)
            if state.background:
                raise HandoffError("agy has running or unverified subagents/background tasks; stop them in its pane")
            if state.pending_input_count:
                raise HandoffError(f"agy has {state.pending_input_count} queued input(s); clear them in its pane")
            status = state.status
            if status not in ("running", "blocked"):
                if turn is None or isinstance(turn, Resolved):
                    return stopped
                if status == "failed":
                    _outcome(self.turns, turn, Failed(error="agy agent_state is error"), state.fields())
                    return stopped
                if status == "idle" and isinstance(turn, Stopping):
                    _outcome(self.turns, turn, Failed(error="agy turn interrupted by stop"), state.fields())
                    return stopped
                if status == "idle" and self._settle(turn, state):
                    return stopped
                raise HandoffError("agy handoff turn is still pending; wait for its result or active state")
            if stopped:
                self.timing.pause(1)
                continue
            if state.editor != "default":
                raise HandoffError(
                    "agy Vim mode prevents verified interruption; select the default editor in /settings"
                )
            previous = turn
            if turn and not isinstance(turn, (Stopping, Resolved)):
                claimed = Stopping[AgyInput](input=turn.input)
                turn = self.turns.advance(turn, claimed)
                if turn != claimed:
                    raise HandoffError("agy handoff turn changed while stopping; inspect its pane")
            try:
                self.pane.interrupt_pane()
            except HandoffError:
                if turn and previous and turn != previous:
                    self.turns.advance(turn, previous)
                raise
            stopped.append(state.conversation_id or str(self.files.state))

    def stop(self) -> bool:
        """Keep the pane after confirmed interruption."""
        return bool(self.interrupt())

    def keep(self, checkout: Path) -> dict[str, object]:
        """Agy has no service session to relocate."""
        return {}

    @override
    def cleanup(self) -> dict[str, object]:
        """Remove agy settings, screen mirror and briefs owned by the handoff."""
        self.turns.path.unlink(missing_ok=True)
        removed = []
        for path in (self.files.settings, self.files.state, self.files.script):
            if path.exists():
                path.unlink()
                removed.append(str(path))
        if self.files.messages.is_dir():
            for brief in self.files.messages.iterdir():
                brief.unlink()
            self.files.messages.rmdir()
            removed.append(str(self.files.messages))
        return {"deleted_worker_files": removed}


def _missing_model(model: ModelId, offered: list[OfferedModel]) -> str | None:
    match = next((item for item in offered if (item.provider_id, item.id) == (model.provider_id, model.id)), None)
    if match is None:
        return f"OpenCode offers no model {model.provider_id}/{model.id}"
    variants = [variant.id for variant in match.variants or []]
    if model.variant is not None and model.variant not in variants:
        return f"{model.provider_id}/{model.id} has no variant {model.variant}; it has {variants}"
    return None


def checked_model(api: OpenCode, value: str | None) -> ModelId | None:
    """Resolve a model and variant against the service inventory before launch."""
    if value is None:
        return None
    match = re.fullmatch(r"([^/#]+)/([^#]+)(?:#([^#]+))?", value)
    if match is None:
        raise HandoffError("expected provider/model[#variant]")
    model = ModelId(providerID=match[1], id=match[2], variant=match[3])
    # A model inventory read has been observed to omit a provider.
    if _missing_model(model, api.models()) is not None and (missing := _missing_model(model, api.models())) is not None:
        raise HandoffError(missing)
    return model


type OpenPane = Callable[[Path, str, list[str]], Pane]


@dataclass(frozen=True)
class OpenCodeSpec:
    api: OpenCode
    coordinator: str
    model: ModelId | None

    def _start(self, tree: Path, title: str, parent: dict[str, JsonValue], created: list[str]) -> str:
        session = self.api.create({"title": title, **parent})
        created.append(f"OpenCode session {session}")
        self.api.move(session, tree)
        if self.model is not None:
            self.api.select(session, self.model)
        return session


@dataclass(frozen=True)
class NativeSpec(OpenCodeSpec):
    def launch(
        self, open_pane: OpenPane, branch: BranchName, tree: Path, title: str, created: list[str]
    ) -> tuple[NativeOpenCodeHandle, dict[str, object]]:
        """Launch a native child and attach mini to it."""
        session = self._start(tree, title, {"parentID": self.coordinator}, created)
        argv = ["opencode-native", "mini", "--session", session]
        if model := self.model:
            variant = f"#{model.variant}" if model.variant is not None else ""
            argv.extend(["--model", f"{model.provider_id}/{model.id}{variant}"])
        pane = open_pane(tree, branch, argv)
        fields = {"worker_session_id": session, "coordinator_session_id": self.coordinator}
        return NativeOpenCodeHandle(
            branch=branch,
            worktree=tree,
            placement=pane.placement,
            worker_session_id=session,
            coordinator_session_id=self.coordinator,
        ), fields


@dataclass(frozen=True)
class ExternalSpec(OpenCodeSpec):
    def launch(
        self, open_pane: OpenPane, branch: BranchName, tree: Path, title: str, created: list[str]
    ) -> tuple[ExternalOpenCodeHandle, dict[str, object]]:
        """Launch a top-level session and attach the full TUI."""
        session = self._start(tree, title, {}, created)
        pane = open_pane(tree, branch, ["opencode-native", "--session", session])
        return ExternalOpenCodeHandle(
            branch=branch,
            worktree=tree,
            placement=pane.placement,
            worker_session_id=session,
            coordinator_conversation_id=self.coordinator,
        ), {
            "worker_session_id": session,
            "coordinator": "agy",
            "coordinator_conversation_id": self.coordinator,
            "worker": "opencode",
        }


class StatusLine(BaseModel):
    enabled: StrictBool = True
    command: str | None = None


class AgySettings(BaseModel):
    status_line: StatusLine | None = Field(default=None, alias="statusLine")


@dataclass(frozen=True)
class AgySpec:
    coordinator: str
    model: str | None
    files: AgyFiles
    delegate: str | None

    @classmethod
    def resolve(cls, commands: Commands, home: Path, coordinator: str, model: str | None, files: AgyFiles) -> AgySpec:
        """Validate agy availability, model ID and optional statusline delegate."""
        commands.executable("agy")
        if model is not None and model not in [
            line.split()[0] for line in commands.run(["agy", "models"]).splitlines() if line.strip()
        ]:
            raise HandoffError(f"agy offers no model {model}; use an exact ID from `agy models`")
        path = home / ".gemini/antigravity-cli/settings.json"
        try:
            settings = AgySettings.model_validate_json(path.read_bytes())
            line = settings.status_line
        except FileNotFoundError:
            line = None
        except ValidationError as error:
            raise HandoffError.from_validation(f"agy settings {path}", error) from error
        return cls(coordinator, model, files, (line.command or None) if line and line.enabled else None)

    def launch(
        self, open_pane: OpenPane, branch: BranchName, tree: Path, title: str, created: list[str]
    ) -> tuple[AgyHandle, dict[str, object]]:
        """Install the statusline mirror and launch agy in its own pane."""
        files = self.files
        files.directory.mkdir(parents=True, exist_ok=True)
        payload = shlex.quote(str(files.state) + ".XXXXXX")
        script = (
            "#!/bin/sh\nset -eu\n"
            f"payload=$(mktemp {payload})\n"
            'trap \'rm -f "$payload" "$payload.publish"\' 0\n'
            "trap 'exit 1' HUP INT TERM\n"
            'cat > "$payload"\ncp "$payload" "$payload.publish"\n'
            f'mv -f "$payload.publish" {shlex.quote(str(files.state))}\n'
        )
        if self.delegate is not None:
            script += f'cat "$payload" | /bin/sh -c {shlex.quote(self.delegate)} || :\n'
        files.script.write_text(script)
        files.script.chmod(0o700)
        created.append(f"agy statusline {files.script}")
        files.settings.write_text(
            json.dumps(
                {
                    "trustedWorkspaces": [str(tree)],
                    "statusLine": {
                        "type": "command",
                        "enabled": True,
                        "command": shlex.quote(str(files.script)),
                        "stack_with_default": self.delegate is None,
                    },
                }
            )
        )
        created.append(f"agy settings {files.settings}")
        argv = [
            "agy",
            *(["--model", self.model] if self.model is not None else []),
            "--mode",
            "auto",
            "--settings",
            str(files.settings),
        ]
        pane = open_pane(tree, branch, argv)
        return AgyHandle(
            branch=branch, worktree=tree, placement=pane.placement, coordinator_conversation_id=self.coordinator
        ), {
            "coordinator": "agy",
            "coordinator_conversation_id": self.coordinator,
            "worker": "agy",
            **files.fields(),
        }


type WorkerSpec = NativeSpec | ExternalSpec | AgySpec
type BoundWorker = NativeOpenCode | ExternalOpenCode | AgyWorker
