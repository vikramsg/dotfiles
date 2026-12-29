"""In-process CLI peers for the explicit subprocess runner."""

import json
from subprocess import CompletedProcess
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qs

from handoff.runtime import Env, run_process

if TYPE_CHECKING:
    from pathlib import Path


def _herdr(state: dict[str, Any], args: list[str], stdin: str | None) -> str | dict[str, Any]:
    terminals = state.setdefault("terminals", {})
    doc = state.setdefault("doc", {"version": 0, "value": {"spaces": []}})
    match args:
        case ["connect"]:
            assert stdin is not None
            call = json.loads(stdin.splitlines()[-1])
            reply: dict[str, Any] = {"id": call["id"], "result": doc}
            if call["method"] == "doc.set":
                params = call["params"]
                if concurrent := state.pop("concurrent_space", None):
                    doc["value"]["spaces"].append(concurrent)
                    doc["version"] += 1
                    reply = {"id": call["id"], "error": {"data": {"kind": "conflict"}}}
                else:
                    assert doc["version"] == params["version"]
                    doc.update(value=params["value"], version=doc["version"] + 1)
            return json.dumps(reply)
        case ["run", *_]:
            assert "--bg" in args
            assert "--no-parent" in args
            number = state["next_terminal"] = state.get("next_terminal", 0) + 1
            address = f"terminal-{number}"
            terminals[address] = {"state": "live", "argv": args[args.index("--") + 1 :]}
            return {"address": address}
        case ["get", terminal, "--json"]:
            return terminals.get(terminal, "missing")
        case ["read", terminal, *_] if terminal in terminals:
            return "worker screen\n"
        case ["kill", terminal] if terminal in terminals:
            terminals[terminal]["state"] = "finished"
        case ["rm", terminal] if terminal in terminals:
            del terminals[terminal]
        case ["get" | "read" | "kill" | "rm", *_]:
            return "missing"
        case _:
            raise AssertionError(args)
    return ""


def _rex(state: dict[str, Any], args: list[str]) -> str | dict[str, Any]:
    blocks = state.setdefault("blocks", {"anchor": "coordinator"})
    match args:
        case ["block", "inspect", block, "--json"]:
            return (
                {"session_id": "rex-session", "block": {"window_id": blocks[block]}} if block in blocks else "missing"
            )
        case ["window", "new", "-s", "rex-session", *_]:
            assert "--focus=false" in args
            assert "--shell" in args
            blocks["worker"] = "worker-window"
            return {"window_id": "worker-window", "block_ids": ["worker"]}
        case ["split", "-s", "rex-session", "-b", "worker", "--split=right", *_]:
            assert "--focus=false" in args
            blocks["review"] = "worker-window"
            return {"block_ids": ["review"]}
        case ["block", "call", "-b", block, "process"]:
            return {"last_exit": state.get("exits", {}).get(block)}
        case ["block", "close", "-s", "rex-session", "-w", "worker-window", block]:
            del blocks[block]
        case ["window", "close", window]:
            state["blocks"] = {block: owner for block, owner in blocks.items() if owner != window}
        case ["capture", "-b", "worker", "--trim"]:
            return "Rex screen"
        case _:
            raise AssertionError(args)
    return ""


def _opencode(state: dict[str, Any], method: str, path: str, body: dict[str, Any]) -> str | dict[str, Any]:
    sessions = state.setdefault("sessions", {"coordinator": {"id": "coordinator", "time": {}}})
    route, _, query = path.partition("?")
    match method, route.split("/")[2:]:
        case "post", ["session"]:
            sid = f"session-{len(sessions)}"
            sessions[sid] = {"id": sid, "time": {}, **body}
            return {"data": {"id": sid}}
        case "get", ["session"]:
            parent = parse_qs(query)["parentID"][0]
            return {"data": [s for s in sessions.values() if s.get("parentID") == parent]}
        case "get", ["session", "active"]:
            return {"data": {sid: {} for sid in state.get("active", [])}}
        case "post", ["experimental", "session", _, "wait"]:
            return ""
        case _, ["session", sid, *action] if sid in sessions:
            payload = parse_qs(query, keep_blank_values=True) if method == "delete" and action[:1] == ["form"] else body
            return _session(state, sessions[sid], method, action, payload)
        case _, ["session", _, *_]:
            return "missing"
    raise AssertionError((method, path))


def _session(
    state: dict[str, Any], session: dict[str, Any], method: str, action: list[str], body: dict[str, Any]
) -> str | dict[str, Any]:
    match method, action:
        case "get", []:
            return {"data": session}
        case "get", ["inbox" | "permission" | "form" | "message" as field]:
            return {"data": session.get(field, [])}
        case "post", ["model"] if state.get("deny_model"):
            return "denied"
        case "post", ["model" | "move"]:
            session.update(body)
        case "post", ["prompt"]:
            prompts = state.setdefault("prompts", [])
            prompts.append((session["id"], body["text"]))
            message = {"id": f"message-{len(prompts)}"}
            session.setdefault("inbox", []).append(message)
            if state.get("auto_reply"):
                complete(session, state["auto_reply"])
            return {"data": message}
        case "delete", ["inbox", message]:
            session["inbox"] = [item for item in session.get("inbox", []) if item["id"] != message]
        case ("post", ["permission" | "form", request, "reply"]) | ("delete", ["form", request]):
            state["reply"] = request, body
        case "post", ["interrupt"]:
            return {"interrupted": _interrupt(state, session["id"])}
        case _:
            raise AssertionError((method, action))
    return ""


def _interrupt(state: dict[str, Any], sid: str) -> bool:
    active = state.setdefault("active", [])
    state.setdefault("interrupted", []).append(sid)
    if sid not in active:
        return False
    active.remove(sid)
    return True


def run_peer(
    state: dict[str, Any], argv: list[str], env: Env, cwd: Path | None, stdin: str | None
) -> CompletedProcess[str]:
    """Execute real Git and simulate the terminal, session and PR commands."""
    match argv:
        case ["git", *_]:
            return run_process(argv, env, cwd, stdin)
        case ["gh", "pr", "view", number, *_]:
            data = state["prs"][number]
        case ["gh", "pr", "list", "--head", branch, *_]:
            data = [pr for pr in state.get("prs", {}).values() if pr["headRefName"] == branch]
        case ["hc", *args]:
            data = _herdr(state, args, stdin)
        case ["rex", *args]:
            data = _rex(state, args)
        case ["opencode", "api", method, path, *body]:
            data = _opencode(state, method, path, json.loads(body[1]) if body else {})
        case _:
            raise AssertionError(argv)
    if data == "missing":
        return CompletedProcess(argv, 1, '{"_tag":"SessionNotFoundError"}', "not_found")
    if data == "denied":
        return CompletedProcess(argv, 1, "", "model not available")
    return CompletedProcess(argv, 0, data if isinstance(data, str) else json.dumps(data), "")


def complete(session: dict[str, Any], report: str) -> None:
    """Simulate successful OpenCode execution of the queued input."""
    idle = session["time"].get("idle", 0) + 2
    session.update(time={"idle": idle, "busy": idle - 1}, outcome="succeeded", inbox=[])
    session["message"] = [
        {"finish": "stop", "time": {"completed": idle - 1}, "content": [{"type": "text", "text": report}]}
    ]


def unexpected_pause(seconds: float) -> None:
    """Fail a test if it enters a polling loop unexpectedly."""
    raise AssertionError(f"unexpected pause for {seconds}s")
