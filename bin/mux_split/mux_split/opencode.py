"""OpenCode's API as mux-split uses it: the /split boundary in a session's history, forking
a session, and adding a message to the fork. Every call goes through `opencode api`."""

import json
import re
import urllib.parse
from collections.abc import Iterable, Iterator
from enum import StrEnum
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import (
    AliasPath,
    AnyHttpUrl,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    RootModel,
    TypeAdapter,
)

from mux_split.shell import ShellClient, run_json

# --- OpenCode messages ------------------------------------------------------------------


class ScriptUse(StrEnum):
    """What a tool call's shell command does with this script."""

    # The one shape /split asks for: `mux-split split` on its own, by name or by path,
    # optionally after `command`.
    RUNS = "runs"
    # Anything else that names it, such as `mux-split --help`, a heredoc or
    # `cd … && mux-split split`.
    NAMES = "names"
    ABSENT = "absent"

    @classmethod
    def from_command(cls, command: object) -> ScriptUse:
        text = str(command)
        if re.fullmatch(r"\s*(?:command\s+)?(?:[\w.~/-]*/)?mux-split\s+split\s*", text):
            return cls.RUNS
        if "mux-split" in text:
            return cls.NAMES
        return cls.ABSENT

    @classmethod
    def from_streaming_input(cls, raw: object) -> ScriptUse:
        """From a call's arguments while they still arrive, as raw JSON text that may be
        cut short: the command as far as it has come."""
        if not isinstance(raw, str):
            # Pydantic reports a ValueError as this variant not matching; a TypeError
            # would escape validation.
            raise ValueError("a streaming call's input is JSON text")  # noqa: TRY004
        found = re.search(r'"command"\s*:\s*"((?:[^"\\]|\\.)*)', raw)
        return cls.from_command(found[1] if found else "")


class Streaming(BaseModel):
    """A call whose arguments are still arriving."""

    status: Literal["streaming"]
    script: Annotated[ScriptUse, BeforeValidator(ScriptUse.from_streaming_input)] = (
        Field(validation_alias="input")
    )


class Running(BaseModel):
    status: Literal["running"]
    input: dict[str, Any]
    script: Annotated[ScriptUse, BeforeValidator(ScriptUse.from_command)] = Field(
        ScriptUse.ABSENT, validation_alias=AliasPath("input", "command")
    )


class Finished(BaseModel):
    status: Literal["completed", "error"]
    input: dict[str, Any]
    script: Annotated[ScriptUse, BeforeValidator(ScriptUse.from_command)] = Field(
        ScriptUse.ABSENT, validation_alias=AliasPath("input", "command")
    )


class ToolPart(BaseModel):
    type: Literal["tool"]
    state: Streaming | Running | Finished


class OtherPart(BaseModel):
    """The parts the script doesn't read."""

    type: Literal["text", "reasoning"]


class UserMessage(BaseModel):
    type: Literal["user"]
    id: str
    text: str


class AssistantMessage(BaseModel):
    type: Literal["assistant"]
    id: str
    content: list[ToolPart | OtherPart]

    def tool_calls(self) -> list[Streaming | Running | Finished]:
        return [part.state for part in self.content if isinstance(part, ToolPart)]

    def script_runs(self) -> int:
        """How many of the step's calls, in any state, run this script."""
        return sum(call.script is ScriptUse.RUNS for call in self.tool_calls())


class OtherMessage(BaseModel):
    """The message types the script doesn't read."""

    type: Literal[
        "agent-switched",
        "model-switched",
        "location-switched",
        "synthetic",
        "system",
        "skill",
        "shell",
        "compaction",
        "idle",
    ]
    id: str


# OpenCode's message and part types are closed sets, so a message that matches none of
# them, such as a tool call in a state its schema doesn't have, fails instead of being
# read as one the script skips.
Message = UserMessage | AssistantMessage | OtherMessage


class CommandPrompt(BaseModel):
    """The user message /split puts in the session: the command file's body."""

    model_config = ConfigDict(frozen=True)

    body: str

    @classmethod
    def from_command_file(cls, text: str) -> CommandPrompt:
        if text.startswith("---\n"):
            text = text.split("\n---\n", 1)[1]
        return cls(body=text.strip())

    def matches(self, text: str) -> bool:
        """Whether a user message is /split, with or without arguments.

        OpenCode (v2.4) expands a command without $ARGUMENTS or $1 in its body to the body,
        or, given arguments, to the body, a blank line and the arguments.
        """
        return text == self.body or text.startswith(self.body + "\n\n")


class ConfigDocument(BaseModel):
    """A config file OpenCode read, such as opencode.json, with the commands it defines."""

    type: Literal["document"]
    path: Path | None = None
    commands: dict[str, Any] = Field({}, validation_alias=AliasPath("info", "commands"))


class ConfigDirectory(BaseModel):
    """A directory OpenCode reads command files from, as commands/<name>.md."""

    type: Literal["directory"]
    path: Path


class ConfigSources(
    RootModel[
        list[Annotated[ConfigDocument | ConfigDirectory, Field(discriminator="type")]]
    ]
):
    """OpenCode's config sources for one directory, lowest to highest priority."""

    def command_file(self, name: str) -> Path:
        """The file of /name's highest-priority definition."""
        for source in reversed(self.root):
            match source:
                case ConfigDocument(commands=commands) if name in commands:
                    raise RuntimeError(
                        f"/{name} is defined in {source.path}; mux-split reads only commands/{name}.md"
                    )
                case ConfigDirectory():
                    file = source.path / "commands" / f"{name}.md"
                    if file.is_file():
                        return file
        raise RuntimeError(
            f"OpenCode has no commands/{name}.md for this session's directory"
        )


class SessionLocation(BaseModel):
    directory: Path = Field(validation_alias=AliasPath("location", "directory"))


def command_prompt(
    shell: ShellClient, *, opencode: Path, session_id: str
) -> CommandPrompt:
    """/split as OpenCode expands it in the session: the command file OpenCode's config
    discovery finds for the session's directory."""
    session = run_json(
        shell, [str(opencode), "api", "get", f"/api/session/{session_id}"]
    )
    directory = SessionLocation.model_validate(session["data"]).directory
    # In the path: `opencode api get` ignores query parameters given with --param.
    query = urllib.parse.urlencode({"location[directory]": str(directory)})
    sources = ConfigSources.model_validate(
        run_json(shell, [str(opencode), "api", "get", f"/api/config?{query}"])
    )
    return CommandPrompt.from_command_file(sources.command_file("split").read_text())


def fork_boundary(messages: Iterable[Message], prompt: CommandPrompt) -> str:
    """The ID of the /split message that started this run, so the fork stops before it.

    messages are the session's, newest first, read only as far as needed. This run is the
    one running call of this script; its /split message is the nearest user message
    before it with the command's text. A call of this script in between means that
    message started an earlier run.
    """
    standalone = "run it as `mux-split split` on its own, as /split shows"
    this_run = None
    for message in messages:
        match message:
            case AssistantMessage() if this_run is None:
                running = [c for c in message.tool_calls() if isinstance(c, Running)]
                if any(call.script is ScriptUse.RUNS for call in running):
                    if message.script_runs() > 1:
                        raise RuntimeError(
                            f"more than one mux-split split call in one step; {standalone}, once"
                        )
                    this_run = message.id
                elif any(call.script is ScriptUse.NAMES for call in running):
                    raise RuntimeError(
                        f"mux-split split ran inside another command; {standalone}"
                    )
            case AssistantMessage() if message.script_runs():
                raise RuntimeError(
                    "an earlier mux-split split run came after the last /split message; run /split again"
                )
            case UserMessage() if this_run is not None and prompt.matches(message.text):
                return message.id
    if this_run is None:
        raise RuntimeError(
            "no running mux-split split call in this session; run it through /split"
        )
    raise RuntimeError("no /split message before this run in the session")


# --- OpenCode sessions ------------------------------------------------------------------


class OpenCodeClient(BaseModel):
    model_config = ConfigDict(frozen=True)

    program: Path
    server: AnyHttpUrl | None = None

    def command(self, *args: str) -> list[str]:
        argv = [str(self.program)]
        if self.server is not None:
            argv += ["--server", str(self.server)]
        return [*argv, *args]


class Fork(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    directory: Path = Field(validation_alias=AliasPath("location", "directory"))


class MessagePage(BaseModel):
    # Each message is parsed only when it is read, so history stops parsing at the
    # boundary as well as fetching.
    data: list[dict[str, Any]]
    next: str | None = Field(None, validation_alias=AliasPath("cursor", "next"))


def history(
    shell: ShellClient, *, opencode: Path, session_id: str
) -> Iterator[Message]:
    """The session's messages, newest first, fetched a page at a time as they are read."""
    message = TypeAdapter(Message)
    # In the path: `opencode api get` ignores query parameters given with --param.
    query = {"order": "desc"}
    while True:
        path = f"/api/session/{session_id}/message?{urllib.parse.urlencode(query)}"
        page = MessagePage.model_validate(
            run_json(shell, [str(opencode), "api", "get", path])
        )
        for raw in page.data:
            yield message.validate_python(raw)
        if not page.next or not page.data:
            return
        query = {"cursor": page.next}


def fork_session(
    shell: ShellClient,
    *,
    opencode: Path,
    parent_id: str,
    before: str | None,
    server: AnyHttpUrl | None = None,
) -> Fork:
    """Forks the session before the message `before`, or all of it."""
    body = json.dumps({"before": before} if before else {})
    path = f"/api/session/{parent_id}/fork"
    reply = run_json(
        shell,
        OpenCodeClient(program=opencode, server=server).command(
            "api", "post", path, "--data", body
        ),
    )
    return Fork.model_validate(reply["data"])


def admit_message(
    shell: ShellClient,
    *,
    opencode: Path,
    fork: Fork,
    text: str,
    resume: bool,
    server: AnyHttpUrl | None = None,
) -> None:
    """Adds a user message to the fork. OpenCode admits it and returns without waiting
    for a reply; with resume false it starts no turn, and the fork reads the message
    with the next one."""
    body = json.dumps({"text": text, "resume": resume})
    path = f"/api/session/{fork.id}/prompt"
    run_json(
        shell,
        OpenCodeClient(program=opencode, server=server).command(
            "api", "post", path, "--data", body
        ),
    )
