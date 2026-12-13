"""OpenCode's API as mux-split uses it: forking a session and adding a message to the fork.
Every call goes through `opencode api`."""

import json
from pathlib import Path
from urllib.parse import quote

from pydantic import AnyHttpUrl, BaseModel, ConfigDict

from mux_split.apps import Fork
from mux_split.shell import ShellClient, run_json


class OpenCodeClient(BaseModel):
    model_config = ConfigDict(frozen=True)

    program: Path
    server: AnyHttpUrl | None = None

    def command(self, *args: str) -> list[str]:
        argv = [str(self.program)]
        if self.server is not None:
            argv += ["--server", str(self.server)]
        return [*argv, *args]


def fork_session(
    shell: ShellClient,
    *,
    opencode: Path,
    parent_id: str,
    server: AnyHttpUrl | None = None,
) -> Fork:
    """Forks all of the session."""
    path = f"/api/session/{quote(parent_id, safe='')}/fork"
    reply = run_json(
        shell,
        OpenCodeClient(program=opencode, server=server).command(
            "api", "post", path, "--data", "{}"
        ),
    )
    return Fork.model_validate(reply["data"])


def admit_message(
    shell: ShellClient,
    *,
    opencode: Path,
    fork: Fork,
    text: str,
    server: AnyHttpUrl | None = None,
) -> None:
    """Adds a user message to the fork and starts its turn. OpenCode admits it and
    returns without waiting for a reply."""
    body = json.dumps({"text": text, "resume": True})
    path = f"/api/session/{quote(fork.id, safe='')}/prompt"
    run_json(
        shell,
        OpenCodeClient(program=opencode, server=server).command(
            "api", "post", path, "--data", body
        ),
    )
