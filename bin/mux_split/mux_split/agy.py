"""agy's Agent Client Protocol (ACP) as mux-split uses it: forking a saved conversation
with `session/fork`, through `agy acp`'s JSON-RPC over stdin and stdout."""

import json
import time
from pathlib import Path
from typing import Any

from pydantic import AliasPath, BaseModel, Field, TypeAdapter

from mux_split.apps import ForkableAgy, ForkRefused
from mux_split.shell import LineChannel, ShellClient


class AcpResult(BaseModel):
    id: int
    result: Any


class AcpError(BaseModel):
    code: int
    message: str


class AcpFailure(BaseModel):
    id: int
    error: AcpError


class AgentCapabilities(BaseModel):
    # Present, as an empty object, when the agent implements session/fork.
    fork: dict[str, Any] | None = Field(
        None,
        validation_alias=AliasPath("agentCapabilities", "sessionCapabilities", "fork"),
    )


class ForkedSession(BaseModel):
    session_id: str = Field(min_length=1, validation_alias="sessionId")


def acp_call(
    channel: LineChannel, *, id: int, method: str, params: dict[str, Any]
) -> Any:
    """One request's result, or its error as the exception. Lines carrying a method are
    the agent's own notifications and requests, not replies, and are skipped; the reply
    must still come within the deadline."""
    channel.send(
        json.dumps({"jsonrpc": "2.0", "id": id, "method": method, "params": params})
    )
    # A stuck `agy acp`, such as one waiting for a sign-in, must not hang the key; a fork
    # takes about a second.
    deadline = time.monotonic() + 30
    reply = TypeAdapter(AcpResult | AcpFailure)
    while True:
        remaining = deadline - time.monotonic()
        try:
            # Checked before each line, so queued notifications cannot outlast it.
            if remaining <= 0:
                raise TimeoutError
            line = channel.receive(timeout=remaining)
        except EOFError:
            raise RuntimeError(f"agy acp exited before replying to {method}") from None
        except TimeoutError:
            raise TimeoutError(f"agy acp gave no reply to {method} in time") from None
        message = json.loads(line)
        if not isinstance(message, dict) or "method" in message:
            continue
        match reply.validate_python(message):
            case AcpFailure(id=reply_id, error=error) if reply_id == id:
                raise RuntimeError(f"agy acp {method}: {error.message}")
            case AcpResult(id=reply_id, result=result) if reply_id == id:
                return result


def fork_conversation(shell: ShellClient, *, agy: Path, source: ForkableAgy) -> str:
    """Forks all of the saved conversation and returns the fork's ID. agy cancels its
    pending work when its stdin closes, so the channel stays open until the reply."""
    with shell.open([str(agy), "acp"], cwd=source.cwd) as channel:
        capabilities = AgentCapabilities.model_validate(
            acp_call(
                channel,
                id=0,
                method="initialize",
                params={"protocolVersion": 1, "clientCapabilities": {}},
            )
        )
        if capabilities.fork is None:
            raise ForkRefused(
                "this agy cannot fork conversations: agy acp has no session/fork"
            )
        forked = acp_call(
            channel,
            id=1,
            method="session/fork",
            params={
                "sessionId": source.conversation_id,
                "cwd": str(source.cwd),
                "mcpServers": [],
            },
        )
        return ForkedSession.model_validate(forked).session_id
