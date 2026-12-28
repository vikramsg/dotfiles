"""Explicit substitutes for process, pane and timing effects."""

import json
import subprocess
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, override

from pydantic import Field

from apps import PaneState
from models import HerdrPlacement
from services import Commands


@dataclass(frozen=True)
class Repo:
    root: Path
    origin: Path
    checkout: Path

    @property
    def common_dir(self) -> Path:
        return self.checkout / ".git"


class ScriptedCommands(Commands):
    reply: Callable[[list[str], str | None], subprocess.CompletedProcess[str]]
    calls: list[tuple[list[str], Path | None, str | None]] = Field(default_factory=list)
    executables: set[str] = Field(default_factory=lambda: {"agy", "opencode-native"})

    @override
    def capture(
        self, argv: list[str], *, cwd: Path | None = None, stdin: str | None = None
    ) -> subprocess.CompletedProcess[str]:
        self.calls.append((argv, cwd, stdin))
        if argv[0] == "git":
            return super().capture(argv, cwd=cwd, stdin=stdin)
        return self.reply(argv, stdin)

    @override
    def executable(self, name: str) -> str:
        if name not in self.executables:
            return super().executable(name)
        return f"/test/bin/{name}"


@dataclass
class Clock:
    events: list[Callable[[], object]] = field(default_factory=list)
    elapsed: float = 0

    def now(self) -> float:
        return self.elapsed

    def pause(self, seconds: float) -> None:
        self.elapsed += seconds
        if self.elapsed > 20:
            raise AssertionError("worker did not settle")
        if self.events:
            self.events.pop(0)()


@dataclass
class Pane:
    placement: HerdrPlacement = field(default_factory=lambda: HerdrPlacement(terminal="worker", space_id="space"))
    sent: list[str] = field(default_factory=list)
    live: bool = True
    interrupts: int = 0
    on_interrupt: Callable[[], object] | None = None
    on_send: Callable[[], object] | None = None

    def send_line(self, text: str) -> None:
        self.sent.append(text)
        if self.on_send is not None:
            self.on_send()

    def interrupt_pane(self) -> None:
        self.interrupts += 1
        if self.on_interrupt is not None:
            self.on_interrupt()

    def process_state(self) -> PaneState:
        return PaneState(self.live, {"exit": 0} if not self.live else {})

    def capture(self) -> str:
        return "\n".join(str(line) for line in range(50))

    def diagnostic_fields(self) -> dict[str, Any]:
        return {"terminal_live": self.live}

    def close(self) -> None:
        self.live = False


@dataclass
class SessionScript:
    sessions: dict[str, dict[str, Any]] = field(
        default_factory=lambda: {
            "coordinator": {"id": "coordinator", "time": {}},
            "worker": {"id": "worker", "time": {}},
        }
    )
    active: set[str] = field(default_factory=set)
    automations: dict[str, dict[str, Any]] = field(default_factory=dict)
    prompts: list[tuple[str, str]] = field(default_factory=list)
    offered: list[dict[str, Any]] = field(default_factory=list)
    failures: set[str] = field(default_factory=set)
    on_cancel: Callable[[str], None] | None = None

    def complete(self, session: str, text: str, *, outcome: str = "succeeded", finish: str = "stop") -> None:
        self.active.discard(session)
        self.sessions[session].update(time={"idle": len(self.prompts) + 1}, inbox=[], outcome=outcome)
        self.sessions[session]["message"] = {
            "id": f"reply-{len(self.prompts)}",
            "finish": finish,
            "time": {"completed": 1},
            "content": [{"type": "text", "text": text}],
        }

    def reply(self, argv: list[str], stdin: str | None) -> subprocess.CompletedProcess[str]:
        _, _, method, path, *body = argv
        if path in self.failures:
            return subprocess.CompletedProcess(argv, 1, '{"_tag":"Forbidden"}', "HTTP 403")
        payload = json.loads(body[1]) if body else {}
        route, _, query = path.partition("?")
        match method, route:
            case "get", "/api/model":
                data = self.offered
            case "get", "/api/session/active":
                data = {key: {} for key in self.active}
            case "get", "/api/session":
                data = [s for s in self.sessions.values() if s.get("parentID") == query.removeprefix("parentID=")]
            case "post", "/api/session":
                sid = f"session-{len(self.sessions)}"
                data = self.sessions[sid] = {"id": sid, "time": {}, **payload}
            case "get", "/api/experimental/automation":
                data = list(self.automations.values())
            case "post", "/api/experimental/automation":
                data = self.automations["watch"] = {"id": "watch", **payload}
            case "delete", "/api/experimental/automation/watch":
                self.automations.clear()
                return subprocess.CompletedProcess(argv, 0, "", "")
            case "post", route if route.startswith("/api/experimental/session/") and route.endswith("/wait"):
                return subprocess.CompletedProcess(argv, 0, "", "")
            case _:
                sid, _, action = route.removeprefix("/api/session/").partition("/")
                if sid not in self.sessions:
                    return subprocess.CompletedProcess(argv, 1, '{"_tag":"SessionNotFoundError"}', "HTTP 404")
                session = self.sessions[sid]
                match method, action:
                    case "get", "":
                        data = session
                    case "post", "move" | "model":
                        session.update(payload)
                        return subprocess.CompletedProcess(argv, 0, "", "")
                    case "get", "permission" | "form" | "inbox":
                        data = session.get(action, [])
                    case "get", "message":
                        data = [session["message"]] if "message" in session else []
                    case "post", "prompt":
                        self.prompts.append((sid, payload["text"]))
                        data = {"id": f"message-{len(self.prompts)}"}
                        session.update(inbox=[data], time={"busy": len(self.prompts)})
                    case "post", "interrupt":
                        interrupted = sid in self.active
                        self.active.discard(sid)
                        return subprocess.CompletedProcess(argv, 0, json.dumps({"interrupted": interrupted}), "")
                    case "delete", action if action.startswith("inbox/"):
                        if self.on_cancel is not None:
                            self.on_cancel(sid)
                        session["inbox"] = [x for x in session.get("inbox", []) if x["id"] != action.split("/")[1]]
                        return subprocess.CompletedProcess(argv, 0, "", "")
                    case "post" | "delete", action if action.startswith(("permission/", "form/")):
                        session["reply"] = {"path": path, "payload": payload}
                        return subprocess.CompletedProcess(argv, 0, "", "")
                    case _:
                        raise AssertionError(argv)
        return subprocess.CompletedProcess(argv, 0, json.dumps({"data": data}), "")


@dataclass
class GitHubScript:
    prs: dict[int, dict[str, Any]] = field(default_factory=dict)
    issues: dict[int, str] = field(default_factory=dict)

    def reply(self, argv: list[str], stdin: str | None) -> subprocess.CompletedProcess[str]:
        match argv[1:]:
            case ["pr", "view", number, *_]:
                data = self.prs[int(number)]
            case ["pr", "list", "--head", branch, *_]:
                data = [pr for pr in self.prs.values() if pr["headRefName"] == branch]
            case ["issue", "view", number, *_]:
                if int(number) not in self.issues:
                    return subprocess.CompletedProcess(argv, 1, "", "missing issue")
                data = {"body": self.issues[int(number)]}
            case ["issue", "edit", number, "--body-file", "-"]:
                assert stdin is not None
                self.issues[int(number)] = stdin
                data = {}
            case _:
                raise AssertionError(argv)
        return subprocess.CompletedProcess(argv, 0, json.dumps(data), "")
