"""OpenCode session launch, prompts, and observation."""

import json
import re
from typing import TYPE_CHECKING, Annotated, Literal
from urllib.parse import quote, urlencode

from pydantic import BaseModel, Field, JsonValue, TypeAdapter, model_validator

from handoff.models import HandoffError
from handoff.runtime import Env, Runner, read_json, save_json

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from pathlib import Path

type RequestKind = Literal["permission", "form"]


class _PendingReply(BaseModel, frozen=True, extra="forbid"):
    request_id: str


class AllowPermission(_PendingReply):
    """Grant permission for the current action."""

    action: Literal["once"] = "once"


class RejectPermission(_PendingReply):
    """Reject a permission request with an optional reason."""

    action: Literal["reject"] = "reject"
    message: str | None = None


class SubmitForm(_PendingReply):
    """Submit parsed field values for a pending form."""

    action: Literal["submit"] = "submit"
    answer: dict[str, JsonValue]


class CancelForm(_PendingReply):
    """Cancel a form with an optional reason."""

    action: Literal["cancel"] = "cancel"
    message: str | None = None


type RequestReply = Annotated[
    AllowPermission | RejectPermission | SubmitForm | CancelForm, Field(discriminator="action")
]


class LastSend(BaseModel, frozen=True, extra="forbid"):
    """A submitted message and the worker's idle watermark before submission."""

    message_id: str
    since_idle: float


class SessionNotFoundError(HandoffError):
    """OpenCode could not find the requested session."""


class ModelId(BaseModel, frozen=True):
    """A model selection as accepted by OpenCode's session model API."""

    provider_id: str = Field(serialization_alias="providerID")
    id: str
    variant: str | None

    @classmethod
    def parse(cls, raw: str) -> ModelId:
        """Split a model selection without querying the service inventory."""
        match = re.fullmatch(r"([^/#\s]+)/([^#\s]+)(?:#([^#\s]+))?", raw)
        if not match:
            raise HandoffError("--model requires provider/model[#variant]")
        return cls(provider_id=match[1], id=match[2], variant=match[3])


class Data[T](BaseModel, frozen=True):
    """An OpenCode API response envelope."""

    data: T


class Identity(BaseModel, frozen=True):
    """The ID returned when only the resource identity is needed."""

    id: str


class Request(Identity, frozen=True, extra="allow"):
    """A permission or form with details preserved for the coordinator."""


class SessionTime(BaseModel, frozen=True):
    """Server watermarks for when the session last became busy or idle."""

    busy: float = 0
    idle: float = 0


class Session(Identity, frozen=True):
    """The session fields used to observe and identify a worker."""

    title: str = ""
    time: SessionTime
    outcome: Literal["succeeded", "failed", "interrupted"] | None = None


class MessageTime(BaseModel, frozen=True):
    """The server completion watermark for an assistant message."""

    completed: float | None = None


class MessagePart(BaseModel, frozen=True):
    """A message part whose text is required only for text parts."""

    type: str
    text: str | None = None

    @model_validator(mode="after")
    def _text_part(self) -> MessagePart:
        if self.type == "text" and self.text is None:
            raise ValueError("text parts require text")
        return self


class AssistantMessage(BaseModel, frozen=True):
    """The finish reason, completion time and parts of a potential report."""

    finish: str | None = None
    time: MessageTime
    content: list[MessagePart]


class InterruptResult(BaseModel, frozen=True):
    """Whether the interrupt API stopped active execution."""

    interrupted: bool


class SessionState(BaseModel, frozen=True):
    """A snapshot of a session's work and pending requests."""

    session: Session
    active: bool
    inbox: tuple[str, ...]
    permissions: tuple[Request, ...]
    forms: tuple[Request, ...]

    @property
    def status(self) -> str:
        """Pending requests take priority over ongoing and queued work."""
        if self.permissions or self.forms:
            return "blocked"
        if self.active:
            return "running"
        if self.inbox:
            return "queued"
        return self.session.outcome if self.session.outcome in ("failed", "interrupted") else "idle"

    def requests(self) -> dict[str, object]:
        """Keep request details for the coordinator's answer."""
        return {
            key: [item.model_dump(mode="json") for item in values]
            for key, values in (("permissions", self.permissions), ("forms", self.forms))
        }


def _api(run: Runner, env: Env, method: str, path: str, body: dict[str, JsonValue] | None = None) -> str:
    """Distinguish a missing session from other request failures."""
    argv = ["opencode", "api", method, path]
    if body is not None:
        argv.extend(["--data", json.dumps(body)])
    result = run(argv, env, None, None)
    if result.returncode:
        message = f"OpenCode {method} {path}: {result.stderr.strip() or result.stdout.strip()}"
        if '"SessionNotFoundError"' in result.stdout:
            raise SessionNotFoundError(message)
        raise HandoffError(message)
    return result.stdout


def _data[T](run: Runner, env: Env, schema: type[Data[T]], path: str, body: dict[str, JsonValue] | None = None) -> T:
    return schema.model_validate_json(_api(run, env, "get" if body is None else "post", path, body)).data


def _tree(run: Runner, env: Env, session: str) -> Iterator[str]:
    children = _data(run, env, Data[list[Identity]], "/api/session?" + urlencode({"parentID": session}))
    for child in children:
        yield from _tree(run, env, child.id)
    yield session


def _requests(run: Runner, env: Env, session: str, kind: RequestKind) -> list[Request]:
    return _data(run, env, Data[list[Request]], f"/api/session/{session}/{kind}")


def _inbox(run: Runner, env: Env, session: str) -> tuple[str, ...]:
    return tuple(item.id for item in _data(run, env, Data[list[Identity]], f"/api/session/{session}/inbox"))


def _snapshot(run: Runner, env: Env, root: str) -> list[SessionState]:
    active = _data(run, env, Data[dict[str, JsonValue]], "/api/session/active")
    states = []
    for sid in _tree(run, env, root):
        try:
            states.append(
                SessionState(
                    session=session(run, env, sid),
                    active=sid in active,
                    inbox=_inbox(run, env, sid),
                    permissions=tuple(_requests(run, env, sid, "permission")),
                    forms=tuple(_requests(run, env, sid, "form")),
                )
            )
        except SessionNotFoundError:
            if sid == root:
                raise
    return states


def _settled(states: list[SessionState], sent: LastSend) -> bool:
    worker = states[-1].session
    idle = worker.time.idle
    return (
        worker.outcome is not None
        and idle > sent.since_idle
        and idle >= worker.time.busy
        and all(
            state.status not in ("running", "queued", "blocked")
            and state.session.time.busy <= state.session.time.idle <= idle
            for state in states
        )
    )


def session(run: Runner, env: Env, sid: str) -> Session:
    """Read the session and its last busy/idle timestamps."""
    return _data(run, env, Data[Session], f"/api/session/{sid}")


def create_session(run: Runner, env: Env, tree: Path, title: str, *, parent: str | None = None) -> str:
    """Start a session rooted at the worker checkout."""
    body: dict[str, JsonValue] = {"title": title, "location": {"directory": str(tree)}}
    if parent is not None:
        body = {"title": title, "parentID": parent}
    return _data(run, env, Data[Identity], "/api/session", body).id


def move_session(run: Runner, env: Env, sid: str, directory: Path) -> None:
    """Move the session's working directory without recreating the session."""
    _api(run, env, "post", f"/api/session/{sid}/move", {"directory": str(directory)})


def set_session_model(run: Runner, env: Env, sid: str, model: ModelId) -> None:
    """Set the session model before opening its terminal."""
    _api(run, env, "post", f"/api/session/{sid}/model", {"model": model.model_dump(by_alias=True, exclude_none=True)})


def diagnose(run: Runner, env: Env, sid: str) -> dict[str, object]:
    """Expose pending requests and activity independently of the terminal."""
    *children, worker = _snapshot(run, env, sid)
    return {
        "status": "blocked" if any(child.status == "blocked" for child in children) else worker.status,
        "outcome": worker.session.outcome,
        "time": worker.session.time.model_dump(exclude_unset=True),
        **worker.requests(),
        "inbox": len(worker.inbox),
        "subagents": [
            {"session_id": child.session.id, "title": child.session.title, "status": child.status, **child.requests()}
            for child in children
        ],
        "export_command": f"opencode session export {sid} --sanitize",
    }


def answer(run: Runner, env: Env, sid: str, response: RequestReply) -> dict[str, str]:
    """Find and answer a request in the worker's session tree."""
    request = response.request_id
    kind: RequestKind = "permission" if response.action in ("once", "reject") else "form"
    for child in _tree(run, env, sid):
        try:
            if not any(item.id == request for item in _requests(run, env, child, kind)):
                continue
        except SessionNotFoundError:
            continue
        path = f"/api/session/{child}/{kind}/{quote(request, safe='')}"
        if response.action == "cancel":
            query = "?" + urlencode({"message": response.message}) if response.message is not None else ""
            _api(run, env, "delete", path + query)
        else:
            body: dict[str, JsonValue] = (
                {"answer": response.answer} if response.action == "submit" else {"decision": response.action}
            )
            if response.action == "reject" and response.message is not None:
                body["message"] = response.message
            _api(run, env, "post", path + "/reply", body)
        return {"session_id": child, "request_id": request, "kind": kind, "reply": response.action}
    raise HandoffError(f"no pending {kind} {request} in the worker or its subagents")


def send(run: Runner, env: Env, sid: str, text: str, path: Path | None = None) -> LastSend:
    """Record the pre-send idle watermark for a caller that waits."""
    previous = read_json(path, TypeAdapter(LastSend)) if path else None
    if previous and not _settled(_snapshot(run, env, sid), previous):
        raise HandoffError("previous send is still pending; use wait or stop")
    idle = session(run, env, sid).time.idle
    message = _data(run, env, Data[Identity], f"/api/session/{sid}/prompt", {"text": text, "delivery": "steer"})
    sent = LastSend(message_id=message.id, since_idle=idle)
    if path:
        try:
            save_json(path, sent)
        except OSError as error:
            raise HandoffError(f"OpenCode accepted {sent.message_id}; could not save it: {error}") from error
    return sent


def wait(
    run: Runner, env: Env, sid: str, sent: LastSend, pause: Callable[[float], None], current: Callable[[], bool]
) -> dict[str, object]:
    """Observe one submission without persisting its result."""
    fields: dict[str, object] = {"message_id": sent.message_id}
    while True:
        try:
            states = _snapshot(run, env, sid)
        except SessionNotFoundError:
            return {**fields, "kind": "exited"}
        if not current():
            return {**fields, "kind": "failed", "error": "stopped or superseded"}
        if any(state.status == "blocked" for state in states):
            return {**fields, "kind": "blocked", "status": "blocked"}
        if _settled(states, sent):
            outcome = states[-1].session.outcome
            if outcome != "succeeded":
                return {**fields, "kind": "failed", "error": f"OpenCode turn {outcome}"}
            messages = _data(
                run, env, Data[list[AssistantMessage]], f"/api/session/{sid}/message?type=assistant&order=desc&limit=1"
            )
            report = None
            if messages and messages[0].finish == "stop":
                message = messages[0]
                completed = message.time.completed
                if completed is not None and completed > sent.since_idle:
                    report = "\n".join(
                        part.text for part in message.content if part.type == "text" and part.text is not None
                    )
            return {**fields, "kind": "completed", "report": report}
        pause(1)


def stop(run: Runner, env: Env, sid: str) -> bool:
    """Cancel queued work and interrupt descendants before their parent."""
    stopped = False
    for child in _tree(run, env, sid):
        try:
            for message in _inbox(run, env, child):
                _api(run, env, "delete", f"/api/session/{child}/inbox/{message}")
            result = _api(run, env, "post", f"/api/session/{child}/interrupt")
            stopped |= InterruptResult.model_validate_json(result).interrupted
            _api(run, env, "post", f"/api/experimental/session/{child}/wait")
        except SessionNotFoundError:
            continue
    return stopped
