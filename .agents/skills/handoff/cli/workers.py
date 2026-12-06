"""OpenCode service workers and interactive agy workers."""

import dataclasses
import json
import shlex
from collections.abc import Callable
from pathlib import Path
from typing import Any, Protocol

from apps import AppRuntime
from models import (
    AgyBootingSnapshot,
    AgyCoordinator,
    AgyExitedSnapshot,
    AgyInitialReceipt,
    AgyLiveSnapshot,
    AgyModel,
    AgyReceipt,
    AgyStartupSnapshot,
    AgyStatusSnapshot,
    AgyTranscript,
    AgyWorkerRef,
    BlockedWait,
    CompletedWait,
    Coordinator,
    ExitedPane,
    ExitedWait,
    FailedWait,
    HandoffError,
    OpenCodeCoordinator,
    OpenCodeModel,
    OpenCodeReceipt,
    OpenCodeSnapshot,
    OpenCodeWorkerRef,
    SessionNotFoundError,
    SessionState,
    WaitReceipt,
    WaitResult,
    WorkerRef,
    WorkerSnapshot,
)
from processes import Commands


@dataclasses.dataclass(frozen=True)
class WaitTiming:
    """Seconds between observations and the initial-boot deadline; no ordinary-turn timeout."""

    pause: Callable[[float], None]
    now: Callable[[], float]
    interval: float = 1
    boot_seconds: float = 15


@dataclasses.dataclass(frozen=True)
class PreparedWorker:
    ref: WorkerRef
    argv: list[str]


class WorkerRuntime(Protocol):
    @property
    def ref(self) -> WorkerRef: ...
    def send(self, text: str, receipt_path: Path | None) -> dict[str, Any]: ...
    def snapshot(self) -> WorkerSnapshot: ...
    def diagnose(self) -> dict[str, Any]: ...
    def stop(self) -> dict[str, Any]: ...
    def interrupt(self) -> list[str]: ...
    def wait(self, receipt_path: Path) -> WaitResult: ...
    def cleanup(self) -> dict[str, Any]: ...


@dataclasses.dataclass(frozen=True)
class OpenCodeLaunch:
    commands: Commands
    coordinator: Coordinator
    model: OpenCodeModel | None

    @classmethod
    def validated(cls, commands: Commands, coordinator: Coordinator, raw_model: str | None) -> OpenCodeLaunch:
        model = OpenCodeModel.from_cli(raw_model) if raw_model is not None else None
        if model is not None:
            missing = model.missing_from(commands.api("get", "/api/model")["data"])
            # One observed response omitted a provider; retain the existing second inventory read.
            if missing is not None:
                missing = model.missing_from(commands.api("get", "/api/model")["data"])
            if missing is not None:
                raise HandoffError(missing)
        return cls(commands, coordinator, model)

    def prepare(self, worktree: Path, title: str, handle_path: Path, created: list[str]) -> PreparedWorker:
        body: dict[str, object] = {"title": title}
        match self.coordinator:
            case OpenCodeCoordinator(session_id=session_id):
                body["parentID"] = session_id
            case AgyCoordinator():
                pass
        session = self.commands.api("post", "/api/session", body)
        ref = OpenCodeWorkerRef(session["data"]["id"])
        created.append(f"OpenCode session {ref.session_id}")
        self.commands.api("post", f"/api/session/{ref.session_id}/move", {"directory": str(worktree)})
        if self.model is not None:
            self.commands.api("post", f"/api/session/{ref.session_id}/model", {"model": self.model.to_ref()})
        argv = ["opencode", "mini", "--session", ref.session_id]
        if self.model is not None:
            argv.extend(["--model", str(self.model)])
        return PreparedWorker(ref, argv)


@dataclasses.dataclass(frozen=True)
class AgyLaunch:
    home: Path
    model: AgyModel | None

    @classmethod
    def validated(cls, commands: Commands, home: Path, raw_model: str | None) -> AgyLaunch:
        commands.executable("agy")
        model = AgyModel.from_inventory(raw_model, commands.run(["agy", "models"])) if raw_model is not None else None
        return cls(home, model)

    def prepare(self, worktree: Path, title: str, handle_path: Path, created: list[str]) -> PreparedWorker:
        ref = AgyWorkerRef.for_handle(handle_path)
        global_path = self.home / ".gemini" / "antigravity-cli" / "settings.json"
        delegate = None
        if global_path.exists():
            statusline = json.loads(global_path.read_text()).get("statusLine") or {}
            if isinstance(statusline, dict) and statusline.get("enabled", True) is True and statusline.get("command"):
                delegate = statusline["command"]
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
        if delegate is not None:
            script += f'cat "$payload" | /bin/sh -c {shlex.quote(delegate)}\n'
        ref.statusline_path.write_text(script)
        ref.statusline_path.chmod(0o700)
        created.append(f"agy statusline {ref.statusline_path}")
        overlay = {
            "trustedWorkspaces": [str(worktree)],
            "statusLine": {"type": "command", "enabled": True, "command": shlex.quote(str(ref.statusline_path))},
        }
        ref.settings_path.write_text(json.dumps(overlay, indent=2) + "\n")
        created.append(f"agy settings {ref.settings_path}")
        argv = ["agy"]
        if self.model is not None:
            argv.extend(["--model", self.model.id])
        argv.extend(["--mode", "auto", "--settings", str(ref.settings_path)])
        return PreparedWorker(ref, argv)


type WorkerLaunch = OpenCodeLaunch | AgyLaunch


@dataclasses.dataclass(frozen=True)
class OpenCodeWorker:
    commands: Commands
    ref: OpenCodeWorkerRef
    timing: WaitTiming

    def state(self, session_id: str, active: dict[str, Any]) -> SessionState:
        return SessionState.from_api(
            self.commands.api("get", f"/api/session/{session_id}")["data"],
            active,
            self.commands.api("get", f"/api/session/{session_id}/permission")["data"],
            self.commands.api("get", f"/api/session/{session_id}/form")["data"],
            self.commands.api("get", f"/api/session/{session_id}/inbox")["data"],
        )

    def snapshot(self) -> OpenCodeSnapshot:
        active = self.commands.api("get", "/api/session/active")["data"]
        subagents = []
        for child in self.commands.api("get", f"/api/session?parentID={self.ref.session_id}")["data"]:
            try:
                subagents.append(self.state(child["id"], active))
            except SessionNotFoundError:
                # Deleted between the child list and its read.
                continue
        return OpenCodeSnapshot(self.state(self.ref.session_id, active), subagents)

    def report(self) -> tuple[str | None, str | None]:
        messages: list[dict[str, Any]] = self.commands.api(
            "get", f"/api/session/{self.ref.session_id}/message?type=assistant&order=desc&limit=1"
        )["data"]
        for message in messages:
            if message["time"].get("completed") is not None and message.get("finish") != "tool-calls":
                message_id = message["id"]
                if not isinstance(message_id, str):
                    raise HandoffError("OpenCode assistant message has an invalid ID")
                parts: list[str] = []
                for part in message["content"]:
                    if part["type"] == "text":
                        text = part["text"]
                        if not isinstance(text, str):
                            raise HandoffError("OpenCode assistant text is not a string")
                        parts.append(text)
                return message_id, "\n".join(parts)
        return None, None

    def send(self, text: str, receipt_path: Path | None) -> dict[str, Any]:
        if receipt_path is None:
            message = self.commands.api(
                "post", f"/api/session/{self.ref.session_id}/prompt", {"text": text, "delivery": "steer"}
            )
            return {"message_id": message["data"]["id"]}
        before = self.snapshot().worker
        message = self.commands.api(
            "post", f"/api/session/{self.ref.session_id}/prompt", {"text": text, "delivery": "steer"}
        )
        message_id = message["data"]["id"]
        write_receipt(receipt_path, OpenCodeReceipt(message_id, before.time.get("idle", 0)))
        return {"message_id": message_id}

    def diagnose(self) -> dict[str, Any]:
        return self.snapshot().to_json()

    def stop(self) -> dict[str, Any]:
        interrupted = self.commands.api("post", f"/api/session/{self.ref.session_id}/interrupt")["interrupted"]
        self.commands.api(
            "post",
            f"/api/session/{self.ref.session_id}/prompt",
            {
                "text": "Stop working on this task now and stay idle until you get a new message.",
                "delivery": "steer",
            },
        )
        return {"interrupted": interrupted}

    def interrupt(self) -> list[str]:
        """Stop subagents before their cancellation reports can wake the stopped worker."""
        snapshot = self.snapshot()
        running = [subagent.session_id for subagent in snapshot.subagents if subagent.running]
        interrupted = []
        for session_id in [*running, self.ref.session_id]:
            if self.commands.api("post", f"/api/session/{session_id}/interrupt")["interrupted"]:
                interrupted.append(session_id)
            self.commands.api("post", f"/api/experimental/session/{session_id}/wait")
        return interrupted

    def wait(self, receipt_path: Path) -> WaitResult:
        receipt = read_receipt(receipt_path)
        if receipt is not None and not isinstance(receipt, OpenCodeReceipt):
            raise HandoffError("wait receipt does not match the OpenCode worker")
        while True:
            try:
                snapshot = self.snapshot()
                status = snapshot.status()
                if status == "blocked":
                    return BlockedWait(self.ref, snapshot.to_json())
                if status not in ("running", "queued"):
                    outcome = (
                        snapshot.worker.completed_outcome_since(receipt.idle) if receipt else snapshot.worker.outcome
                    )
                    if receipt is None or outcome is not None:
                        _, report = self.report()
                        if status in ("failed", "interrupted"):
                            return FailedWait(self.ref, f"OpenCode turn {status}", snapshot.to_json())
                        return CompletedWait(self.ref, report, snapshot.to_json())
            except SessionNotFoundError as error:
                return ExitedWait(self.ref, {"error": str(error)})
            except HandoffError as error:
                return FailedWait(self.ref, str(error), {})
            self.timing.pause(self.timing.interval)

    def cleanup(self) -> dict[str, Any]:
        self.commands.api("delete", f"/api/session/{self.ref.session_id}")
        return {"session_deleted": self.ref.session_id}


@dataclasses.dataclass(frozen=True)
class AgyWorker:
    ref: AgyWorkerRef
    home: Path
    app: AppRuntime
    timing: WaitTiming

    def snapshot(self) -> AgyBootingSnapshot | AgyStartupSnapshot | AgyLiveSnapshot | AgyExitedSnapshot:
        pane = self.app.process_state()
        if isinstance(pane, ExitedPane):
            return AgyExitedSnapshot(pane.evidence)
        if not self.ref.state_path.exists():
            return AgyBootingSnapshot()
        try:
            data = json.loads(self.ref.state_path.read_text())
            return AgyStatusSnapshot.from_json(data, self.home)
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
            if not receipt_path.exists():
                snapshot = self.ready()
            else:
                state = self.snapshot()
                if not isinstance(state, AgyStatusSnapshot) or state.status() != "idle":
                    raise HandoffError(
                        f"agy is {state.status()}; delivery requires idle with no queued input; "
                        "wait for its turn to end or stop it before sending"
                    )
                snapshot = state
            match snapshot:
                case AgyLiveSnapshot():
                    transcript = self.transcript(snapshot)
                    receipt: AgyReceipt | AgyInitialReceipt = AgyReceipt(
                        snapshot.conversation_id, transcript.watermark if transcript else -1
                    )
                case AgyStartupSnapshot():
                    receipt = AgyInitialReceipt()
            self.app.send_line(f"Read and follow {path}")
            write_receipt(receipt_path, receipt)
        except HandoffError as error:
            raise HandoffError(f"{error}; kept message {path}") from error
        result = {"message_path": str(path)}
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

    def interrupt(self) -> list[str]:
        state = self.snapshot()
        interrupted = []
        while isinstance(state, AgyStatusSnapshot):
            if state.pending_input_count:
                raise HandoffError(
                    f"agy has {state.pending_input_count} queued input(s); clear them in its pane before stop or remove"
                )
            if state.status() not in ("running", "blocked"):
                break
            if not interrupted:
                self.app.interrupt_pane()
                interrupted.append(
                    state.conversation_id if isinstance(state, AgyLiveSnapshot) else str(self.ref.state_path)
                )
            else:
                self.timing.pause(self.timing.interval)
            state = self.snapshot()
        return interrupted

    def stop(self) -> dict[str, Any]:
        return {"interrupted": bool(self.interrupt())}

    def wait(self, receipt_path: Path) -> WaitResult:
        receipt = read_receipt(receipt_path)
        if receipt is not None and not isinstance(receipt, AgyReceipt | AgyInitialReceipt):
            raise HandoffError("wait receipt does not match the agy worker")
        phase = "pending"
        while True:
            try:
                snapshot = self.snapshot()
                match snapshot:
                    case AgyExitedSnapshot():
                        return ExitedWait(self.ref, snapshot.to_json())
                    case AgyLiveSnapshot():
                        if isinstance(receipt, AgyInitialReceipt):
                            receipt = AgyReceipt(snapshot.conversation_id, -1)
                            write_receipt(receipt_path, receipt)
                        evidence = snapshot.to_json()
                        status = snapshot.status()
                        if status == "blocked":
                            return BlockedWait(self.ref, evidence)
                        if status == "failed":
                            return FailedWait(self.ref, "agy agent_state is error", evidence)
                        if receipt is not None and snapshot.conversation_id != receipt.conversation_id:
                            return FailedWait(self.ref, "agy conversation changed since send", evidence)
                        if snapshot.pending_input_count:
                            phase = "pending"
                            self.timing.pause(self.timing.interval)
                            continue
                        if status == "running":
                            phase = "active"
                        if status == "idle":
                            transcript = self.transcript(snapshot)
                            report = (
                                transcript.report_after(receipt.step_index if receipt else -1) if transcript else None
                            )
                            evidence["transcript_path"] = str(transcript.path) if transcript else None
                            if receipt is None or report is not None or phase == "active":
                                return CompletedWait(self.ref, report, evidence)
                    case AgyStartupSnapshot():
                        if snapshot.status() == "blocked":
                            return BlockedWait(self.ref, snapshot.to_json())
                        if snapshot.status() == "failed":
                            return FailedWait(self.ref, "agy agent_state is error", snapshot.to_json())
                    case AgyBootingSnapshot():
                        pass
            except HandoffError as error:
                return FailedWait(self.ref, str(error), {})
            self.timing.pause(self.timing.interval)

    def cleanup(self) -> dict[str, Any]:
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


def for_ref(ref: WorkerRef, commands: Commands, home: Path, app: AppRuntime, timing: WaitTiming) -> WorkerRuntime:
    match ref:
        case OpenCodeWorkerRef():
            return OpenCodeWorker(commands, ref, timing)
        case AgyWorkerRef():
            return AgyWorker(ref, home, app, timing)


def write_receipt(path: Path, receipt: WaitReceipt) -> None:
    path.write_text(json.dumps(dataclasses.asdict(receipt)) + "\n")


def read_receipt(path: Path) -> WaitReceipt | None:
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text())
        match data.pop("kind"):
            case "opencode":
                return OpenCodeReceipt(**data)
            case "agy":
                return AgyReceipt(**data)
            case "agy-initial":
                return AgyInitialReceipt(**data)
            case kind:
                raise HandoffError(f"unknown wait receipt kind {kind!r}")
    except (KeyError, TypeError, ValueError) as error:
        raise HandoffError(f"invalid wait receipt {path}: {error}") from error
