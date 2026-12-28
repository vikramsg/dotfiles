"""Subprocesses and typed responses from GitHub and OpenCode."""

import json
import subprocess
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from shutil import which
from typing import Literal
from urllib.parse import quote, urlencode

from pydantic import BaseModel, ConfigDict, Field, JsonValue, TypeAdapter, ValidationError, field_validator

from models import HandoffError


class SessionNotFoundError(HandoffError):
    """The requested OpenCode session no longer exists."""


class Commands(BaseModel):
    environment: Mapping[str, str]

    def capture(
        self, argv: list[str], *, cwd: Path | None = None, stdin: str | None = None
    ) -> subprocess.CompletedProcess[str]:
        """Capture output including stderr and the process status."""
        try:
            return subprocess.run(argv, cwd=cwd, env=self.environment, input=stdin, capture_output=True, text=True)
        except FileNotFoundError as error:
            raise HandoffError(f"{argv[0]} is not on PATH") from error

    def run(self, argv: list[str], *, cwd: Path | None = None, stdin: str | None = None) -> str:
        """Return stripped stdout or raise with the command's error."""
        result = self.capture(argv, cwd=cwd, stdin=stdin)
        if result.returncode:
            raise HandoffError(f"{' '.join(argv)}: {result.stderr.strip() or result.stdout.strip()}")
        return result.stdout.strip()

    def executable(self, name: str) -> str:
        """Find an executable using the supplied PATH."""
        if (path := which(name, path=self.environment.get("PATH", ""))) is not None:
            return path
        raise HandoffError(f"{name} is not on PATH")


class WireModel(BaseModel):
    model_config = ConfigDict(extra="allow", frozen=True)


class Identity(BaseModel):
    id: str


class Request(WireModel):
    id: str


class SessionTime(WireModel):
    busy: int | float = 0
    idle: int | float = 0


type Outcome = Literal["succeeded", "failed", "interrupted"]


class Session(BaseModel):
    id: str
    title: str = ""
    time: SessionTime
    outcome: Outcome | None = None


class ModelId(BaseModel):
    provider_id: str = Field(alias="providerID")
    id: str
    variant: str | None = None


class OfferedModel(ModelId):
    variants: list[Identity] | None = None


class TextPart(BaseModel):
    type: Literal["text"]
    text: str


class MessagePart(BaseModel):
    type: str

    @field_validator("type")
    @classmethod
    def _nontext(cls, kind: str) -> str:
        if kind == "text":
            raise ValueError("text parts require string text")
        return kind


class MessageTime(BaseModel):
    completed: JsonValue = None


class AssistantMessage(BaseModel):
    id: str
    finish: str | None = None
    time: MessageTime
    content: list[TextPart | MessagePart]

    @property
    def text(self) -> str:
        """Join text parts in message order."""
        return "\n".join(part.text for part in self.content if isinstance(part, TextPart))

    @property
    def completed(self) -> bool:
        """Whether the service assigned a completion time."""
        return self.time.completed is not None


class Automation(Identity):
    name: str


class InterruptResult(BaseModel):
    interrupted: bool


class Data[T](BaseModel):
    data: T


class PullRequestHead(BaseModel):
    branch: str = Field(alias="headRefName")
    oid: str = Field(alias="headRefOid")
    base: str = Field(alias="baseRefName")
    fork: bool = Field(alias="isCrossRepository")


class PullRequestTip(BaseModel):
    oid: str = Field(alias="headRefOid")
    state: Literal["OPEN", "CLOSED", "MERGED"]


class Issue(BaseModel):
    body: str


def _parse[T](adapter: TypeAdapter[T], text: str, subject: str) -> T:
    try:
        return adapter.validate_json(text)
    except ValidationError as error:
        raise HandoffError.from_validation(subject, error) from error


@dataclass(frozen=True)
class OpenCode:
    commands: Commands

    def _call(self, method: str, path: str, body: dict[str, JsonValue] | None = None) -> str:
        argv = ["opencode", "api", method, path, *(["--data", json.dumps(body)] if body is not None else [])]
        result = self.commands.capture(argv)
        if result.returncode:
            message = f"{method} {path}: {result.stdout.strip()} {result.stderr.strip()}"
            if '"SessionNotFoundError"' in result.stdout:
                raise SessionNotFoundError(message)
            raise HandoffError(message)
        return result.stdout

    def _data[T](self, schema: type[Data[T]], path: str, body: dict[str, JsonValue] | None = None) -> T:
        text = self._call("get" if body is None else "post", path, body)
        return _parse(TypeAdapter[Data[T]](schema), text, f"OpenCode {path}").data

    def session(self, session: str) -> Session:
        """Read the named session or raise if it no longer exists."""
        return self._data(Data[Session], f"/api/session/{session}")

    def models(self) -> list[OfferedModel]:
        """List the service's selectable models."""
        return self._data(Data[list[OfferedModel]], "/api/model")

    def create(self, payload: dict[str, JsonValue]) -> str:
        """Create a session and return its ID."""
        return self._data(Data[Identity], "/api/session", payload).id

    def move(self, session: str, directory: Path) -> None:
        """Move a kept session to another checkout."""
        self._call("post", f"/api/session/{session}/move", {"directory": str(directory)})

    def select(self, session: str, model: ModelId) -> None:
        """Apply the model before attaching the TUI."""
        self._call(
            "post", f"/api/session/{session}/model", {"model": model.model_dump(by_alias=True, exclude_none=True)}
        )

    def active(self) -> set[str]:
        """Return IDs of active sessions."""
        return set(self._data(Data[dict[str, JsonValue]], "/api/session/active"))

    def children(self, session: str) -> list[str]:
        """List direct child sessions."""
        return [item.id for item in self._data(Data[list[Identity]], f"/api/session?parentID={session}")]

    def requests(self, session: str, kind: Literal["permission", "form"]) -> list[Request]:
        """Read pending requests, including details shown in diagnostics."""
        return self._data(Data[list[Request]], f"/api/session/{session}/{kind}")

    def inbox(self, session: str) -> list[str]:
        """Return IDs of inputs still queued for delivery."""
        return [item.id for item in self._data(Data[list[Identity]], f"/api/session/{session}/inbox")]

    def reply(
        self,
        session: str,
        request: str,
        kind: Literal["permission", "form"],
        reply: Literal["once", "reject", "submit", "cancel"],
        message: str | None,
        answer: dict[str, JsonValue],
    ) -> None:
        """Send the reply through the endpoint for its request kind."""
        path = f"/api/session/{session}/{kind}/{quote(request, safe='')}"
        if reply == "cancel":
            self._call("delete", path + ("?" + urlencode({"message": message}) if message is not None else ""))
        else:
            body: dict[str, JsonValue] = {"answer": answer} if reply == "submit" else {"decision": reply}
            if reply == "reject" and message is not None:
                body["message"] = message
            self._call("post", path + "/reply", body)

    def latest(self, session: str) -> AssistantMessage | None:
        """Read the latest assistant message, if any."""
        entries = self._data(
            Data[list[AssistantMessage]], f"/api/session/{session}/message?type=assistant&order=desc&limit=1"
        )
        return next(iter(entries), None)

    def steer(self, session: str, text: str) -> str:
        """Submit input and return the service's message ID."""
        return self._data(Data[Identity], f"/api/session/{session}/prompt", {"text": text, "delivery": "steer"}).id

    def cancel(self, session: str, message: str) -> None:
        """Cancel a queued input."""
        self._call("delete", f"/api/session/{session}/inbox/{message}")

    def interrupt(self, session: str) -> bool:
        """Return whether the service interrupted a running session."""
        path = f"/api/session/{session}/interrupt"
        return _parse(TypeAdapter(InterruptResult), self._call("post", path), f"OpenCode {path}").interrupted

    def wait_idle(self, session: str) -> None:
        """Wait for current execution; queued inputs may still be present."""
        self._call("post", f"/api/experimental/session/{session}/wait")

    def automations(self) -> list[Automation]:
        """List watches with their IDs and names."""
        return self._data(Data[list[Automation]], "/api/experimental/automation")

    def watch(self, session: str, name: str, command: str) -> str:
        """Register a repeating shell notification in the coordinator session."""
        return self._data(
            Data[Identity],
            "/api/experimental/automation",
            {
                "sessionID": session,
                "name": name,
                "trigger": {"type": "every", "every": "5 minutes"},
                "action": {"type": "shell", "command": command},
            },
        ).id

    def unwatch(self, automation: str) -> None:
        """Delete the named automation by ID."""
        self._call("delete", f"/api/experimental/automation/{automation}")


@dataclass(frozen=True)
class GitHub:
    commands: Commands
    checkout: Path

    def _json[T](self, adapter: TypeAdapter[T], *args: str) -> T:
        return _parse(adapter, self.commands.run(["gh", *args], cwd=self.checkout), f"gh {' '.join(args[:3])}")

    def pull_request(self, number: int) -> PullRequestHead:
        """Read the PR's head, base and repository identity."""
        return self._json(
            TypeAdapter(PullRequestHead),
            "pr",
            "view",
            str(number),
            "--json",
            "headRefName,headRefOid,isCrossRepository,baseRefName",
        )

    def pull_requests_for_head(self, branch: str) -> list[PullRequestTip]:
        """Read candidate PRs for the branch's merged-tip check."""
        return self._json(
            TypeAdapter[list[PullRequestTip]](list[PullRequestTip]),
            "pr",
            "list",
            "--head",
            branch,
            "--state",
            "all",
            "--json",
            "state,headRefOid",
        )

    def issue_body(self, number: int) -> str:
        """Read the issue body in the selected repository."""
        return self._json(TypeAdapter(Issue), "issue", "view", str(number), "--json", "body").body

    def set_issue_body(self, number: int, body: str) -> None:
        """Replace the issue body through stdin."""
        self.commands.run(["gh", "issue", "edit", str(number), "--body-file", "-"], cwd=self.checkout, stdin=body)
