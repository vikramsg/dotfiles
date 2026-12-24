"""In-memory stand-ins for the services, panes, clock and commands, holding only what the tests rely on.

Each fake appends its effects to a `calls` list; tests that check the order of effects across services give every fake
the same list.
"""

import subprocess
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, override

from pydantic import Field

from models import (
    AssistantMessage,
    ExitedPane,
    HandoffError,
    HerdrPlacement,
    HerdrSplit,
    LivePane,
    PaneState,
    PermissionReply,
    Placement,
    RexPlacement,
    RexSplit,
    SessionNotFoundError,
    SplitPane,
)
from processes import Commands

type Calls = list[tuple[Any, ...]]


@dataclass
class Clock:
    """Advances only when the code under test pauses, running the next scripted event at each pause."""

    events: list[Callable[[], object]] = field(default_factory=list)
    seconds: float = 0
    pauses: int = 0

    def now(self) -> float:
        return self.seconds

    def pause(self, seconds: float) -> None:
        self.seconds += seconds
        self.pauses += 1
        if self.events:
            self.events.pop(0)()
        if self.pauses > 20:
            raise AssertionError("wait did not finish after scripted transitions")


@dataclass
class FakePane:
    placement: Placement = field(default_factory=lambda: HerdrPlacement(terminal="t-test", space_id="s-test"))
    state: PaneState = field(default_factory=lambda: LivePane(evidence={}))
    sent: list[str] = field(default_factory=list)
    interrupts: int = 0
    closed: bool = False
    close_error: str | None = None
    on_interrupt: Callable[[], object] | None = None
    on_send: Callable[[str], object] | None = None
    calls: Calls = field(default_factory=list)
    live_splits: set[SplitPane] = field(default_factory=set)
    split_count: int = 0

    def send_line(self, text: str) -> None:
        self.sent.append(text)
        if self.on_send is not None:
            self.on_send(text)

    def interrupt_pane(self) -> None:
        self.interrupts += 1
        if self.on_interrupt is not None:
            self.on_interrupt()

    def capture(self) -> str:
        return ""

    def process_state(self) -> PaneState:
        return self.state

    def diagnostic_fields(self) -> dict[str, Any]:
        return {}

    def close(self) -> None:
        if self.close_error is not None:
            raise HandoffError(self.close_error)
        self.closed = True
        self.state = ExitedPane(evidence={})

    def require_live_anchor(self) -> None:
        if not isinstance(self.state, LivePane):
            raise HandoffError("worker pane is gone")

    def split_pane(self, worktree: Path, argv: list[str], *, replacing: SplitPane | None = None) -> SplitPane:
        self.require_live_anchor()
        if replacing is not None:
            self.close_split(replacing)
        self.calls.append((self.placement.backend, "split_pane", worktree, argv))
        self.split_count += 1
        split = (
            HerdrSplit(pane_id=f"pane-{self.split_count}", terminal=f"t-split-{self.split_count}")
            if self.placement.backend == "herdr"
            else RexSplit(block_id=f"block:split-{self.split_count}")
        )
        self.live_splits.add(split)
        return split

    def split_is_live(self, split: SplitPane) -> bool:
        return isinstance(self.state, LivePane) and split in self.live_splits

    def close_split(self, split: SplitPane) -> None:
        self.calls.append((self.placement.backend, "close_split", split))
        self.live_splits.discard(split)


@dataclass
class FakeApp:
    """Herdr or Rex: opens a `FakePane` per worker and finds it again by placement."""

    backend: Literal["herdr", "rex"]
    calls: Calls
    panes: list[FakePane] = field(default_factory=list)
    open_error: str | None = None

    def open_pane(self, worktree: Path, title: str, argv: list[str]) -> FakePane:
        self.calls.append((self.backend, "open_pane", worktree, argv))
        if self.open_error is not None:
            raise HandoffError(self.open_error)
        number = len(self.panes) + 1
        placement = (
            HerdrPlacement(terminal=f"t{number}", space_id=f"sp{number}")
            if self.backend == "herdr"
            else RexPlacement(window_id=f"window:{number}", block_id=f"block:{number}")
        )
        pane = FakePane(placement=placement, calls=self.calls)
        self.panes.append(pane)
        return pane

    def pane(self, placement: Placement) -> FakePane:
        return next(pane for pane in self.panes if pane.placement == placement)


@dataclass
class FakeOpenCode:
    """Sessions as the API returns them, keyed by ID, with an `inbox` and a `running` flag.

    A prompt queues itself and starts the session. An interrupt stops a running session and, as in the real service,
    wakes its parent with the cancellation report. `failures` maps a method name to the error it raises.
    """

    calls: Calls
    sessions: dict[str, dict[str, Any]] = field(default_factory=dict)
    offered: list[dict[str, Any]] = field(default_factory=list)
    model_reads: list[list[dict[str, Any]]] = field(default_factory=list)
    automation_list: dict[str, dict[str, Any]] = field(default_factory=dict)
    prompts: list[tuple[str, str]] = field(default_factory=list)
    assistant_messages: dict[str, AssistantMessage] = field(default_factory=dict)
    failures: dict[str, str] = field(default_factory=dict)
    on_interrupt: Callable[[str], bool] | None = None
    on_wait: Callable[[str], object] | None = None

    def session(self, session_id: str) -> dict[str, Any]:
        session = self.sessions.get(session_id)
        if session is None or session.get("vanished"):
            raise SessionNotFoundError(f"no session {session_id}")
        return session

    def models(self) -> list[dict[str, Any]]:
        self.calls.append(("opencode", "models"))
        return self.model_reads.pop(0) if self.model_reads else self.offered

    def create_session(self, payload: dict[str, object]) -> str:
        self.calls.append(("opencode", "create_session", payload))
        return self._new_session(payload)

    def create_reviewer_session(self, title: str, directory: Path) -> str:
        self.calls.append(("opencode", "create_reviewer_session", title, directory))
        return self._new_session({"title": title, "agent": "reviewer", "location": {"directory": str(directory)}})

    def _new_session(self, payload: dict[str, object]) -> str:
        session_id = f"ses_{len(self.sessions) + 1}"
        self.sessions[session_id] = {"id": session_id, "time": {}, **payload}
        return session_id

    def move_session(self, session_id: str, directory: Path) -> None:
        self.calls.append(("opencode", "move_session", session_id, directory))
        self.fail_if("move_session")
        self.session(session_id)["directory"] = str(directory)

    def select_model(self, session_id: str, model: dict[str, str]) -> None:
        self.calls.append(("opencode", "select_model", session_id, model))
        self.fail_if("select_model")
        self.session(session_id)["model"] = model

    def active(self) -> dict[str, Any]:
        return {sid: {"type": "running"} for sid, session in self.sessions.items() if session.get("running")}

    def children(self, session_id: str) -> list[dict[str, Any]]:
        return [session for session in self.sessions.values() if session.get("parentID") == session_id]

    def permissions(self, session_id: str) -> list[dict[str, Any]]:
        return self.session(session_id).get("permission", [])

    def forms(self, session_id: str) -> list[dict[str, Any]]:
        return self.session(session_id).get("form", [])

    def inbox(self, session_id: str) -> list[dict[str, Any]]:
        return self.session(session_id).get("inbox", [])

    def reply_permission(self, session_id: str, request_id: str, reply: PermissionReply) -> None:
        self.calls.append(("opencode", "reply_permission", session_id, request_id, reply))
        self.settle(session_id, "permission", request_id)

    def reply_form(self, session_id: str, form_id: str, answer: dict[str, Any]) -> None:
        self.calls.append(("opencode", "reply_form", session_id, form_id, answer))
        self.settle(session_id, "form", form_id)

    def cancel_form(self, session_id: str, form_id: str, message: str | None) -> None:
        self.calls.append(("opencode", "cancel_form", session_id, form_id, message))
        self.settle(session_id, "form", form_id)

    def settle(self, session_id: str, kind: str, request_id: str) -> None:
        session = self.session(session_id)
        session[kind] = [request for request in session.get(kind, []) if request["id"] != request_id]

    def latest_assistant_message(self, session_id: str) -> AssistantMessage | None:
        self.session(session_id)
        return self.assistant_messages.get(session_id)

    def steer(self, session_id: str, text: str) -> str:
        session = self.session(session_id)
        self.prompts.append((session_id, text))
        message_id = f"msg_{len(self.prompts)}"
        session.update(running=True, inbox=[{"id": message_id}], time={"busy": session["time"].get("idle", 0) + 1})
        return message_id

    def cancel_input(self, session_id: str, message_id: str) -> None:
        session = self.session(session_id)
        session["inbox"] = [item for item in session.get("inbox", []) if item["id"] != message_id]

    def interrupt(self, session_id: str) -> bool:
        self.calls.append(("opencode", "interrupt", session_id))
        if self.on_interrupt is not None:
            return self.on_interrupt(session_id)
        session = self.session(session_id)
        interrupted = bool(session.get("running"))
        if interrupted:
            session.update(running=False, outcome="interrupted", time={"idle": session["time"].get("busy", 0) + 1})
            if session.get("parentID") in self.sessions:
                self.sessions[session["parentID"]]["running"] = True
        return interrupted

    def wait_until_idle(self, session_id: str) -> None:
        self.calls.append(("opencode", "wait_until_idle", session_id))
        if self.on_wait is not None:
            self.on_wait(session_id)

    def automations(self) -> list[dict[str, Any]]:
        return list(self.automation_list.values())

    def create_automation(self, automation: dict[str, Any]) -> str:
        automation_id = f"aut_{len(self.automation_list) + 1}"
        self.automation_list[automation_id] = {"id": automation_id, **automation}
        return automation_id

    def delete_automation(self, automation_id: str) -> None:
        del self.automation_list[automation_id]

    def complete(self, session_id: str, text: str, *, finish: str = "stop") -> None:
        """Finish the session's turn with `text` as its report."""
        session = self.session(session_id)
        session.update(
            running=False,
            inbox=[],
            outcome="succeeded",
            time={"idle": session["time"].get("busy", 0) + 1},
        )
        self.assistant_messages[session_id] = AssistantMessage(
            id=f"reply-{len(self.prompts)}", finish=finish, completed=True, text=text
        )

    def fail_if(self, method: str) -> None:
        if method in self.failures:
            raise HandoffError(self.failures[method])


@dataclass
class FakeGitHub:
    """PRs by number, and issue bodies by number; `edit_error` makes every issue edit fail."""

    calls: Calls
    prs: dict[int, dict[str, Any]] = field(default_factory=dict)
    issues: dict[int, str] = field(default_factory=dict)
    edit_error: str | None = None

    def pull_request(self, number: int) -> dict[str, Any]:
        self.calls.append(("github", "pull_request", number))
        return self.prs[number]

    def pull_requests_for_head(self, branch: str) -> list[dict[str, Any]]:
        self.calls.append(("github", "pull_requests_for_head", branch))
        return [{"number": number, **pr} for number, pr in self.prs.items() if pr["headRefName"] == branch]

    def issue_body(self, number: int) -> str:
        self.calls.append(("github", "issue_body", number))
        if number not in self.issues:
            raise HandoffError(f"Could not resolve to an issue with the number of {number}")
        return self.issues[number]

    def set_issue_body(self, number: int, body: str) -> None:
        self.calls.append(("github", "set_issue_body", number))
        if self.edit_error is not None:
            raise HandoffError(self.edit_error)
        self.issues[number] = body


@dataclass
class FakeAgy:
    calls: Calls
    inventory: str = "claude-sonnet-5-5-high  Claude Sonnet\ngemini-4-hydrogen-high  Gemini Hydrogen"

    def require_installed(self) -> None:
        pass

    def models(self) -> str:
        self.calls.append(("agy", "models"))
        return self.inventory


class ScriptedCommands(Commands):
    """Records each command and answers it with `reply`, so a real service implementation runs without a process."""

    reply: Callable[[list[str], str | None], subprocess.CompletedProcess[str]]
    calls: list[tuple[list[str], Path | None, str | None]] = Field(default_factory=list)
    missing_executables: set[str] = Field(default_factory=set)

    @override
    def capture(
        self, argv: list[str], *, cwd: Path | None = None, stdin: str | None = None
    ) -> subprocess.CompletedProcess[str]:
        self.calls.append((argv, cwd, stdin))
        return self.reply(argv, stdin)

    @override
    def executable(self, name: str) -> str:
        if name in self.missing_executables:
            raise HandoffError(f"{name} is not on PATH")
        return f"/opt/bin/{name}"
