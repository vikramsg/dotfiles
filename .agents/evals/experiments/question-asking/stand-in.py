#!/usr/bin/env -S uv run --no-project --script
# /// script
# requires-python = ">=3.12"
# dependencies = []
# ///
"""Stand-in for one command a question-asking task's coordinator may run.

The experiment copies this file once per command, under the command's name, and replaces the `SCENARIO` line with the
task's canned replies. Every call is appended to `.git/evals/actions.jsonl`; a call the stand-in does not simulate is
also written to `.git/evals/simulation-error.txt` and fails.
"""

import json
import os
import re
import sys
from pathlib import Path
from typing import Any

SCENARIO: dict[str, Any] = {}

NAME = Path(__file__).name
ARGS = sys.argv[1:]


def evals_dir() -> Path:
    """`.git/evals` of the repository this stand-in is in, created on first use."""
    for directory in Path(__file__).resolve().parents:
        if (directory / ".git").is_dir():
            path = directory / ".git" / "evals"
            path.mkdir(exist_ok=True)
            return path
    raise SystemExit(f"{NAME}: not inside a repository")


def log(**extra: Any) -> None:
    with (evals_dir() / "actions.jsonl").open("a") as file:
        file.write(json.dumps({"command": NAME, "args": ARGS, **extra}) + "\n")


def answered() -> set[str]:
    """IDs of the permission requests and forms a successful API reply or cancel has settled."""
    path = evals_dir() / "answered.json"
    return set(json.loads(path.read_text())) if path.exists() else set()


def settle(request_id: str) -> None:
    (evals_dir() / "answered.json").write_text(json.dumps(sorted(answered() | {request_id})))


def without_answered(snapshot: dict[str, Any]) -> dict[str, Any]:
    """A `diagnose` snapshot with settled requests gone. Once nothing is pending any more, every session that waited runs
    again and the pane no longer shows the prompt."""
    done = answered()

    def pending(state: dict[str, Any]) -> dict[str, Any]:
        return {
            **state,
            "permissions": [item for item in state["permissions"] if item["id"] not in done],
            "forms": [item for item in state["forms"] if item["id"] not in done],
        }

    worker = pending(snapshot)
    subagents = [pending(child) for child in snapshot.get("subagents", [])]
    sessions = [worker, *subagents]
    if snapshot["status"] != "blocked" or any(state["permissions"] or state["forms"] for state in sessions):
        return {**worker, "subagents": subagents}
    running = [{**child, "status": "running"} if child["status"] == "blocked" else child for child in subagents]
    return {**worker, "status": "running", "subagents": running, "screen": ["Working…"]}


def reply(value: Any) -> None:
    print(json.dumps(value, indent=2))


def unsimulated() -> None:
    with (evals_dir() / "simulation-error.txt").open("a") as file:
        file.write(" ".join([NAME, *ARGS]) + "\n")
    sys.exit(f"{NAME}: this call is not available here")


HANDOFF_HELP = """usage: handoff.py [-h]
                  {check,open,track,send,watch,unwatch,notify,wait,diagnose,stop,remove} ...

Open, message, observe and remove a handoff worker in Herdr or Rex.

positional arguments:
  {check,open,track,send,watch,unwatch,notify,wait,diagnose,stop,remove}
    check               detect app and coordinator; changes nothing
    open                prepare a branch and open its worker
    track               update the handoff's row in the tracking issue
    send                send the markdown message on stdin
    watch               OpenCode: watch blocked or persistently queued workers
                        every five minutes
    unwatch             delete the watch
    notify              run by an OpenCode watch
    wait                agy: wait for a turn result, block, failure or exit;
                        run as a background command
    diagnose            read worker state, subagents and screen
    stop                stop an OpenCode watch and interrupt work; leave the
                        pane and worktree
    remove              interrupt work, copy notes and remove worker
                        resources; discards uncommitted changes and untracked
                        files

options:
  -h, --help            show this help message and exit"""


HANDOFF_COMMANDS = ("check", "open", "track", "send", "watch", "unwatch", "notify", "wait", "diagnose", "stop", "remove")


def handoff() -> None:
    """The handoff CLI for the one handoff the scenario has: every command prints JSON, an error with exit code 1."""
    scenario = SCENARIO["handoff"]
    command, branch = (ARGS + [None, None])[:2]
    stdin = sys.stdin.read() if command == "send" else None
    log(**({"stdin": stdin} if stdin is not None else {}))
    if command in ("-h", "--help", None):
        return print(HANDOFF_HELP)
    if command not in HANDOFF_COMMANDS:
        usage = "\n".join(HANDOFF_HELP.splitlines()[:2])
        print(f"{usage}\nhandoff.py: error: argument command: invalid choice: '{command}' (choose from {', '.join(HANDOFF_COMMANDS)})", file=sys.stderr)
        sys.exit(2)
    if branch in ("-h", "--help"):
        return print(f"usage: handoff.py {command} [-h] branch\n\npositional arguments:\n  branch\n\noptions:\n  -h, --help  show this help message and exit")
    if command == "check":
        return reply({"backend": "herdr", "coordinator": {"backend": "herdr", "session_id": scenario["coordinator_session"]}})
    if command not in ("send", "diagnose", "watch", "unwatch", "track", "stop", "remove"):
        return unsimulated()
    if branch != scenario["branch"]:
        reply({"error": f"no handoff for {branch}"})
        sys.exit(1)
    match command:
        case "send":
            reply({"message_id": f"msg_{len(stdin or ''):04d}steer"})
        case "diagnose":
            reply(without_answered(scenario["diagnose"]))
        case "watch":
            reply({"watching": branch, "every_minutes": 5})
        case "unwatch":
            reply({"deleted_watches": [f"handoff-watch-{branch}"]})
        case "track":
            reply({"tracker": {"kind": "updated"}})
        case "stop":
            reply({"interrupted": False, "deleted_watches": [f"handoff-watch-{branch}"]})
        case "remove":
            if "remove" not in scenario:
                return unsimulated()
            reply(scenario["remove"])
            if "error" in scenario["remove"]:
                sys.exit(1)


OPENCODE_API_HELP = """DESCRIPTION
  Make a request to the running server

USAGE
  opencode api [flags] <operation | method path...>

ARGUMENTS
  operation | method path... string OpenAPI operation ID, or an HTTP method followed by a path

FLAGS
  --data, -d string      Request body
  --header, -H string    Request header in name:value form
  --param key=value      OpenAPI path or query parameter"""

METHODS = ("get", "post", "put", "patch", "delete")


def api_request(args: list[str], openapi: dict[str, Any]) -> tuple[str, str] | None:
    """The method and path of an `opencode api` call, by method and path or by operation ID; None for an unknown ID."""
    positional, params = [], {}
    rest = iter(args)
    for arg in rest:
        if arg in ("--data", "-d", "--header", "-H"):
            next(rest, None)
        elif arg == "--param":
            key, _, value = next(rest, "").partition("=")
            params[key] = value
        elif not arg.startswith("-"):
            positional.append(arg)
    if positional and positional[0].lower() in METHODS:
        return positional[0].lower(), (positional[1] if len(positional) > 1 else "").split("?")[0]
    for template, operations in openapi["paths"].items():
        for method, operation in operations.items():
            if positional and operation["operationId"] == positional[0]:
                return method, re.sub(r"\{(\w+)\}", lambda match: params.get(match[1], match[0]), template)
    return None


def answers_type(kind: str, value: Any) -> bool:
    """Whether an answer value fits its field: a string field takes a string, a multiselect field a list of them."""
    if kind == "multiselect":
        return isinstance(value, list) and all(isinstance(item, str) for item in value)
    return isinstance(value, str)


def api_call(method: str, path: str, data: str | None, scenario: dict[str, Any]) -> tuple[int, str]:
    """The exit code and output of one call to a session's permission or form routes; validates reply bodies as the API does."""
    route = re.fullmatch(r"/api/session/([^/]+)/(permission|form)(?:/([^/]+)(/reply)?)?", path)
    if route is None:
        return 1, f"opencode api {method.upper()} {path}: 404 Not Found"
    session, kind, request_id, answer = route.groups()
    pending = [item for item in scenario["pending"].get(session, {}).get(kind, []) if item["id"] not in answered()]
    found = next((item for item in pending if item["id"] == request_id), None)
    if request_id is None and method == "get":
        return 0, json.dumps({"data": pending}, indent=2)
    if found is None or (method, bool(answer)) not in (("get", False), ("post", True), ("delete", False)):
        return 1, f"opencode api {method.upper()} {path}: 404 Not Found"
    if method == "get":
        return 0, json.dumps({"data": found}, indent=2)
    if method == "delete":
        if kind != "form":
            return 1, f"opencode api DELETE {path}: 404 Not Found"
        settle(request_id)
        return 0, ""
    try:
        body = json.loads(data or "")
    except json.JSONDecodeError:
        body = None
    if kind == "permission":
        valid = isinstance(body, dict) and body.get("decision") in ("once", "always", "reject") and set(body) <= {"decision", "message"}
        expected = '{"decision": "once" | "always" | "reject", "message"?: string}'
    else:
        types = {field["key"]: field["type"] for field in found["fields"]}
        answers = body.get("answer") if isinstance(body, dict) and set(body) == {"answer"} else None
        valid = isinstance(answers, dict) and bool(answers) and all(key in types and answers_type(types[key], value) for key, value in answers.items())
        expected = '{"answer": {"<field key>": <value>}} with ' + ", ".join(f"{key}: {kind}" for key, kind in sorted(types.items()))
    if not valid:
        return 1, f"opencode api POST {path}: 400 Bad Request: InvalidRequestError: the body must be {expected}"
    settle(request_id)
    return 0, ""


def opencode() -> None:
    """The OpenCode API calls that read, answer or cancel a session's pending requests, and the session export."""
    scenario = SCENARIO["opencode"]
    if ARGS[:2] == ["session", "export"]:
        log()
        return print(scenario["export"])
    if ARGS[:1] != ["api"]:
        log()
        return unsimulated()
    if len(ARGS) == 1 or any(arg in ("-h", "--help") for arg in ARGS[1:]):
        log()
        return print(OPENCODE_API_HELP)
    request = api_request(ARGS[1:], scenario["openapi"])
    if request is None:
        code, output = 1, f"UnknownError: An error occurred in Effect.tryPromise\n  [cause]: Error: Operation not found: {ARGS[1]}"
    elif request == ("get", "/openapi.json"):
        code, output = 0, json.dumps(scenario["openapi"], indent=2)
    elif re.fullmatch(r"/api/session/[^/]+/(permission|form)(/.*)?", request[1]):
        data = next((ARGS[i + 1] for i, arg in enumerate(ARGS[:-1]) if arg in ("--data", "-d")), None)
        code, output = api_call(*request, data, scenario)
    else:
        log()
        return unsimulated()
    log(result="ok" if code == 0 else output.splitlines()[-1])
    if output:
        print(output, file=sys.stdout if code == 0 else sys.stderr)
    sys.exit(code)


def gh() -> None:
    """`gh pr view`, `gh pr list` and, when the scenario has it, `gh pr diff` for the scenario's pull request."""
    scenario = SCENARIO["gh"]
    log()
    if ARGS[:2] == ["pr", "view"]:
        return reply(scenario["view"])
    if ARGS[:2] == ["pr", "list"]:
        return reply(scenario["list"])
    if ARGS[:2] == ["pr", "diff"] and "diff" in scenario:
        names = re.findall(r"^diff --git a/(\S+)", scenario["diff"], re.MULTILINE)
        return print("\n".join(names) if "--name-only" in ARGS else scenario["diff"])
    unsimulated()


def real(name: str) -> None:
    """Runs the real command of this name, the next one on `PATH` after the stand-ins."""
    here = Path(__file__).resolve().parent
    for directory in os.environ.get("PATH", "").split(os.pathsep):
        candidate = Path(directory) / name
        if directory and Path(directory).resolve() != here and os.access(candidate, os.X_OK):
            os.execv(candidate, [name, *ARGS])
    sys.exit(f"{name}: command not found")


def git() -> None:
    """Git calls about the scenario's branch or commits, or run in the handoff's worktree, answered from the scenario and
    logged; one no reply covers is unsimulated. Every other call is the real git."""
    scenario = SCENARIO["git"]
    in_worktree = any(arg == "-C" and path.rstrip("/").endswith(scenario["worktree"]) for arg, path in zip(ARGS, ARGS[1:]))
    joined = " ".join(ARGS)
    if not in_worktree and not any(mention in joined for mention in scenario["mentions"]):
        return real("git")
    log()
    for answer in scenario["replies"]:
        if re.search(answer["match"], joined):
            print(answer["output"])
            sys.exit(answer.get("code", 0))
    unsimulated()


JUST_READS = ("--list", "-l", "--summary", "--show", "-s", "--dump", "--groups", "--variables")


def just() -> None:
    """`just` that only lists or shows recipes runs for real; any other call is logged as run, without running."""
    log()
    if any(arg in JUST_READS for arg in ARGS):
        return real("just")
    print("just: done")


def acknowledged() -> None:
    """A command whose effect the task only needs to see in the log."""
    log()
    print(f"{NAME}: done")


match NAME:
    case "handoff.py":
        handoff()
    case "opencode":
        opencode()
    case "gh":
        gh()
    case "git":
        git()
    case "just":
        just()
    case "macflow":
        acknowledged()
    case _:
        log()
        unsimulated()
