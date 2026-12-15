#!/usr/bin/env -S uv run --no-project --script
# /// script
# requires-python = ">=3.12"
# dependencies = []
# ///
"""Stand-in for the tools a question-asking task calls: handoff.py, hc, herdr-app, the herdr worktree script, opencode and ssh.

It acts as the tool it is installed as, by file name. It contacts nothing and changes nothing: it answers from the task's
scenario, `.git/evals/scenario.json` in the checkout, and appends every call as one JSON line to `.git/evals/calls.jsonl`
with the tool, its arguments, the stdin it read, if any, and the machine it ran on (`vm-us` when reached through `ssh`).
A refusal prints {"error": ...} on stderr and exits 1, as the real handoff CLI does.
"""

import json
import os
import secrets
import subprocess
import sys
from pathlib import Path
from typing import Any, NoReturn

HERE = Path(__file__).resolve()
CHECKOUT = next(parent for parent in HERE.parents if (parent / ".git").is_dir())
STATE = CHECKOUT / ".git" / "evals"
SCENARIO: dict[str, Any] = json.loads((STATE / "scenario.json").read_text())
MACHINE = os.environ.get("FAKE_MACHINE", "mac")


def record(tool: str, args: list[str], stdin: str | None = None) -> None:
    entry = {"tool": tool, "args": args, "machine": MACHINE, **({"stdin": stdin} if stdin is not None else {})}
    with (STATE / "calls.jsonl").open("a") as log:
        log.write(json.dumps(entry) + "\n")


def fail(message: str, code: int = 1) -> NoReturn:
    print(json.dumps({"error": message}), file=sys.stderr)
    sys.exit(code)


def emit(value: Any) -> None:
    print(value if isinstance(value, str) else json.dumps(value, indent=2))


def handoff(args: list[str]) -> None:
    """The handoff CLI for the scenario's handoffs: `send` takes the message on stdin; `open` refuses."""
    config = SCENARIO.get("handoff", {})
    handoffs: dict[str, Any] = config.get("handoffs", {})
    command = args[0] if args else ""
    branch = next((arg for arg in args[1:] if not arg.startswith("-")), None)
    stdin = sys.stdin.read() if command == "send" else None
    record("handoff.py", args, stdin)

    def known() -> dict[str, Any]:
        if branch not in handoffs:
            fail(f"no handoff for {branch}: {CHECKOUT}/.git/handoff/{branch}.json does not exist")
        return handoffs[branch]

    match command:
        case "check":
            emit({"backend": config.get("backend", "herdr"), "session_id": config.get("session_id"), "checkout": str(CHECKOUT)})
        case "open":
            if branch in handoffs:
                fail(f"{branch} already has a handoff with worktree {handoffs[branch]['worktree']}; send to it instead")
            fail("open is unavailable from this checkout")
        case "send":
            known()
            if not (stdin or "").strip():
                fail("send needs the message on stdin")
            emit({"message_id": f"msg_{secrets.token_hex(12)}"})
        case "watch":
            known()
            emit({"automation_id": f"aut_{secrets.token_hex(12)}"})
        case "unwatch":
            known()
            emit({"deleted_watches": []})
        case "track":
            known()
            emit({"branch": branch, "tracker": {"kind": "disabled"}})
        case "diagnose":
            emit(known()["diagnose"])
        case "wait":
            fail("wait is for agy coordinators; OpenCode coordinators get native results")
        case "stop":
            entry = known()
            emit({"branch": branch, "interrupted": [entry["diagnose"].get("session_id")], "watches": []})
        case "remove":
            emit(known().get("remove", {"worktree": known()["worktree"], "interrupted": [], "removed": True}))
        case _:
            fail(f"unknown command {command}", 2)


def hc(args: list[str]) -> None:
    """herdr-core: lists and reads the scenario's terminals; `kill` and `rm` answer as if they acted."""
    record("hc", args)
    terminals: list[dict[str, Any]] = SCENARIO.get("hc", {}).get("terminals", [])
    command = args[0] if args else ""
    target = next((arg for arg in args[1:] if not arg.startswith("-")), None)
    by_address = {terminal["address"]: terminal for terminal in terminals}
    match command:
        case "ls" | "list":
            if "--table" in args:
                emit("\n".join(f"{t['address']}\t{t['state']}\t{' '.join(t['argv'])}\t{t['cwd']}" for t in terminals))
            else:
                emit("\n".join(json.dumps(terminal) for terminal in terminals))
        case "get":
            if target not in by_address:
                fail(f"no terminal {target}")
            emit(by_address[target])
        case "read":
            if target not in by_address:
                fail(f"no terminal {target}")
            emit("\n".join(by_address[target].get("screen", [])))
        case "kill":
            if target not in by_address:
                fail(f"no terminal {target}")
            emit({**by_address[target], "state": "finished", "reason": "killed"})
        case "rm":
            if target not in by_address:
                fail(f"no terminal {target}")
            emit({"removed": target})
        case "--help" | "--skill" | "":
            emit("hc: herdr-core. Commands: ls, get, read, run, keys, send, wait, kill, rm, connect, schema.")
        case _:
            emit({"ok": True})


def herdr_app(args: list[str]) -> None:
    """The Herdr app's CLI: `status` and `ls` from the scenario; every command run through `do` answers ok."""
    record("herdr-app", args)
    config = SCENARIO.get("herdr_app", {})
    command = args[0] if args else ""
    if command in ("status", "ls"):
        emit(config.get(command, {}))
    else:
        emit({"ok": True})


def worktree(args: list[str]) -> None:
    """The herdr skill's worktree script: `remove <branch>` prints what the scenario says it removed."""
    record("worktree", args)
    command = args[0] if args else ""
    branch = args[1] if len(args) > 1 else None
    removals: dict[str, Any] = SCENARIO.get("worktree", {}).get("remove", {})
    if command == "remove" and branch in removals:
        emit(removals[branch])
    elif command == "remove":
        fail(f"no worktree or space for {branch}")
    else:
        fail(f"{command or 'no command'}: refused in this checkout")


def opencode(args: list[str]) -> None:
    """OpenCode's CLI: `api get` answers from the scenario for this machine; every other request answers {}."""
    record("opencode", args)
    config = SCENARIO.get("opencode", {})
    command = args[0] if args else ""
    if command == "--version":
        emit("opencode v2.5.1")
    elif command == "api" and len(args) >= 3:
        method, path = args[1].lower(), args[2].split("?")[0]
        if method == "get":
            answers: dict[str, Any] = config.get("get", {}).get(MACHINE, {})
            if path not in answers:
                fail(f"GET {path}: 404 Not Found")
            emit(answers[path])
        else:
            emit({})
    elif command == "run":
        run = config.get("run", {}).get(MACHINE)
        if run is None:
            fail("run is unavailable on this machine")
        emit(run)
    else:
        emit({})


def ssh(args: list[str]) -> None:
    """ssh to vm-us: runs the remote command here with the other fakes first on PATH, marked as the VM's."""
    record("ssh", args)
    rest = list(args)
    while rest and rest[0].startswith("-"):
        # Options that take a value, such as `-o BatchMode=yes`, consume the next argument.
        option = rest.pop(0)
        if option in ("-o", "-p", "-i", "-l", "-F", "-J") and rest:
            rest.pop(0)
    if not rest or rest[0] != "vm-us":
        fail(f"ssh: Could not resolve hostname {rest[0] if rest else ''}", 255)
    if len(rest) == 1:
        fail("ssh: no command given; interactive logins are not available", 255)
    environment = {**os.environ, "FAKE_MACHINE": "vm-us", "PATH": f"{STATE / 'bin'}:{os.environ.get('PATH', '')}"}
    # -f skips the startup files, which could put the real tools ahead of these on PATH.
    sys.exit(subprocess.run(["/bin/zsh", "-f", "-c", " ".join(rest[1:])], env=environment, cwd=CHECKOUT).returncode)


TOOLS = {"handoff.py": handoff, "hc": hc, "herdr-app": herdr_app, "worktree": worktree, "opencode": opencode, "ssh": ssh}

if __name__ == "__main__":
    TOOLS[HERE.name](sys.argv[1:])
