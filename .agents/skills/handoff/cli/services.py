"""The services the handoff actions talk to, their command-line implementations, and the bundle handed to actions."""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol, runtime_checkable
from urllib.parse import quote, urlencode

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from apps import App, AppRuntime, HerdrApp, RexApp
from models import (
    Backend,
    Environment,
    FrozenModel,
    HandoffError,
    HerdrPlacement,
    PermissionReply,
    ReviewRequest,
    RexPlacement,
    SessionNotFoundError,
)
from processes import Commands


@runtime_checkable
class OpenCode(Protocol):
    """The OpenCode service API; a missing session raises `SessionNotFoundError`."""

    def session(self, session_id: str) -> dict[str, Any]: ...
    def models(self) -> list[dict[str, Any]]: ...
    def create_session(self, payload: dict[str, object]) -> str: ...
    def move_session(self, session_id: str, directory: Path) -> None: ...
    def select_model(self, session_id: str, model: dict[str, str]) -> None: ...
    def active(self) -> dict[str, Any]: ...
    def children(self, session_id: str) -> list[dict[str, Any]]: ...
    def permissions(self, session_id: str) -> list[dict[str, Any]]: ...
    def forms(self, session_id: str) -> list[dict[str, Any]]: ...
    def inbox(self, session_id: str) -> list[dict[str, Any]]: ...
    def reply_permission(self, session_id: str, request_id: str, reply: PermissionReply) -> None: ...
    def reply_form(self, session_id: str, form_id: str, answer: dict[str, Any]) -> None: ...
    def cancel_form(self, session_id: str, form_id: str, message: str | None) -> None: ...
    def latest_assistant_message(self, session_id: str) -> list[dict[str, Any]]: ...
    def steer(self, session_id: str, text: str) -> str: ...
    def cancel_input(self, session_id: str, message_id: str) -> None: ...
    def interrupt(self, session_id: str) -> bool: ...
    def wait_until_idle(self, session_id: str) -> None: ...
    def review(self, checkout: Path, worktree: Path, request: ReviewRequest) -> str: ...
    def automations(self) -> list[dict[str, Any]]: ...
    def create_automation(self, automation: dict[str, Any]) -> str: ...
    def delete_automation(self, automation_id: str) -> None: ...


@runtime_checkable
class GitHub(Protocol):
    """The checkout's GitHub repository."""

    def pull_request(self, number: int) -> dict[str, Any]: ...
    def pull_requests_for_head(self, branch: str) -> list[dict[str, Any]]: ...
    def issue_body(self, number: int) -> str: ...
    def set_issue_body(self, number: int, body: str) -> None: ...


@runtime_checkable
class Agy(Protocol):
    """The installed agy CLI."""

    def require_installed(self) -> None: ...
    def models(self) -> str: ...


class OpenCodeCli(FrozenModel):
    """`opencode api`, which brings the service discovery and authentication of the user's OpenCode."""

    commands: Commands

    def call(self, method: str, path: str, body: dict[str, Any] | None = None) -> Any:
        argv = ["opencode", "api", method, path, *(["--data", json.dumps(body)] if body is not None else [])]
        result = self.commands.capture(argv)
        if result.returncode != 0:
            # The error body is on stdout; keep it in the message.
            message = f"{' '.join(argv)}: {result.stdout.strip()} {result.stderr.strip()}"
            if '"SessionNotFoundError"' in result.stdout:
                raise SessionNotFoundError(message)
            raise HandoffError(message)
        return json.loads(result.stdout) if result.stdout.strip() else None

    def session(self, session_id: str) -> dict[str, Any]:
        return self.call("get", f"/api/session/{session_id}")["data"]

    def models(self) -> list[dict[str, Any]]:
        return self.call("get", "/api/model")["data"]

    def create_session(self, payload: dict[str, object]) -> str:
        return str(self.call("post", "/api/session", payload)["data"]["id"])

    def move_session(self, session_id: str, directory: Path) -> None:
        self.call("post", f"/api/session/{session_id}/move", {"directory": str(directory)})

    def select_model(self, session_id: str, model: dict[str, str]) -> None:
        self.call("post", f"/api/session/{session_id}/model", {"model": model})

    def active(self) -> dict[str, Any]:
        return self.call("get", "/api/session/active")["data"]

    def children(self, session_id: str) -> list[dict[str, Any]]:
        return self.call("get", f"/api/session?parentID={session_id}")["data"]

    def permissions(self, session_id: str) -> list[dict[str, Any]]:
        return self.call("get", f"/api/session/{session_id}/permission")["data"]

    def forms(self, session_id: str) -> list[dict[str, Any]]:
        return self.call("get", f"/api/session/{session_id}/form")["data"]

    def inbox(self, session_id: str) -> list[dict[str, Any]]:
        return self.call("get", f"/api/session/{session_id}/inbox")["data"]

    # Request IDs come from the coordinator's command line, so they are encoded: a `#` or `/` would change the route.
    def reply_permission(self, session_id: str, request_id: str, reply: PermissionReply) -> None:
        body = reply.model_dump(exclude_none=True)
        self.call("post", f"/api/session/{session_id}/permission/{quote(request_id, safe='')}/reply", body)

    def reply_form(self, session_id: str, form_id: str, answer: dict[str, Any]) -> None:
        self.call("post", f"/api/session/{session_id}/form/{quote(form_id, safe='')}/reply", {"answer": answer})

    def cancel_form(self, session_id: str, form_id: str, message: str | None) -> None:
        query = f"?{urlencode({'message': message})}" if message is not None else ""
        self.call("delete", f"/api/session/{session_id}/form/{quote(form_id, safe='')}{query}")

    def latest_assistant_message(self, session_id: str) -> list[dict[str, Any]]:
        return self.call("get", f"/api/session/{session_id}/message?type=assistant&order=desc&limit=1")["data"]

    def steer(self, session_id: str, text: str) -> str:
        message = self.call("post", f"/api/session/{session_id}/prompt", {"text": text, "delivery": "steer"})
        return str(message["data"]["id"])

    def cancel_input(self, session_id: str, message_id: str) -> None:
        self.call("delete", f"/api/session/{session_id}/inbox/{message_id}")

    def interrupt(self, session_id: str) -> bool:
        return bool(self.call("post", f"/api/session/{session_id}/interrupt")["interrupted"])

    def wait_until_idle(self, session_id: str) -> None:
        self.call("post", f"/api/experimental/session/{session_id}/wait")

    def automations(self) -> list[dict[str, Any]]:
        return self.call("get", "/api/experimental/automation")["data"]

    def create_automation(self, automation: dict[str, Any]) -> str:
        return str(self.call("post", "/api/experimental/automation", automation)["data"]["id"])

    def delete_automation(self, automation_id: str) -> None:
        self.call("delete", f"/api/experimental/automation/{automation_id}")

    def review(self, checkout: Path, worktree: Path, request: ReviewRequest) -> str:
        argv = ["opencode", "run", "--agent", "reviewer", "--format", "json", request.prompt(worktree)]
        # OpenCode loads the coordinator's reviewer and appends any input inherited on stdin to the prompt.
        result = self.commands.capture(argv, cwd=checkout, stdin="")
        if result.returncode != 0:
            raise HandoffError(f"opencode run --agent reviewer: {result.stdout.strip()} {result.stderr.strip()}")
        return ReviewEvent.final_report(result.stdout)


class ReviewEventPart(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")

    message_id: str = Field(alias="messageID")
    reason: str | None = None
    text: str = ""


class ReviewEvent(BaseModel):
    model_config = ConfigDict(frozen=True, extra="ignore")

    type: str
    part: ReviewEventPart | None = None

    @classmethod
    def final_report(cls, stdout: str) -> str:
        try:
            events = [cls.model_validate_json(line) for line in stdout.split("\n") if line.strip()]
        except ValidationError as error:
            raise HandoffError.from_validation("reviewer run output", error) from None
        parts = [(event.type, event.part) for event in events if event.part is not None]
        final = next(
            (part.message_id for kind, part in reversed(parts) if kind == "step_finish" and part.reason == "stop"), None
        )
        report = "\n".join(part.text for kind, part in parts if kind == "text" and part.message_id == final)
        if not report.strip():
            raise HandoffError(f"the reviewer run ended without a final text reply: {stdout.strip()[-2000:]}")
        return report


class GitHubCli(FrozenModel):
    """`gh`, run in the checkout so it resolves the checkout's repository."""

    commands: Commands
    checkout: Path

    def pull_request(self, number: int) -> dict[str, Any]:
        fields = "headRefName,headRefOid,isCrossRepository,baseRefName"
        return json.loads(self.commands.run(["gh", "pr", "view", str(number), "--json", fields], cwd=self.checkout))

    def pull_requests_for_head(self, branch: str) -> list[dict[str, Any]]:
        argv = ["gh", "pr", "list", "--head", branch, "--state", "all", "--json", "number,state,headRefOid"]
        return json.loads(self.commands.run(argv, cwd=self.checkout))

    def issue_body(self, number: int) -> str:
        view = self.commands.run(["gh", "issue", "view", str(number), "--json", "body"], cwd=self.checkout)
        return str(json.loads(view)["body"])

    def set_issue_body(self, number: int, body: str) -> None:
        self.commands.run(["gh", "issue", "edit", str(number), "--body-file", "-"], cwd=self.checkout, stdin=body)


class AgyCli(FrozenModel):
    commands: Commands

    def require_installed(self) -> None:
        self.commands.executable("agy")

    def models(self) -> str:
        return self.commands.run(["agy", "models"])


@dataclass(frozen=True)
class Services:
    """Everything outside this process that the actions use; git runs through `commands`."""

    commands: Commands
    opencode: OpenCode
    github: GitHub
    agy: Agy
    herdr: App[HerdrPlacement]
    rex: App[RexPlacement]

    @classmethod
    def from_environment(cls, commands: Commands, env: Environment) -> Services:
        return cls(
            commands=commands,
            opencode=OpenCodeCli(commands=commands),
            github=GitHubCli(commands=commands, checkout=env.checkout),
            agy=AgyCli(commands=commands),
            herdr=HerdrApp(commands=commands),
            rex=RexApp(commands=commands, coordinator_block=env.rex_block),
        )

    def open_pane(self, backend: Backend, worktree: Path, title: str, argv: list[str]) -> AppRuntime:
        match backend:
            case "herdr":
                return self.herdr.open_pane(worktree, title, argv)
            case "rex":
                return self.rex.open_pane(worktree, title, argv)

    def app(self, placement: HerdrPlacement | RexPlacement) -> AppRuntime:
        match placement:
            case HerdrPlacement():
                return self.herdr.pane(placement)
            case RexPlacement():
                return self.rex.pane(placement)
