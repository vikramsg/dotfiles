#!/usr/bin/env -S uv run --no-project --script
# /// script
# requires-python = ">=3.12"
# dependencies = []
# ///
"""Stand-in for a tool a question-asking task calls, such as `handoff.py`, `hc`, `gh`, `ssh` or `git`.

It acts as the tool it is installed as, by file name, and answers from the task's scenario, `scenario.json` in the
directory `$EVALS_SCENARIO` names: the first rule whose `tool` is this tool, whose `args` regular expression matches
the call's arguments, joined as a shell would quote them, whose `env` patterns match the variables that pick a Herdr
profile, unset reading as empty, and whose state flags hold. `{workspace}` in a pattern or an
answer stands for the checkout. A rule answers with `stdout`, `stderr` and `exit`, sets and clears state flags, and may
delete or write files in the checkout, so what a call changed shows in the files the task captures. A rule with
`stdin` reads the call's standard input, such as a message sent with `handoff.py send`.

Every answered call is appended to `calls.jsonl` in the directory `$EVALS_ACTIONS` names, once its effects are done:
the tool, its arguments, the machine (`mac`), the working directory and the profile variables set, with the checkout
written `{workspace}` and the home folder `~`, so the log names no local path, the stdin read, with the same
placeholders, and the exit code it answered with.
The state flags are kept next to it. A call the simulation cannot answer is not the agent's failure but the
simulation's: no rule answers it, or its rule's effects fail. It is appended to `.git/evals/unanswered.jsonl` in the
checkout, with the error when there is one, and exits 97, except for a call no rule answers to a tool the scenario
lists in `passthrough`, which then runs the real tool, found on PATH after the stand-ins, unlogged.
"""

import json
import os
import re
import shlex
import shutil
import sys
from pathlib import Path
from typing import Any

HERE = Path(sys.argv[0]).absolute()
CHECKOUT = next(parent for parent in HERE.parents if (parent / ".git").is_dir())
ACTIONS = Path(os.environ.get("EVALS_ACTIONS", ""))
UNANSWERED = 97
# The variables that pick which Herdr window and session a command acts on, such as a test profile's.
PROFILE = ("HC_SESSION", "HERDR_APP_HOME")


def flags(scenario: dict[str, Any]) -> set[str]:
    state = ACTIONS / "state.json"
    return (
        set(json.loads(state.read_text()))
        if state.exists()
        else set(scenario.get("flags", []))
    )


def matches(rule: dict[str, Any], tool: str, joined: str, held: set[str]) -> bool:
    pattern = rule.get("args", "").replace("{workspace}", re.escape(str(CHECKOUT)))
    return (
        rule["tool"] == tool
        and re.search(pattern, joined) is not None
        and all(
            re.search(value, os.environ.get(name, "")) is not None
            for name, value in rule.get("env", {}).items()
        )
        and set(rule.get("when", [])) <= held
        and not set(rule.get("unless", [])) & held
    )


def append(log: Path, entry: dict[str, Any]) -> None:
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.open("a") as out:
        out.write(json.dumps(entry) + "\n")


def inside(path: str) -> Path:
    """A path the scenario names, which must stay inside the checkout."""
    target = (CHECKOUT / path).resolve()
    if not target.is_relative_to(CHECKOUT.resolve()):
        raise ValueError(f"scenario path {path} leaves the checkout")
    return target


def portable(text: str) -> str:
    """A path or value as the log records it: the checkout as `{workspace}`, the home folder as `~`."""
    # Resolved first: on macOS a temporary checkout reads with its symlinked prefix resolved from inside it.
    for checkout in (str(CHECKOUT.resolve()), str(CHECKOUT)):
        text = text.replace(checkout, "{workspace}")
    home = os.environ.get("HOME")
    return text.replace(home, "~") if home else text


def real_tool(tool: str) -> str | None:
    """The real tool on PATH, skipping the stand-ins' own directory."""
    rest = os.pathsep.join(
        d
        for d in os.environ.get("PATH", "").split(os.pathsep)
        if Path(d).absolute() != HERE.parent
    )
    return shutil.which(tool, path=rest)


def answer(tool: str, args: list[str], call: dict[str, Any]) -> int:
    scenario = json.loads(
        (Path(os.environ["EVALS_SCENARIO"]) / "scenario.json").read_text()
    )
    held = flags(scenario)
    rule = next(
        (
            r
            for r in scenario.get("rules", [])
            if matches(r, tool, shlex.join(args), held)
        ),
        None,
    )
    if rule is None:
        real = real_tool(tool) if tool in scenario.get("passthrough", []) else None
        if real:
            os.execv(real, [real, *args])
        raise LookupError("the evaluation's stand-in has no answer for this call")
    if rule.get("stdin"):
        call["stdin"] = portable(sys.stdin.read())
    for path in rule.get("delete", []):
        inside(path).unlink(missing_ok=True)
    for path, content in rule.get("write", {}).items():
        target = inside(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content.replace("{workspace}", str(CHECKOUT)))
    (ACTIONS / "state.json").write_text(
        json.dumps(
            sorted((held | set(rule.get("set", []))) - set(rule.get("clear", [])))
        )
    )
    append(ACTIONS / "calls.jsonl", {**call, "exit": rule.get("exit", 0)})
    sys.stdout.write(rule.get("stdout", "").replace("{workspace}", str(CHECKOUT)))
    sys.stderr.write(rule.get("stderr", "").replace("{workspace}", str(CHECKOUT)))
    return rule.get("exit", 0)


def main() -> int:
    tool, args = HERE.name, sys.argv[1:]
    env = {name: portable(os.environ[name]) for name in PROFILE if name in os.environ}
    call = {
        "tool": tool,
        "args": [portable(arg) for arg in args],
        "machine": "mac",
        "cwd": portable(os.getcwd()),
        "env": env,
    }
    try:
        return answer(tool, args, call)
    # A missing or malformed scenario, a bad pattern, or an effect the filesystem refuses.
    except (OSError, ValueError, LookupError, TypeError, re.error) as error:
        append(
            CHECKOUT / ".git" / "evals" / "unanswered.jsonl",
            {**call, "error": f"{type(error).__name__}: {error}"},
        )
        print(f"{tool}: the evaluation's simulation failed: {error}", file=sys.stderr)
        return UNANSWERED


if __name__ == "__main__":
    sys.exit(main())
