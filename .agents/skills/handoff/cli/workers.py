"""OpenCode service workers and interactive agy workers."""

import json
import os
import shlex
from collections.abc import Callable
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any, Literal, Protocol
from uuid import uuid4

from pydantic import ConfigDict, Field

from apps import AppRuntime
from models import (
    AgyActiveReceipt,
    AgyBootingSnapshot,
    AgyExitedSnapshot,
    AgyInitialReceipt,
    AgyLiveSnapshot,
    AgyMessage,
    AgyModel,
    AgyReceipt,
    AgyResolvedReceipt,
    AgyStartupSnapshot,
    AgyStatusSnapshot,
    AgyStoppingReceipt,
    AgyTerminalResult,
    AgyTranscript,
    AgyWorkerRef,
    BlockedWait,
    CompletedWait,
    ExitedPane,
    ExitedWait,
    FailedWait,
    FormCancel,
    FormSubmit,
    FrozenModel,
    HandoffError,
    OpenCodeModel,
    OpenCodeReceipt,
    OpenCodeResolvedReceipt,
    OpenCodeSessionTarget,
    OpenCodeSnapshot,
    OpenCodeTerminalResult,
    OpenCodeWorkerRef,
    PermissionOnce,
    PermissionReject,
    RequestReply,
    SessionNotFoundError,
    SessionState,
    WaitReceipt,
    WaitResult,
    WorkerRef,
    WorkerSnapshot,
)
from services import Agy, OpenCode


class WaitTiming(FrozenModel):
    """Seconds between observations and the initial-boot deadline; no ordinary-turn timeout."""

    pause: Callable[[float], None]
    now: Callable[[], float]
    interval: float = 1
    boot_seconds: float = 15


class PreparedWorker(FrozenModel):
    ref: WorkerRef
    argv: list[str]


class WorkerRuntime(Protocol):
    @property
    def ref(self) -> WorkerRef: ...
    def send(self, text: str, receipt_path: Path | None) -> dict[str, Any]: ...
    def snapshot(self) -> WorkerSnapshot: ...
    def diagnose(self) -> dict[str, Any]: ...
    def stop(self, receipt_path: Path | None = None) -> dict[str, Any]: ...
    def interrupt(self, receipt_path: Path | None = None) -> list[str]: ...
    def wait(self, receipt_path: Path) -> WaitResult[OpenCodeWorkerRef] | WaitResult[AgyWorkerRef]: ...
    def relocate(self, directory: Path) -> dict[str, Any]: ...
    def cleanup(self, receipt_path: Path | None = None) -> dict[str, Any]: ...


class OpenCodeLaunch(FrozenModel):
    model_config = ConfigDict(frozen=True, extra="forbid", arbitrary_types_allowed=True)

    opencode: OpenCode
    target: OpenCodeSessionTarget
    model: OpenCodeModel | None

    @classmethod
    def validated(cls, opencode: OpenCode, target: OpenCodeSessionTarget, raw_model: str | None) -> OpenCodeLaunch:
        model = OpenCodeModel.from_cli(raw_model) if raw_model is not None else None
        if model is not None:
            missing = model.missing_from(opencode.models())
            # One observed response omitted a provider; retain the existing second inventory read.
            if missing is not None:
                missing = model.missing_from(opencode.models())
            if missing is not None:
                raise HandoffError(missing)
        return cls(opencode=opencode, target=target, model=model)

    def prepare(self, worktree: Path, title: str, handle_path: Path, created: list[str]) -> PreparedWorker:
        ref = OpenCodeWorkerRef(session_id=self.opencode.create_session(self.target.creation_payload(title)))
        created.append(f"OpenCode session {ref.session_id}")
        self.opencode.move_session(ref.session_id, worktree)
        if self.model is not None:
            self.opencode.select_model(ref.session_id, self.model.to_ref())
        return PreparedWorker(ref=ref, argv=self.target.attach_argv(ref.session_id, self.model))


class AgyLaunch(FrozenModel):
    model: AgyModel | None
    delegate: str | None

    @classmethod
    def validated(cls, agy: Agy, home: Path, raw_model: str | None) -> AgyLaunch:
        agy.require_installed()
        model = AgyModel.from_inventory(raw_model, agy.models()) if raw_model is not None else None
        global_path = home / ".gemini" / "antigravity-cli" / "settings.json"
        delegate = None
        if global_path.exists():
            try:
                settings = json.loads(global_path.read_text())
            except (OSError, ValueError) as error:
                raise HandoffError(f"cannot read agy settings {global_path}: {error}") from error
            if not isinstance(settings, dict):
                raise HandoffError(f"agy settings {global_path} must be an object")
            statusline = settings.get("statusLine") or {}
            if isinstance(statusline, dict) and statusline.get("enabled", True) is True and statusline.get("command"):
                delegate = statusline["command"]
                if not isinstance(delegate, str):
                    raise HandoffError(f"agy statusline command in {global_path} must be a string")
        return cls(model=model, delegate=delegate)

    def prepare(self, worktree: Path, title: str, handle_path: Path, created: list[str]) -> PreparedWorker:
        ref = AgyWorkerRef.for_handle(handle_path)
        ref.settings_path.parent.mkdir(parents=True, exist_ok=True)
        state = shlex.quote(str(ref.state_path))
        # Same-directory rename gives readers a complete payload. A separate copy survives overlapping redraws.
        script = (
            "#!/bin/sh\n"
            "set -eu\n"
            f"payload=$(mktemp {shlex.quote(str(ref.state_path) + '.XXXXXX')})\n"
            'trap \'rm -f "$payload" "$payload.publish"\' 0\n'
            "trap 'exit 1' HUP INT TERM\n"
            'cat > "$payload"\n'
            'cp "$payload" "$payload.publish"\n'
            f'mv -f "$payload.publish" {state}\n'
        )
        if self.delegate is not None:
            # Rendering is optional; its nonzero exit must not disable successful state publication.
            script += f'cat "$payload" | /bin/sh -c {shlex.quote(self.delegate)} || :\n'
        ref.statusline_path.write_text(script)
        ref.statusline_path.chmod(0o700)
        created.append(f"agy statusline {ref.statusline_path}")
        overlay = {
            "trustedWorkspaces": [str(worktree)],
            # The overlay replaces the global statusLine object. Without a delegate the mirror prints nothing,
            # so stacking keeps agy's built-in row; a delegate's output replaces that row as it does globally.
            "statusLine": {
                "type": "command",
                "enabled": True,
                "command": shlex.quote(str(ref.statusline_path)),
                "stack_with_default": self.delegate is None,
            },
        }
        ref.settings_path.write_text(json.dumps(overlay, indent=2) + "\n")
        created.append(f"agy settings {ref.settings_path}")
        argv = ["agy"]
        if self.model is not None:
            argv.extend(["--model", self.model.id])
        argv.extend(["--mode", "auto", "--settings", str(ref.settings_path)])
        return PreparedWorker(ref=ref, argv=argv)


type WorkerLaunch = OpenCodeLaunch | AgyLaunch


class OpenCodeWorker(FrozenModel):
    model_config = ConfigDict(frozen=True, extra="forbid", arbitrary_types_allowed=True)

    opencode: OpenCode
    ref: OpenCodeWorkerRef
    timing: WaitTiming

    def state(self, session_id: str, active: dict[str, Any]) -> SessionState:
        return SessionState.from_api(
            self.opencode.session(session_id),
            active,
            self.opencode.permissions(session_id),
            self.opencode.forms(session_id),
            self.opencode.inbox(session_id),
        )

    def snapshot(self) -> OpenCodeSnapshot:
        active = self.opencode.active()
        subagents = []
        for child in self.opencode.children(self.ref.session_id):
            try:
                subagents.append(self.state(child["id"], active))
            except SessionNotFoundError:
                # Deleted between the child list and its read.
                continue
        return OpenCodeSnapshot(worker=self.state(self.ref.session_id, active), subagents=subagents)

    def report(self) -> str | None:
        for message in self.opencode.latest_assistant_message(self.ref.session_id):
            if message["time"].get("completed") is not None and message.get("finish") != "tool-calls":
                parts: list[str] = []
                for part in message["content"]:
                    if part["type"] == "text":
                        text = part["text"]
                        if not isinstance(text, str):
                            raise HandoffError("OpenCode assistant text is not a string")
                        parts.append(text)
                return "\n".join(parts)
        return None

    def send(self, text: str, receipt_path: Path | None) -> dict[str, Any]:
        if receipt_path is None:
            return {"message_id": self.opencode.steer(self.ref.session_id, text)}
        previous = self.current_receipt(receipt_path)
        if isinstance(previous, OpenCodeReceipt):
            raise HandoffError("previous OpenCode handoff turn is pending; run wait or stop before sending")
        before = self.snapshot().worker
        results = receipt_path.with_suffix(".results")
        results.mkdir(parents=True, exist_ok=True)
        message_id = self.opencode.steer(self.ref.session_id, text)
        write_receipt(
            receipt_path,
            OpenCodeReceipt(
                message_id=message_id, idle=before.time.get("idle", 0), result_path=results / f"{uuid4()}.json"
            ),
        )
        return {"message_id": message_id}

    def diagnose(self) -> dict[str, Any]:
        return self.snapshot().to_json()

    def stop(self, receipt_path: Path | None = None) -> dict[str, Any]:
        if receipt_path is not None:
            return {"interrupted": bool(self.interrupt(receipt_path))}
        interrupted = self.opencode.interrupt(self.ref.session_id)
        self.opencode.steer(
            self.ref.session_id, "Stop working on this task now and stay idle until you get a new message."
        )
        return {"interrupted": interrupted}

    def descendants(self) -> list[str]:
        """Subagents at every depth, deepest first.

        Interrupting them in this order stops each one after the subagents whose cancellation reports can wake it, so
        an idle subagent is listed too.
        """
        found: list[str] = []
        level = [self.ref.session_id]
        while level:
            level = [str(child["id"]) for parent in level for child in self.opencode.children(parent)]
            found = level + found
        return found

    def answer(self, request_id: str, reply: RequestReply) -> dict[str, Any]:
        """Reply to a pending request of the worker or a subagent at any depth.

        Only these sessions are searched, so a request of any other session is refused, never answered.
        """
        for session_id in [self.ref.session_id, *self.descendants()]:
            found = {"session_id": session_id, "request_id": request_id}
            try:
                permissions, forms = self.opencode.permissions(session_id), self.opencode.forms(session_id)
            except SessionNotFoundError:
                # Deleted between the descendant list and its read.
                continue
            if any(request["id"] == request_id for request in permissions):
                if not isinstance(reply, PermissionOnce | PermissionReject):
                    raise HandoffError(f"{request_id} is a permission request; reply once or reject")
                self.opencode.reply_permission(session_id, request_id, reply)
                return {**found, "kind": "permission", "reply": reply.decision}
            if any(request["id"] == request_id for request in forms):
                match reply:
                    case PermissionOnce() | PermissionReject():
                        raise HandoffError(f"{request_id} is a form; reply submit or cancel")
                    case FormSubmit(answer=answer):
                        self.opencode.reply_form(session_id, request_id, answer)
                        return {**found, "kind": "form", "reply": "submit"}
                    case FormCancel(message=message):
                        self.opencode.cancel_form(session_id, request_id, message)
                        return {**found, "kind": "form", "reply": "cancel"}
        raise HandoffError(f"no pending request {request_id} in the worker or its subagents")

    def interrupt(self, receipt_path: Path | None = None) -> list[str]:
        """Stop subagents at every depth before their cancellation reports can wake the stopped worker.

        `remove` keeps the sessions, so a subagent left running would go on working after the worktree is gone.
        """
        receipt = self.current_receipt(receipt_path)
        turn = receipt if isinstance(receipt, OpenCodeReceipt) else None
        snapshot = self.snapshot()
        cancelled = False
        if turn is not None:
            completed = self.completed_result(snapshot, turn)
            if completed is not None:
                self.resolve(turn, completed)
                turn = None
            else:
                cancelled = turn.message_id in snapshot.worker.inbox
                self.opencode.cancel_input(self.ref.session_id, turn.message_id)
        interrupted = []
        for session_id in [*self.descendants(), self.ref.session_id]:
            if self.opencode.interrupt(session_id):
                interrupted.append(session_id)
            self.opencode.wait_until_idle(session_id)
        if turn is not None:
            completed = self.completed_result(self.snapshot(), turn) if self.ref.session_id not in interrupted else None
            if completed is not None:
                self.resolve(turn, completed)
            elif self.ref.session_id in interrupted or cancelled:
                self.resolve(
                    turn,
                    FailedWait(
                        worker=self.ref, error="OpenCode turn interrupted by stop", evidence={"status": "interrupted"}
                    ),
                )
            else:
                raise HandoffError("OpenCode handoff turn is still pending; wait for its result or active state")
        return interrupted

    def completed_result(
        self, snapshot: OpenCodeSnapshot, turn: OpenCodeReceipt | None
    ) -> OpenCodeTerminalResult | None:
        status = snapshot.status()
        if not snapshot.quiescent():
            return None
        outcome = snapshot.worker.completed_outcome_since(turn.idle) if turn else snapshot.worker.outcome
        if turn is not None and outcome is None:
            return None
        evidence = snapshot.to_json()
        if status in ("failed", "interrupted"):
            return FailedWait(worker=self.ref, error=f"OpenCode turn {status}", evidence=evidence)
        return CompletedWait(worker=self.ref, report=self.report(), evidence=evidence)

    def current_receipt(self, path: Path | None) -> OpenCodeReceipt | OpenCodeResolvedReceipt | None:
        receipt = read_receipt(path) if path is not None else None
        match receipt:
            case OpenCodeReceipt():
                return self.result_for(receipt) or receipt
            case OpenCodeResolvedReceipt() | None:
                return receipt
            case _:
                raise HandoffError("receipt does not match the OpenCode worker")

    def result_for(self, turn: OpenCodeReceipt) -> OpenCodeResolvedReceipt | None:
        result = read_receipt(turn.result_path)
        if result is None:
            return None
        if not isinstance(result, OpenCodeResolvedReceipt) or result.turn != turn:
            raise HandoffError(f"result does not match the submitted OpenCode input {turn.message_id}")
        return result

    def resolve(self, turn: OpenCodeReceipt | None, result: OpenCodeTerminalResult) -> OpenCodeTerminalResult:
        if turn is not None:
            result = result.model_copy(update={"evidence": {**result.evidence, "message_id": turn.message_id}})
            try:
                write_receipt(turn.result_path, OpenCodeResolvedReceipt(turn=turn, result=result), publication="create")
            except FileExistsError:
                existing = self.result_for(turn)
                if existing is None:
                    raise HandoffError(f"resolved result disappeared for {turn.message_id}") from None
                return existing.result
            except FileNotFoundError:
                if turn.result_path.parent.exists():
                    raise
        return result

    def wait(self, receipt_path: Path) -> WaitResult[OpenCodeWorkerRef]:
        receipt = self.current_receipt(receipt_path)
        if isinstance(receipt, OpenCodeResolvedReceipt):
            return receipt.result
        while True:
            try:
                if receipt is not None:
                    resolved = self.result_for(receipt)
                    if resolved is not None:
                        return resolved.result
                snapshot = self.snapshot()
                status = snapshot.status()
                evidence = {**snapshot.to_json(), **({"message_id": receipt.message_id} if receipt else {})}
                if status == "blocked":
                    if receipt is not None:
                        resolved = self.result_for(receipt)
                        if resolved is not None:
                            return resolved.result
                    return BlockedWait(worker=self.ref, evidence=evidence)
                completed = self.completed_result(snapshot, receipt)
                if completed is not None:
                    return self.resolve(receipt, completed)
            except SessionNotFoundError as error:
                return self.resolve(receipt, ExitedWait(worker=self.ref, evidence={"error": str(error)}))
            except HandoffError as error:
                return FailedWait(
                    worker=self.ref, error=str(error), evidence={"message_id": receipt.message_id} if receipt else {}
                )
            self.timing.pause(self.timing.interval)

    def relocate(self, directory: Path) -> dict[str, Any]:
        """Keep the session in `directory` so it outlives the worktree; subagents still in the worktree follow it."""
        self.opencode.move_session(self.ref.session_id, directory)
        return {"session_kept": self.ref.session_id, "session_directory": str(directory)}

    def cleanup(self, receipt_path: Path | None = None) -> dict[str, Any]:
        if receipt_path is not None:
            results = receipt_path.with_suffix(".results")
            if results.exists():
                for path in results.iterdir():
                    path.unlink()
                results.rmdir()
        return {}


class AgyWorker(FrozenModel):
    model_config = ConfigDict(frozen=True, extra="forbid", arbitrary_types_allowed=True)

    ref: AgyWorkerRef
    home: Path
    app: AppRuntime = Field(exclude=True)
    timing: WaitTiming

    def snapshot(self) -> AgyBootingSnapshot | AgyStartupSnapshot | AgyLiveSnapshot | AgyExitedSnapshot:
        pane = self.app.process_state()
        if isinstance(pane, ExitedPane):
            return AgyExitedSnapshot(exit_evidence=pane.evidence)
        if not self.ref.state_path.exists():
            return AgyBootingSnapshot()
        try:
            data = json.loads(self.ref.state_path.read_text())
            return AgyStatusSnapshot.from_json(data, self.home)
        except FileNotFoundError:
            return AgyBootingSnapshot()
        except (KeyError, TypeError, ValueError) as error:
            raise HandoffError(f"invalid agy state {self.ref.state_path}: {error}") from error

    def transcript(self, snapshot: AgyLiveSnapshot) -> AgyTranscript | None:
        fallback = (
            self.home
            / ".gemini"
            / "antigravity-cli"
            / "brain"
            / snapshot.conversation_id
            / ".system_generated"
            / "logs"
            / "transcript.jsonl"
        )
        path = snapshot.transcript_path
        if path is None or not path.is_file():
            path = fallback
        if not path.is_file():
            return None
        return AgyTranscript.from_text(path, path.read_text())

    def ready(self) -> AgyLiveSnapshot | AgyStartupSnapshot:
        deadline = self.timing.now() + self.timing.boot_seconds
        while True:
            snapshot = self.snapshot()
            match snapshot:
                case AgyStatusSnapshot() if snapshot.status() == "idle":
                    return snapshot
                case AgyExitedSnapshot():
                    raise HandoffError(f"agy exited before input: {snapshot.exit_evidence}")
                case AgyStatusSnapshot() if snapshot.status() in ("blocked", "failed"):
                    raise HandoffError(f"agy is {snapshot.status()}; inspect its pane before sending")
            if self.timing.now() >= deadline:
                raise HandoffError(
                    f"agy did not become idle within {self.timing.boot_seconds:g} seconds; no input sent"
                )
            self.timing.pause(self.timing.interval)

    def send(self, text: str, receipt_path: Path | None) -> dict[str, Any]:
        if receipt_path is None:
            raise HandoffError("agy delivery needs a turn receipt")
        self.ref.messages_path.mkdir(parents=True, exist_ok=True)
        number = 1
        while (self.ref.messages_path / f"msg-{number}.md").exists():
            number += 1
        path = self.ref.messages_path / f"msg-{number}.md"
        with path.open("x") as message:
            message.write(text)
        try:
            previous = self.current_receipt(receipt_path)
            if previous is not None and not isinstance(previous, AgyResolvedReceipt):
                raise HandoffError("previous agy handoff turn is pending; run wait or confirm interruption with stop")
            if previous is None:
                snapshot = self.ready()
            else:
                state = self.snapshot()
                if not isinstance(state, AgyStatusSnapshot) or state.status() != "idle":
                    raise HandoffError(
                        f"agy is {state.status()}; delivery requires idle with no queued input; "
                        "wait for its turn to end or stop it before sending"
                    )
                snapshot = state
            if snapshot.editor_mode != "default":
                raise HandoffError(
                    f"agy Vim mode is {snapshot.editor_mode}; use /settings to select the default editor before sending"
                )
            match snapshot:
                case AgyLiveSnapshot():
                    transcript = self.transcript(snapshot)
                    receipt: AgyReceipt | AgyInitialReceipt = AgyReceipt(
                        conversation_id=snapshot.conversation_id,
                        step_index=transcript.watermark if transcript else -1,
                        message=AgyMessage(path=path, id=uuid4()),
                    )
                case AgyStartupSnapshot():
                    receipt = AgyInitialReceipt(message=AgyMessage(path=path, id=uuid4()))
            # Reserve this turn before input: a failed send can have typed text or an unconfirmed Enter.
            write_receipt(receipt_path, receipt)
            self.app.send_line(f"Read and follow {path}")
        except HandoffError as error:
            raise HandoffError(f"{error}; kept message {path}") from error
        result = receipt.message.to_json()
        if isinstance(snapshot, AgyLiveSnapshot):
            result["conversation_id"] = snapshot.conversation_id
        return result

    def diagnose(self) -> dict[str, Any]:
        snapshot = self.snapshot()
        result = snapshot.to_json()
        if isinstance(snapshot, AgyLiveSnapshot):
            transcript = self.transcript(snapshot)
            result["transcript_path"] = str(transcript.path) if transcript else None
            result["report"] = transcript.report_after(-1) if transcript else None
        return result

    def current_receipt(self, path: Path | None) -> AgyReceipt | AgyInitialReceipt | AgyResolvedReceipt | None:
        receipt = read_receipt(path) if path is not None else None
        if isinstance(receipt, AgyInitialReceipt):
            receipt = self.initial_binding(receipt) or receipt
        match receipt:
            case AgyReceipt() | AgyInitialReceipt():
                return self.result_for(receipt) or receipt
            case AgyResolvedReceipt() | None:
                return receipt
            case _:
                raise HandoffError("receipt does not match the agy worker")

    def initial_binding(self, turn: AgyInitialReceipt) -> AgyReceipt | None:
        binding = read_receipt(turn.message.binding_path)
        if binding is None:
            return None
        if not isinstance(binding, AgyReceipt) or binding.message != turn.message:
            raise HandoffError(f"conversation binding does not match the submitted message {turn.message.path}")
        return binding

    def bind(self, turn: AgyInitialReceipt, snapshot: AgyLiveSnapshot) -> AgyReceipt:
        binding = self.initial_binding(turn)
        if binding is not None:
            return binding
        binding = AgyReceipt(conversation_id=snapshot.conversation_id, step_index=-1, message=turn.message)
        try:
            write_receipt(turn.message.binding_path, binding, publication="create")
        except FileExistsError:
            existing = self.initial_binding(turn)
            if existing is None:
                raise HandoffError(f"conversation binding disappeared for {turn.message.path}") from None
            return existing
        return binding

    def activity_for(self, turn: AgyReceipt | AgyInitialReceipt) -> AgyActiveReceipt | None:
        activity = read_receipt(turn.message.activity_path)
        if activity is None:
            return None
        if not isinstance(activity, AgyActiveReceipt) or activity.message != turn.message:
            raise HandoffError(f"activity does not match the submitted message {turn.message.path}")
        return activity

    def observe_activity(self, turn: AgyReceipt | AgyInitialReceipt | None, evidence: dict[str, Any]) -> None:
        if turn is not None and self.activity_for(turn) is None:
            try:
                write_receipt(
                    turn.message.activity_path,
                    AgyActiveReceipt(message=turn.message, evidence=evidence),
                    publication="create",
                )
            except FileExistsError:
                self.activity_for(turn)

    def stopping_for(self, turn: AgyReceipt | AgyInitialReceipt) -> AgyStoppingReceipt | None:
        stopping = read_receipt(turn.message.stopping_path)
        if stopping is None:
            return None
        if not isinstance(stopping, AgyStoppingReceipt) or stopping.message != turn.message:
            raise HandoffError(f"stop request does not match the submitted message {turn.message.path}")
        return stopping

    def begin_stop(self, turn: AgyReceipt | AgyInitialReceipt | None, evidence: dict[str, Any]) -> Path | None:
        if turn is not None:
            try:
                write_receipt(
                    turn.message.stopping_path,
                    AgyStoppingReceipt(message=turn.message, evidence=evidence),
                    publication="create",
                )
                return turn.message.stopping_path
            except FileExistsError:
                self.stopping_for(turn)
        return None

    def result_for(self, turn: AgyReceipt | AgyInitialReceipt) -> AgyResolvedReceipt | None:
        result = read_receipt(turn.message.result_path)
        if result is None:
            return None
        if not isinstance(result, AgyResolvedReceipt) or result.turn.message != turn.message:
            raise HandoffError(f"result does not match the submitted message {turn.message.path}")
        return result

    def resolve(self, turn: AgyReceipt | AgyInitialReceipt | None, result: AgyTerminalResult) -> AgyTerminalResult:
        if turn is not None:
            result = result.model_copy(update={"evidence": {**result.evidence, **turn.message.to_json()}})
            try:
                write_receipt(
                    turn.message.result_path, AgyResolvedReceipt(turn=turn, result=result), publication="create"
                )
            except FileExistsError:
                existing = self.result_for(turn)
                if existing is None:
                    raise HandoffError(f"resolved result disappeared for {turn.message.path}") from None
                return existing.result
            except FileNotFoundError:
                # remove can delete these owned files before an already-running wait observes process exit.
                if turn.message.result_path.parent.exists():
                    raise
        return result

    def complete(
        self, turn: AgyReceipt | AgyInitialReceipt | None, report: str | None, evidence: dict[str, Any]
    ) -> AgyTerminalResult | None:
        """Return None while stop owns completion, leaving block/exit observation to the outer wait."""
        if turn is not None and self.stopping_for(turn) is not None:
            existing = self.result_for(turn)
            return existing.result if existing is not None else None
        return self.resolve(turn, CompletedWait(worker=self.ref, report=report, evidence=evidence))

    def interrupt(self, receipt_path: Path | None = None) -> list[str]:
        receipt = self.current_receipt(receipt_path)
        turn = receipt if isinstance(receipt, AgyReceipt | AgyInitialReceipt) else None
        state = self.snapshot()
        interrupted = []
        while isinstance(state, AgyStatusSnapshot):
            if isinstance(turn, AgyInitialReceipt) and isinstance(state, AgyLiveSnapshot):
                turn = self.bind(turn, state)
            if isinstance(turn, AgyReceipt) and not turn.matches_snapshot(state):
                raise HandoffError("agy conversation changed since send; inspect its pane before stop or remove")
            if state.background_pending():
                raise HandoffError(
                    "agy has running or unverified subagents/background tasks; "
                    "stop them in its pane before stop or remove"
                )
            if state.pending_input_count:
                raise HandoffError(
                    f"agy has {state.pending_input_count} queued input(s); clear them in its pane before stop or remove"
                )
            if state.status() not in ("running", "blocked"):
                if turn is not None:
                    if state.status() == "idle" and (interrupted or self.stopping_for(turn) is not None):
                        self.resolve(
                            turn,
                            FailedWait(worker=self.ref, error="agy turn interrupted by stop", evidence=state.to_json()),
                        )
                    elif state.status() == "failed":
                        self.resolve(
                            turn,
                            FailedWait(worker=self.ref, error="agy agent_state is error", evidence=state.to_json()),
                        )
                    elif isinstance(state, AgyLiveSnapshot) and state.status() == "idle":
                        transcript = self.transcript(state)
                        watermark = turn.step_index if isinstance(turn, AgyReceipt) else -1
                        report = transcript.report_after(watermark) if transcript else None
                        if report is None and self.activity_for(turn) is None:
                            raise HandoffError("agy handoff turn is still pending; wait for its result or active state")
                        self.resolve(turn, CompletedWait(worker=self.ref, report=report, evidence=state.to_json()))
                    elif state.status() == "idle" and self.activity_for(turn) is not None:
                        self.resolve(turn, CompletedWait(worker=self.ref, report=None, evidence=state.to_json()))
                    else:
                        raise HandoffError("agy handoff turn is still pending; wait for its result or active state")
                break
            if not interrupted:
                if state.editor_mode != "default":
                    raise HandoffError(
                        "agy Vim mode prevents verified interruption; select the default editor in /settings first"
                    )
                created_stop = self.begin_stop(turn, state.to_json())
                try:
                    self.app.interrupt_pane()
                except HandoffError:
                    if created_stop is not None:
                        created_stop.unlink(missing_ok=True)
                    raise
                interrupted.append(
                    state.conversation_id if isinstance(state, AgyLiveSnapshot) else str(self.ref.state_path)
                )
            else:
                self.timing.pause(self.timing.interval)
            state = self.snapshot()
        if not isinstance(state, AgyStatusSnapshot) and turn is not None:
            if isinstance(state, AgyExitedSnapshot):
                self.resolve(turn, ExitedWait(worker=self.ref, evidence=state.to_json()))
            else:
                raise HandoffError("agy handoff turn is still pending; wait for its result or active state")
        return interrupted

    def stop(self, receipt_path: Path | None = None) -> dict[str, Any]:
        return {"interrupted": bool(self.interrupt(receipt_path))}

    def wait(self, receipt_path: Path) -> WaitResult[AgyWorkerRef]:
        receipt = self.current_receipt(receipt_path)
        if isinstance(receipt, AgyResolvedReceipt):
            return receipt.result
        while True:
            try:
                if receipt is not None:
                    resolved = self.result_for(receipt)
                    if resolved is not None:
                        return resolved.result
                snapshot = self.snapshot()
                match snapshot:
                    case AgyExitedSnapshot():
                        return self.resolve(receipt, ExitedWait(worker=self.ref, evidence=snapshot.to_json()))
                    case AgyLiveSnapshot():
                        if isinstance(receipt, AgyInitialReceipt):
                            receipt = self.bind(receipt, snapshot)
                        evidence = {**snapshot.to_json(), **(receipt.message.to_json() if receipt else {})}
                        status = snapshot.status()
                        if receipt is not None and not receipt.matches_snapshot(snapshot):
                            return FailedWait(
                                worker=self.ref, error="agy conversation changed since send", evidence=evidence
                            )
                        if status == "blocked":
                            self.observe_activity(receipt, evidence)
                            if receipt is not None:
                                resolved = self.result_for(receipt)
                                if resolved is not None:
                                    return resolved.result
                            return BlockedWait(worker=self.ref, evidence=evidence)
                        if status == "failed":
                            return self.resolve(
                                receipt,
                                FailedWait(worker=self.ref, error="agy agent_state is error", evidence=evidence),
                            )
                        if status == "running":
                            self.observe_activity(receipt, evidence)
                        if snapshot.pending_input_count:
                            self.timing.pause(self.timing.interval)
                            continue
                        if status == "idle":
                            transcript = self.transcript(snapshot)
                            report = (
                                transcript.report_after(receipt.step_index if receipt else -1) if transcript else None
                            )
                            evidence["transcript_path"] = str(transcript.path) if transcript else None
                            if receipt is None or report is not None or self.activity_for(receipt) is not None:
                                completed = self.complete(receipt, report, evidence)
                                if completed is not None:
                                    return completed
                    case AgyStartupSnapshot():
                        evidence = {**snapshot.to_json(), **(receipt.message.to_json() if receipt else {})}
                        if isinstance(receipt, AgyReceipt) and not receipt.matches_snapshot(snapshot):
                            return FailedWait(
                                worker=self.ref, error="agy conversation changed since send", evidence=evidence
                            )
                        if snapshot.status() == "running":
                            self.observe_activity(receipt, evidence)
                        if snapshot.status() == "blocked":
                            self.observe_activity(receipt, evidence)
                            return BlockedWait(worker=self.ref, evidence=evidence)
                        if snapshot.status() == "failed":
                            return self.resolve(
                                receipt,
                                FailedWait(worker=self.ref, error="agy agent_state is error", evidence=evidence),
                            )
                        if snapshot.status() == "idle" and (receipt is None or self.activity_for(receipt) is not None):
                            completed = self.complete(receipt, None, snapshot.to_json())
                            if completed is not None:
                                return completed
                    case AgyBootingSnapshot():
                        pass
            except HandoffError as error:
                return FailedWait(
                    worker=self.ref, error=str(error), evidence=receipt.message.to_json() if receipt else {}
                )
            self.timing.pause(self.timing.interval)

    def relocate(self, directory: Path) -> dict[str, Any]:
        """Nothing to move: the conversation lives in the agy process and its archive, not in the worktree."""
        return {}

    def cleanup(self, receipt_path: Path | None = None) -> dict[str, Any]:
        deleted = []
        for path in (self.ref.settings_path, self.ref.state_path, self.ref.statusline_path):
            if path.exists():
                path.unlink()
                deleted.append(str(path))
        if self.ref.messages_path.exists():
            for path in self.ref.messages_path.iterdir():
                path.unlink()
            self.ref.messages_path.rmdir()
            deleted.append(str(self.ref.messages_path))
        return {"deleted_worker_files": deleted}


def for_ref(ref: WorkerRef, opencode: OpenCode, home: Path, app: AppRuntime, timing: WaitTiming) -> WorkerRuntime:
    match ref:
        case OpenCodeWorkerRef():
            return OpenCodeWorker(opencode=opencode, ref=ref, timing=timing)
        case AgyWorkerRef():
            return AgyWorker(ref=ref, home=home, app=app, timing=timing)


def write_receipt(path: Path, receipt: WaitReceipt, *, publication: Literal["replace", "create"] = "replace") -> None:
    with NamedTemporaryFile(mode="w", dir=path.parent, prefix=path.name + ".", delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(json.dumps(receipt.to_json()) + "\n")
            stream.flush()
            if publication == "create":
                os.link(temporary, path)
            else:
                os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


def read_receipt(path: Path) -> WaitReceipt | None:
    try:
        data = json.loads(path.read_text())
        match data.pop("kind"):
            case "opencode":
                return OpenCodeReceipt.from_json(data)
            case "opencode-resolved":
                return OpenCodeResolvedReceipt.from_json(data)
            case "agy":
                return AgyReceipt(
                    conversation_id=data["conversation_id"],
                    step_index=data["step_index"],
                    message=AgyMessage.from_json(data),
                )
            case "agy-initial":
                return AgyInitialReceipt(message=AgyMessage.from_json(data))
            case "agy-active":
                return AgyActiveReceipt.from_json(data)
            case "agy-stopping":
                return AgyStoppingReceipt.from_json(data)
            case "agy-resolved":
                return AgyResolvedReceipt.from_json(data)
            case kind:
                raise HandoffError(f"unknown wait receipt kind {kind!r}")
    except FileNotFoundError:
        return None
    except (KeyError, TypeError, ValueError) as error:
        raise HandoffError(f"invalid wait receipt {path}: {error}") from error
