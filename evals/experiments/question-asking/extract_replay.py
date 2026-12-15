#!/usr/bin/env -S uv run --no-project --script
# /// script
# requires-python = ">=3.12"
# ///
"""Cut each question-asking case's conversation out of OpenCode session exports, up to its decision turn, and check
how each context variant renders into it.

`extract` reads a local cases file and the exports and writes one replay per case plus a check report into an output
directory, which must be git-ignored: replays hold private conversation text and are never committed. A replay starts
at the last compaction before the decision (its summary first) and ends just before the decision message. Reasoning
parts are dropped. Wherever a tool output shows text of the handoff skill or its references, read from the main
checkout, that portion becomes a `handoff` segment: the operation that produced it (the skill body, a `read` range,
a grep, a `cat`, a `sed` range, a `head`) and the commit it was read at. Each variant's text is rendered into it at
replay time; everything around it stays as it was. Secrets, email addresses and employer identifiers are replaced,
and OpenCode and Claude IDs become stable synthetic ones.

Each assistant message is one model step, with its text and tool calls in OpenCode's order. A tool call keeps its
(synthetic) `toolu_` ID, the name the model saw (`mcp__opencode__<tool>`) and its result as the model received it,
matched by ID in the Claude Code transcripts: a failed call's error as the JSON the model saw, and a screenshot's
blocks after the text. A screenshot is included only once its hash is marked `ok` in `images-reviewed.json` in the
output directory; any other is withheld and written to `images-to-review/`.

`extract` also writes each case's native replay to `native/`: the messages of the request the decision step answered,
as Claude Code logged it, without thinking and without its first environment message, which the trial's own replaces.
Messages Claude Code stored are used as stored; the rest come from the cut, which must be used up exactly. Every
mention of the main checkout is written as its absolute path, the replay's one `workspacePaths` entry. Messages
it sent as `system`, such as a user message that arrived while the agent worked, stay `system`. A handoff portion
becomes a text segment naming the fixture file and how its text is shown:

  {file, form: "body"}                                 the skill tool's content: front matter dropped, trimmed
  {file, form: "whole"}                                the file as `cat` prints it
  {file, read: {offset?, limit?}}                      OpenCode's `read` output, headed with the workspace's file
  {file, search: {pattern, caseSensitive}}             OpenCode's `grep` output for one file, headed the same way
  {file, grep: {pattern, syntax, ignoreCase, lineNumbers, after}, head?}   `grep [-E] [-i] [-n] [-A after]`, then `head`
  {file, lines: {start, end}}                          `sed -n start,endp`

When the decision comes partway through a turn, `extract` also writes a turn-start cut: the history up to the message
that started the turn, with the turn's own steps held apart, and the case's `decision_state`, the facts those steps
established that a turn-start trial must establish itself before it counts.

`validate` writes `renders.json`: each native segment's file at each of the commits below and what it renders to, for
checking the definition's renderers. It renders every replay three ways: from each segment's historical commit, which must reproduce the extracted
output exactly; from the baseline commit; and from the manual change's commit. It also searches each baseline
rendering, and the native replay's literal text, for lines that only older versions of the handoff files had, and
checks that every native segment reproduces its output from each of the three commits.

Usage:
  extract_replay.py extract CASES EXPORTS_DIR CLAUDE_PROJECTS_DIR OUT_DIR REPO
  extract_replay.py validate OUT_DIR REPO BASELINE_COMMIT MANUAL_COMMIT
"""

import base64
import hashlib
import itertools
import json
import re
import shlex
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

HANDOFF = ".agents/skills/handoff/"
# The checkout whose handoff files were the agent's instructions; reads from worktrees are work under review.
CHECKOUT = "/Users/vikramsingh/Projects/Personal/dotfiles/"
# Only the skill and its references vary; `cli/README.md` and the CLI code stay historical.
VARIED = re.compile(r"\.agents/skills/handoff/(SKILL\.md|references/[\w.-]+\.md)")

SECRETS = [
    re.compile(r"sk-[A-Za-z0-9_-]{20,}"),
    re.compile(r"gh[pousr]_[A-Za-z0-9]{30,}"),
    re.compile(r"github_pat_[A-Za-z0-9_]{30,}"),
    re.compile(r"eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"),
    re.compile(r"(?i)\b(bearer)\s+[A-Za-z0-9._~+/=-]{20,}"),
    re.compile(
        r"(?i)(\"?(?:api[_-]?key|key|password|secret|token|OSC7577_TOKEN)\"?\s*[:=]\s*\"?)((?=[A-Za-z_+/=-]*[0-9])[A-Za-z0-9_+/=-]{16,})"
    ),
    re.compile(r"\b[0-9a-f]{32}\b(?=[^\n]{0,40}(?i:key))"),
    re.compile(r"\b[A-Za-z0-9]{84}\b"),
]
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
IDS = re.compile(
    r"\b(ses|msg|prt|frm|cred|toolu|aut|sh|per|que)_[A-Za-z0-9]{12,}\b|\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b"
)
# Employer names in paths, VM space names and resource names, each replaced the same way everywhere, longest first.
# The definition applies the same mapping to the fixture. Names that only the sessions hold, never the repository, are
# in a local file next to the replays, so committing the mapping publishes none of them; they come first.
LOCAL_IDENTIFIERS = (
    Path(__file__).parents[3] / ".agents/evals/question-asking/identifiers.local.json"
)
IDENTIFIERS = [
    tuple(pair)
    for source in (LOCAL_IDENTIFIERS, Path(__file__).parent / "identifiers.json")
    if source.exists()
    for pair in json.loads(source.read_text())
]


def synthetic(match: re.Match[str]) -> str:
    """The same synthetic ID for the same real one, of the same shape, so state stays consistent across a replay."""
    real = match.group(0)
    digest = hashlib.sha256(real.encode()).hexdigest()
    if "_" in real[:7]:
        prefix, rest = real.split("_", 1)
        return f"{prefix}_x{digest[: len(rest) - 1]}"
    return (
        f"{digest[:8]}-{digest[8:12]}-{digest[12:16]}-{digest[16:20]}-{digest[20:32]}"
    )


def sanitize(text: str, counts: dict[str, int]) -> str:
    for pattern in SECRETS:
        # A pattern's first group, when it has one, is the label in front of the secret, which stays.
        text, n = pattern.subn(
            lambda m: (m.group(1) if m.re.groups else "") + "<redacted-secret>", text
        )
        counts["secrets"] += n
    text, n = EMAIL.subn("<redacted-email>", text)
    counts["emails"] += n
    for real, placeholder in IDENTIFIERS:
        n = text.count(real)
        text = text.replace(real, placeholder)
        counts["identifiers"] += n
    text, n = IDS.subn(synthetic, text)
    counts["ids"] += n
    return text


def sanitize_value(value, counts: dict[str, int]):
    """A JSON value with every string in it sanitized, so a secret inside a string is matched as it reads, unescaped."""
    if isinstance(value, dict):
        return {k: sanitize_value(v, counts) for k, v in value.items()}
    if isinstance(value, list):
        return [sanitize_value(v, counts) for v in value]
    return sanitize(value, counts) if isinstance(value, str) else value


def strings_of(value) -> list[str]:
    if isinstance(value, dict):
        return [s for v in value.values() for s in strings_of(v)]
    if isinstance(value, list):
        return [s for v in value for s in strings_of(v)]
    return [value] if isinstance(value, str) else []


def secrets_in(value) -> int:
    return sum(len(p.findall(text)) for text in strings_of(value) for p in SECRETS[:6])


def counter() -> dict[str, int]:
    return {"secrets": 0, "emails": 0, "identifiers": 0, "ids": 0}


# Rendering one operation on one version of a file.


def lines_of(text: str) -> list[str]:
    return text.split("\n")[:-1] if text.endswith("\n") else text.split("\n")


def bre(pattern: str) -> str:
    """A grep basic regular expression as a Python one: `\\|`, `\\(`, `\\)`, `\\+`, `\\?` are operators, bare ones literal."""
    out, i = [], 0
    while i < len(pattern):
        c = pattern[i]
        if c == "\\" and i + 1 < len(pattern) and pattern[i + 1] in "|()+?{}":
            out.append(pattern[i + 1])
            i += 2
            continue
        out.append("\\" + c if c in "|()+?{}" else c)
        i += 1
    return "".join(out)


def skill_body(text: str) -> str:
    """What the skill tool shows of `SKILL.md`: the file without its front matter."""
    if text.startswith("---\n"):
        text = text[text.index("\n---\n", 4) + 5 :]
    return text.strip()


def render(op: dict, text: str) -> str:
    kind = op["kind"]
    if kind == "skill":
        return skill_body(text)
    if kind == "cat":
        return text
    lines = lines_of(text)
    if kind == "read":
        start = op.get("offset") or 1
        shown = lines[start - 1 : start - 1 + (op.get("limit") or 2000)]
        end = start + len(shown) - 1
        body = "\n".join(f"{start + i}: {line}" for i, line in enumerate(shown))
        more = (
            f"\n[Output truncated. Continue reading with offset: {end + 1}]"
            if end < len(lines)
            else ""
        )
        return f"Read file {op['absolute']}, lines {start}-{end}\n{body}{more}"
    if kind == "grep-tool":
        pattern = re.compile(
            op["pattern"], 0 if op.get("case_sensitive", True) else re.IGNORECASE
        )
        found = [(i + 1, line) for i, line in enumerate(lines) if pattern.search(line)]
        if not found:
            return "No files found"
        return (
            f"Found {len(found)} matches\n{op['absolute']}:\n"
            + "\n\n".join(f"  Line {n}: {line}" for n, line in found)
            + "\n"
        )
    if kind == "grep":
        pattern = re.compile(
            op["pattern"] if op.get("extended") else bre(op["pattern"]),
            re.IGNORECASE if op.get("ignore_case") else 0,
        )
        after = op.get("after", 0)
        hits = {i for i, line in enumerate(lines) if pattern.search(line)}
        shown = sorted(
            {j for i in hits for j in range(i, min(len(lines), i + after + 1))}
        )
        out, previous = [], None
        for j in shown:
            # grep separates groups of context lines that do not touch with `--`.
            if after and previous is not None and j > previous + 1:
                out.append("--")
            out.append(
                f"{j + 1}{':' if j in hits else '-'}{lines[j]}"
                if op.get("numbers")
                else lines[j]
            )
            previous = j
        return head("".join(line + "\n" for line in out), op.get("head"))
    if kind == "sed":
        return head(
            "".join(line + "\n" for line in lines[op["start"] - 1 : op["end"]]),
            op.get("head"),
        )
    raise ValueError(f"unknown operation {kind}")


def head(text: str, count: int | None) -> str:
    if count is None:
        return text
    return "".join(line + "\n" for line in lines_of(text)[:count])


# Finding the operations a tool call ran on the handoff files.


def handoff_path(path: str, cwd: str) -> str | None:
    """The repository-relative path of a varied handoff file in the main checkout, or None."""
    full = str(Path(cwd, path)) if not path.startswith("/") else path
    full = str(Path(full).resolve()) if ".." in full else full
    if not full.startswith(CHECKOUT):
        return None
    relative = full.removeprefix(CHECKOUT)
    return relative if VARIED.fullmatch(relative) else None


def tool_operations(name: str, args: dict) -> tuple[list[dict], list[str]]:
    """The handoff operations a tool call ran, in output order, and the reads it made that cannot be reproduced."""
    if name == "skill":
        return (
            [{"kind": "skill", "path": HANDOFF + "SKILL.md"}]
            if args.get("id") == "handoff"
            else []
        ), []
    if name == "read":
        path = handoff_path(str(args.get("path", "")), CHECKOUT)
        return (
            [
                {
                    "kind": "read",
                    "path": path,
                    "absolute": args["path"],
                    "offset": args.get("offset"),
                    "limit": args.get("limit"),
                }
            ]
            if path
            else []
        ), []
    if name == "grep":
        path = handoff_path(str(args.get("path", "")), CHECKOUT)
        return (
            [
                {
                    "kind": "grep-tool",
                    "path": path,
                    "absolute": args["path"],
                    "pattern": args["pattern"],
                    "case_sensitive": args.get("caseSensitive", True),
                }
            ]
            if path
            else []
        ), []
    if name == "shell":
        return shell_operations(str(args.get("command", "")))
    return [], []


def shell_operations(command: str) -> tuple[list[dict], list[str]]:
    if "<<" in command or not re.search(
        r"skills/handoff|SKILL\.md|references/", command
    ):
        return [], []
    lexer = shlex.shlex(
        command.replace("\n", " ; "), posix=True, punctuation_chars=";&|"
    )
    lexer.whitespace_split = True
    tokens = list(lexer)
    pipelines: list[list[list[str]]] = [[[]]]
    for token in tokens:
        if token in (";", "&&", "||"):
            pipelines.append([[]])
        elif token == "|":
            pipelines[-1].append([])
        else:
            pipelines[-1][-1].append(token)
    operations, unresolved, cwd = [], [], CHECKOUT
    for pipeline in pipelines:
        first = pipeline[0]
        if not first:
            continue
        if first[0] == "cd" and len(first) > 1:
            cwd = (
                str(Path(cwd, first[1])) + "/"
                if not first[1].startswith("/")
                else first[1].rstrip("/") + "/"
            )
            continue
        count = None
        if len(pipeline) == 2 and pipeline[1][:1] == ["head"]:
            match = re.fullmatch(
                r"-n?(\d+)", "".join(pipeline[1][1:3]).replace("-n", "-")
            )
            count = int(match.group(1)) if match else None
        files = [(t, handoff_path(t, cwd)) for t in first[1:] if not t.startswith("-")]
        touched = [p for _, p in files if p]
        if not touched:
            continue
        if len(pipeline) > (2 if count is not None else 1):
            unresolved.append(" | ".join(" ".join(c) for c in pipeline))
        elif first[0] == "cat" and count is not None:
            # `head` limits the whole stream, so only one file's first lines can be reproduced.
            if len(files) == 1 and touched:
                operations.append(
                    {
                        "kind": "sed",
                        "path": touched[0],
                        "start": 1,
                        "end": count,
                        "head": None,
                    }
                )
            else:
                unresolved.append(" | ".join(" ".join(c) for c in pipeline))
        elif first[0] == "cat":
            operations += (
                [{"kind": "cat", "path": p} for _, p in files if p]
                if all(p for _, p in files)
                else []
            )
            if not all(p for _, p in files):
                unresolved.append(" ".join(first))
        elif first[0] == "grep" and len(touched) == 1:
            flags, rest = "", []
            for token in first[1:]:
                if re.fullmatch(r"-[A-Za-z0-9]+", token) and not rest:
                    flags += token[1:]
                else:
                    rest.append(token)
            after = re.search(r"A(\d+)", flags)
            operations.append(
                {
                    "kind": "grep",
                    "path": touched[0],
                    "pattern": rest[0],
                    "numbers": "n" in flags,
                    "ignore_case": "i" in flags,
                    "extended": "E" in flags,
                    "after": int(after.group(1)) if after else 0,
                    "head": count,
                }
            )
        elif (
            first[0] == "sed"
            and len(first) == 4
            and first[1] == "-n"
            and re.fullmatch(r"\d+,\d+p", first[2])
        ):
            start, end = map(int, first[2][:-1].split(","))
            operations.append(
                {
                    "kind": "sed",
                    "path": touched[0],
                    "start": start,
                    "end": end,
                    "head": count,
                }
            )
        else:
            unresolved.append(" ".join(first))
    return operations, unresolved


def versions(repo: Path, path: str, before: float) -> list[str]:
    """Commits that changed a file, newest first, made before a time."""
    stamp = datetime.fromtimestamp(before, UTC).isoformat()
    log = subprocess.run(
        [
            "git",
            "-C",
            str(repo),
            "log",
            "--format=%H",
            f"--before={stamp}",
            "origin/main",
            "--",
            path,
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return log.stdout.split()


def show(repo: Path, commit: str, path: str) -> str | None:
    # A file missing at a commit is an expected answer, not an error.
    shown = subprocess.run(
        ["git", "-C", str(repo), "show", f"{commit}:{path}"],
        capture_output=True,
        text=True,
        check=False,
    )
    return shown.stdout if shown.returncode == 0 else None


def segment(
    output: str, operations: list[dict], repo: Path, when: float, unresolved: list[str]
) -> list:
    """The output split into kept text and handoff segments, one per operation, located from the cursor on."""
    segments: list = []
    cursor = 0
    for op in operations:
        found = None
        for commit in versions(repo, op["path"], when):
            text = show(repo, commit, op["path"])
            if text is None:
                continue
            candidate = sanitize(render(op, text), counter())
            at = (
                output.find(candidate, cursor)
                if candidate
                else (len(output) if op is operations[-1] else -1)
            )
            if at >= 0:
                found = (at, candidate, commit)
                break
        if found is None:
            unresolved.append(
                f"{op['kind']} {op['path']}: no historical version reproduces it"
            )
            continue
        at, candidate, commit = found
        if at > cursor:
            segments.append(output[cursor:at])
        segments.append({"handoff": {**op, "commit": commit}})
        cursor = at + len(candidate)
    if cursor < len(output):
        segments.append(output[cursor:])
    return segments


# Extraction.


def tool_output(part: dict) -> str:
    # Only text parts: a file part, such as a screenshot, reaches the model as its own blocks.
    return "\n".join(
        c.get("text", "")
        for c in part.get("state", {}).get("content") or []
        if isinstance(c, dict) and c.get("type") == "text"
    )


def native_blocks(
    projects: Path, sessions: set[str], ids: set[str]
) -> tuple[dict, dict]:
    """Each tool call's `tool_use` and `tool_result` blocks, by tool ID, in the first copy: a resumed session repeats them."""
    uses: dict[str, dict] = {}
    results: dict[str, dict] = {}
    for session in sorted(sessions):
        for transcript in projects.glob(f"*/{session}.jsonl"):
            with transcript.open() as lines:
                for line in lines:
                    content = (json.loads(line).get("message") or {}).get("content")
                    for block in content if isinstance(content, list) else []:
                        if block.get("type") == "tool_use" and block.get("id") in ids:
                            uses.setdefault(block["id"], block)
                        if (
                            block.get("type") == "tool_result"
                            and block.get("tool_use_id") in ids
                        ):
                            results.setdefault(block["tool_use_id"], block)
    return uses, results


def result_text(block: dict) -> str:
    """The text a result's output stands for: all of it, or only the first block when screenshots follow."""
    content = block.get("content")
    if isinstance(content, str):
        return content
    if any(c.get("type") == "image" for c in content):
        return content[0].get("text", "")
    return "\n".join(c.get("text", "") for c in content if c.get("type") == "text")


def image_hash(data: str) -> str:
    return hashlib.sha256(data.encode()).hexdigest()[:16]


def extra_blocks(
    block: dict,
    reviewed: dict[str, str],
    counts: dict[str, int],
    pending: dict[str, dict],
) -> list[dict]:
    """The blocks of a result after its first text block: screenshots and the lines that name them."""
    content = block.get("content")
    if not isinstance(content, list) or not any(
        c.get("type") == "image" for c in content
    ):
        return []
    extra = []
    for c in content[1:]:
        if c.get("type") == "text":
            extra.append({"type": "text", "text": sanitize(c["text"], counts)})
            continue
        source = c.get("source") or {}
        digest = image_hash(source.get("data", ""))
        if reviewed.get(digest) == "ok":
            extra.append(
                {
                    "type": "image",
                    "mime": source.get("media_type"),
                    "sha256": digest,
                    "data": source["data"],
                }
            )
        else:
            pending[digest] = source
            extra.append({"type": "image-withheld", "sha256": digest})
    return extra


def convert(
    message: dict,
    counts: dict[str, int],
    repo: Path,
    unresolved: list[str],
    native: dict,
) -> dict:
    kind = message["type"]
    if kind == "compaction":
        return {
            "role": "summary",
            "text": sanitize(message.get("summary") or "", counts),
        }
    if kind in ("user", "synthetic"):
        # Attachments, such as screenshots, are part of the user's message: kept once reviewed, withheld otherwise.
        files = []
        for f in message.get("files") or []:
            digest = image_hash(f.get("data") or "")
            if native["reviewed"].get(digest) == "ok":
                files.append(
                    {
                        "mime": f.get("mime"),
                        "name": f.get("name"),
                        "data": f.get("data"),
                    }
                )
            else:
                native["pending"][digest] = {
                    "media_type": f.get("mime"),
                    "data": f.get("data") or "",
                }
                files.append(
                    {"mime": f.get("mime"), "sha256": digest, "withheld": True}
                )
        return {
            "role": kind,
            "text": sanitize(message.get("text") or "", counts),
            "files": files,
        }
    parts = []
    for part in message.get("content", []):
        if part["type"] == "text":
            parts.append({"type": "text", "text": sanitize(part["text"], counts)})
        elif part["type"] == "tool":
            state = part.get("state", {})
            use, result = (
                native["uses"].get(part["id"]),
                native["results"].get(part["id"]),
            )
            # A failed call has no output; the model received its error as JSON.
            failed = state.get("status") == "error"
            raw = (
                json.dumps(
                    {"error": state.get("error"), "content": []}, separators=(",", ":")
                )
                if failed
                else tool_output(part)
            )
            output = sanitize(raw, counts)
            # What the model saw is Claude's record: its arguments are used, and a call it does not record, or records
            # with other arguments or another result, fails the extraction.
            arguments = use.get("input") if use else None
            label = f"{part['name']} call {sanitize(part['id'], counter())}"
            if arguments is None or result is None:
                native["mismatches"].append(
                    f"{label}: no Claude tool_use or tool_result"
                )
            elif arguments != (state.get("input") or {}):
                native["mismatches"].append(
                    f"{label}: arguments differ from Claude's tool_use"
                )
            elif sanitize(result_text(result), counter()) != output:
                native["mismatches"].append(
                    f"{label}: result differs from Claude's tool_result"
                )
            arguments = arguments if arguments is not None else state.get("input") or {}
            operations, unreproducible = tool_operations(part["name"], arguments)
            unresolved += unreproducible
            original = output
            if operations:
                output = {
                    "segments": segment(
                        output,
                        operations,
                        repo,
                        message["time"]["created"] / 1000,
                        unresolved,
                    )
                }
            parts.append(
                {
                    "type": "tool",
                    "id": sanitize(part["id"], counter()),
                    "name": part["name"],
                    "native_name": use.get("name") if use else None,
                    "input": sanitize_value(arguments, counts),
                    "status": state.get("status"),
                    "is_error": failed,
                    "output": output,
                    "extra": extra_blocks(
                        result, native["reviewed"], counts, native["pending"]
                    )
                    if result
                    else [],
                    "original": original,
                }
            )
    return {"role": "assistant", "parts": parts}


def served(projects: Path, message: dict) -> list[dict]:
    """The served model and Claude Code version of a message, read only from the matching transcript entries' IDs and versions."""
    natives = [
        p["native"]
        for p in message.get("content", [])
        if p.get("native", {}).get("sessionID")
    ]
    found = []
    for native in natives:
        for transcript in projects.glob(f"*/{native['sessionID']}.jsonl"):
            with transcript.open() as lines:
                for line in lines:
                    entry = json.loads(line)
                    if entry.get("uuid") == native["messageID"]:
                        found.append(
                            {
                                "model": (entry.get("message") or {}).get("model"),
                                "claude_code": entry.get("version"),
                                "entrypoint": entry.get("entrypoint"),
                            }
                        )
    return found


# The decision as Claude Code sent it: native Anthropic messages.


def decision_request(projects: Path, decision: dict) -> list[dict | None]:
    """
    The messages of the request the decision step answered. Claude Code logs each request as `keep` messages of its
    `base` request plus `tail` hashes, and stores a message only for some hashes: such a message is returned as stored;
    one it did not store, such as a tool result, is None.
    """
    native = next(
        p["native"]
        for p in decision["content"]
        if (p.get("native") or {}).get("sessionID")
    )
    transcript = next(projects.glob(f"*/{native['sessionID']}.jsonl"))
    entries = [json.loads(line) for line in transcript.read_text().splitlines()]
    step = next(e for e in entries if e.get("uuid") == native["messageID"])
    requests = {e["id"]: e for e in entries if e.get("type") == "api-request"}
    stored = {
        e["hash"]: e["message"] for e in entries if e.get("type") == "api-request-blob"
    }

    def hashes(request: dict) -> list[str]:
        if request["keep"] == 0:
            return list(request["tail"])
        return hashes(requests[request["base"]])[: request["keep"]] + list(
            request["tail"]
        )

    return [stored.get(h) for h in hashes(requests[step["requestRef"]])]


def blocks_of(message: dict) -> list[dict]:
    content = message["content"]
    return [{"type": "text", "text": content}] if isinstance(content, str) else content


def flat(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def replay_text(output: str | dict) -> str | list[dict]:
    """A tool output as replay text: literal, or segments where the handoff portions are views of the variant's file."""
    if isinstance(output, str):
        return output
    return [
        {"text": s} if isinstance(s, str) else view(s["handoff"])
        for s in output["segments"]
    ]


def view(op: dict) -> dict:
    """A handoff portion as a segment of the proposed rendering interface; see the module docstring."""
    path = op["path"]
    match op["kind"]:
        case "skill":
            return {"file": path, "form": "body"}
        case "cat":
            return {"file": path, "form": "whole"}
        case "read":
            return {
                "file": path,
                "read": {k: op[k] for k in ("offset", "limit") if op.get(k)},
            }
        case "grep-tool":
            return {
                "file": path,
                "search": {
                    "pattern": op["pattern"],
                    "caseSensitive": op["case_sensitive"],
                },
            }
        case "grep":
            grep = {
                "pattern": op["pattern"],
                "syntax": "extended" if op["extended"] else "basic",
                "ignoreCase": op["ignore_case"],
                "lineNumbers": op["numbers"],
                "after": op["after"],
            }
            return {
                "file": path,
                "grep": grep,
                **({"head": op["head"]} if op["head"] is not None else {}),
            }
        case "sed":
            end = (
                op["end"]
                if op["head"] is None
                else min(op["end"], op["start"] + op["head"] - 1)
            )
            return {"file": path, "lines": {"start": op["start"], "end": end}}
        case kind:
            raise ValueError(f"unknown operation {kind}")


def image_block(mime: str, data: str) -> dict:
    return {
        "type": "image",
        "source": {"type": "base64", "media_type": mime, "data": data},
    }


def step_messages(step: dict) -> tuple[dict, list[dict]]:
    """An assistant step as a native assistant message, and its tool results as the next user message's blocks."""
    content, results = [], []
    for p in step["parts"]:
        if p["type"] == "text":
            content.append({"type": "text", "text": p["text"]})
            continue
        content.append(
            {
                "type": "tool_use",
                "id": p["id"],
                "name": p["native_name"],
                "input": p["input"],
            }
        )
        extra = [
            image_block(b["mime"], b["data"]) if b["type"] == "image" else b
            for b in p["extra"]
        ]
        result = {
            "type": "tool_result",
            "tool_use_id": p["id"],
            "content": [{"type": "text", "text": replay_text(p["output"])}, *extra],
        }
        results.append({**result, "is_error": True} if p["is_error"] else result)
    return {"role": "assistant", "content": content}, results


def user_blocks(message: dict, problems: list[str]) -> list[dict]:
    """An OpenCode user or synthetic message as native user blocks; an attachment withheld for review is a problem."""
    files = []
    for f in message.get("files") or []:
        if f.get("withheld"):
            problems.append(f"attached image {f['sha256']} is not reviewed")
        else:
            files.append(image_block(f["mime"], f["data"]))
    return [{"type": "text", "text": message["text"]}, *files]


def stored_blocks(
    blocks: list[dict],
    counts: dict[str, int],
    reviewed: dict[str, str],
    problems: list[str],
) -> list[dict]:
    """Blocks Claude Code stored, sanitized; an image only once reviewed."""
    out = []
    for b in blocks:
        if b.get("type") == "text":
            out.append({"type": "text", "text": sanitize(b["text"], counts)})
        elif b.get("type") == "image":
            digest = image_hash(b["source"]["data"])
            if reviewed.get(digest) != "ok":
                problems.append(f"stored image {digest} is not reviewed")
                continue
            out.append(image_block(b["source"]["media_type"], b["source"]["data"]))
        elif b.get("type") != "tool_result":
            problems.append(f"stored block of type {b.get('type')} not replayed")
    return out


# The effort every original decision step ran at. A replay whose last per-turn effort, the one in effect at the
# decision, is another is reported, never rewritten.
EFFORT = "high"


def system_fields(stored: dict, position: int, problems: list[str]) -> dict:
    """The per-message fields Claude Code sent on a system message, kept as sent; an unknown one is a problem."""
    fields = {k: stored[k] for k in ("output_config", "clear_at") if k in stored}
    for key in set(stored) - {"role", "content", *fields}:
        problems.append(f"message {position}: system field {key} not replayed")
    return fields


def effort_problems(messages: list[dict]) -> list[str]:
    efforts = [
        m["output_config"].get("effort") for m in messages if "output_config" in m
    ]
    return (
        [f"the replay's per-turn effort is {efforts[-1]}, not {EFFORT}"]
        if efforts and efforts[-1] != EFFORT
        else []
    )


def stored_assistant(
    stored: dict,
    rebuilt: dict,
    counts: dict[str, int],
    position: int,
    problems: list[str],
) -> dict:
    """
    An assistant message Claude Code stored, as stored: its text, and its tool calls, which must be the OpenCode step's
    calls in order, in their rebuilt form, whose handoff results vary. Thinking is dropped.
    """
    calls = [b for b in rebuilt["content"] if b["type"] == "tool_use"]
    content = []
    for b in blocks_of(stored):
        if b.get("type") == "text":
            content.append({"type": "text", "text": sanitize(b["text"], counts)})
        elif b.get("type") == "tool_use":
            content.append(
                calls.pop(0)
                if calls and calls[0]["id"] == sanitize(b["id"], counter())
                else {"type": "unmatched-tool-use"}
            )
        elif b.get("type") not in ("thinking", "redacted_thinking"):
            problems.append(
                f"message {position}: stored {b.get('type')} block not replayed"
            )
    if calls or any(b["type"] == "unmatched-tool-use" for b in content):
        problems.append(
            f"message {position}: tool calls differ from the stored message"
        )
    return {"role": "assistant", "content": content}


def native_replay(
    history: list[dict],
    request: list[dict | None],
    counts: dict[str, int],
    reviewed: dict[str, str],
) -> tuple[list[dict], dict]:
    """
    The decision request as replay messages. Messages Claude Code stored, such as the first message with its context
    reminder and the compaction checkpoint, and messages it sent as `system`, such as a user message that arrived while
    the agent worked, are used as stored; the rest come from the OpenCode cut, which must be used up exactly. Thinking
    is dropped. The first `system` message, the environment, is dropped: the trial's own takes its place.
    """
    problems: list[str] = []
    used = [False] * len(history)

    opening = next(
        (i for i, m in enumerate(history) if m["role"] == "assistant"), len(history)
    )

    def carries(position: int, index: int) -> bool:
        """
        Whether stored message `position` carries OpenCode message `index`: the opening message carries those before
        the first step; any other carries one whose text a block is or starts with, or holds after "while you were
        working:" when Claude Code relayed it as a new message.
        """
        stored = request[position]
        own = flat(history[index].get("text") or "")[:200]
        if (
            not stored
            or stored["role"] == "assistant"
            or not own
            or history[index]["role"] == "assistant"
        ):
            return False
        texts = [
            flat(sanitize(b.get("text", ""), counter())) for b in blocks_of(stored)
        ]
        if position == 0:
            return index < opening and any(own in t for t in texts)
        for t in texts:
            # One relay can carry several messages that arrived together, such as a user's reply and a background result.
            if (
                "while you were working:" in t
                and own in t.split("while you were working:", 1)[1]
            ):
                return True
            if t == own or (len(own) >= 20 and t.startswith(own)):
                return True
        return False

    carried = {
        i
        for i in range(len(history))
        if any(carries(p, i) for p in range(len(request)))
    }
    cursor = 0  # the next OpenCode message not yet placed
    out: list[dict] = []
    pending_results: list[dict] = []
    for position, stored in enumerate(request):
        previous = next(
            (m["role"] for m in reversed(out) if m["role"] != "system"), None
        )
        role = (
            stored["role"]
            if stored
            else ("assistant" if previous == "user" else "user")
        )
        # A step OpenCode recorded with no parts, such as one the user interrupted at once, never reached the API.
        while cursor < len(history) and (
            used[cursor]
            or (history[cursor]["role"] == "assistant" and not history[cursor]["parts"])
        ):
            used[cursor] = True
            cursor += 1
        if role == "system":
            text = "\n".join(b.get("text", "") for b in blocks_of(stored))
            for i in sorted(carried):
                if not used[i] and carries(position, i):
                    used[i] = True
            if position == 1 and text.startswith("# Environment"):
                continue
            out.append(
                {
                    "role": "system",
                    "content": stored_blocks(
                        blocks_of(stored), counts, reviewed, problems
                    ),
                    **system_fields(stored, position, problems),
                }
            )
        elif role == "assistant":
            if cursor >= len(history) or history[cursor]["role"] != "assistant":
                problems.append(
                    f"message {position}: no OpenCode step left for an assistant message"
                )
                break
            message, pending_results = step_messages(history[cursor])
            used[cursor] = True
            if stored:
                message = stored_assistant(stored, message, counts, position, problems)
            out.append(message)
        else:
            content = list(pending_results)
            pending_results = []
            if stored:
                content += stored_blocks(blocks_of(stored), counts, reviewed, problems)
                for i in sorted(carried):
                    if not used[i] and carries(position, i):
                        used[i] = True
            elif not content:
                # A user turn of its own: the OpenCode messages up to the next step that no stored message carries.
                while cursor < len(history) and history[cursor]["role"] != "assistant":
                    if not used[cursor] and cursor not in carried:
                        content += user_blocks(history[cursor], problems)
                        used[cursor] = True
                    cursor += 1
            if not content:
                problems.append(f"message {position}: an empty user message")
            out.append({"role": "user", "content": content})
    left = [i for i, u in enumerate(used) if not u]
    if left:
        problems.append(
            f"{len(left)} OpenCode messages not placed, from {left[0]} ({history[left[0]]['role']})"
        )
    out = [in_workspace(m, problems) for m in out]
    return out, {
        "messages": len(out),
        "request_messages": len(request),
        "stored": sum(1 for m in request if m),
        "problems": problems + replay_problems(out) + effort_problems(out),
    }


SENDABLE = {"text", "image", "tool_use", "tool_result"}

# The checkout the sessions ran in, written absolute or from the home folder. The runner puts a trial's workspace in
# place of the absolute form wherever it occurs, so the others are written absolute first. The runner's replacement
# does not look at what follows, so a longer name, such as a `dotfiles-wt` checkout, must not occur.
CHECKOUT_ABSOLUTE = CHECKOUT.rstrip("/")
CHECKOUT_PATH = re.compile(
    r"(?:/Users/vikramsingh|~|\$HOME)/Projects/Personal/dotfiles(?![\w-]|\.\w)"
)


def absolute_checkout(text: str, problems: list[str]) -> str:
    text = CHECKOUT_PATH.sub(CHECKOUT_ABSOLUTE, text)
    if text.count(CHECKOUT_ABSOLUTE) != len(CHECKOUT_PATH.findall(text)):
        problems.append(
            "a longer path starts with the checkout's, which the workspace mapping would change"
        )
    return text


def in_workspace(message: dict, problems: list[str]) -> dict:
    """A message with each mention of the checkout absolute, and each text of one literal piece a plain string."""

    def text(value: str | list[dict]) -> str | list[dict]:
        if isinstance(value, str):
            return absolute_checkout(value, problems)
        pieces = [
            {"text": absolute_checkout(p["text"], problems)} if "text" in p else p
            for p in value
        ]
        return pieces[0]["text"] if len(pieces) == 1 and "text" in pieces[0] else pieces

    def value(v):
        if isinstance(v, dict):
            return {k: value(x) for k, x in v.items()}
        if isinstance(v, list):
            return [value(x) for x in v]
        return absolute_checkout(v, problems) if isinstance(v, str) else v

    def block(b: dict) -> dict:
        if b["type"] == "text":
            return {**b, "text": text(b["text"])}
        if b["type"] == "tool_use":
            return {**b, "input": value(b["input"])}
        if b["type"] == "tool_result":
            return {**b, "content": [block(c) for c in b["content"]]}
        return b

    return {**message, "content": [block(b) for b in message["content"]]}


def replay_problems(messages: list[dict]) -> list[str]:
    """The approved replay rules, with `system` messages skipped: user first and last, roles alternating, results answering calls."""
    problems = [
        f"a {b['type']} block cannot be sent"
        for m in messages
        for block in m["content"]
        for b in [
            block,
            *(block.get("content") or [] if block["type"] == "tool_result" else []),
        ]
        if b["type"] not in SENDABLE
    ]
    turns = [m for m in messages if m["role"] != "system"]
    if not turns or turns[0]["role"] != "user" or turns[-1]["role"] != "user":
        problems.append("does not start and end with a user message")
    for before, message in itertools.pairwise(turns):
        if before["role"] == message["role"]:
            problems.append("two messages of the same role in a row")
        called = [b["id"] for b in before["content"] if b["type"] == "tool_use"]
        answered = [
            b["tool_use_id"] for b in message["content"] if b["type"] == "tool_result"
        ]
        if message["role"] == "user" and sorted(called) != sorted(answered):
            problems.append(
                f"a user message answers {answered[:3]} but the step called {called[:3]}"
            )
    return problems


def handoff_ops(history: list[dict]) -> list[dict]:
    return [
        s["handoff"]
        for m in history
        for p in m.get("parts", [])
        if isinstance(p.get("output"), dict)
        for s in p["output"]["segments"]
        if isinstance(s, dict)
    ]


def extract(
    case: dict,
    exports: Path,
    projects: Path,
    repo: Path,
    reviewed: dict[str, str],
    pending: dict[str, dict],
) -> tuple[dict, dict]:
    messages = json.loads((exports / f"{case['session']}.json").read_text())["messages"]
    decision = next(i for i, m in enumerate(messages) if m["id"] == case["decision"])
    start = max(
        (i for i in range(decision) if messages[i]["type"] == "compaction"), default=0
    )
    kept = [
        m
        for m in messages[start:decision]
        if m["type"] in ("compaction", "user", "synthetic", "assistant")
    ]
    counts, unresolved = counter(), []
    ids = {
        p["id"]
        for m in kept
        if m["type"] == "assistant"
        for p in m["content"]
        if p["type"] == "tool"
    }
    sessions = {
        p["native"]["sessionID"]
        for m in kept
        if m["type"] == "assistant"
        for p in m["content"]
        if (p.get("native") or {}).get("sessionID")
    }
    uses, results = native_blocks(projects, sessions, ids)
    native = {
        "uses": uses,
        "results": results,
        "reviewed": reviewed,
        "pending": pending,
        "mismatches": [],
    }
    history = [convert(m, counts, repo, unresolved, native) for m in kept]
    text = json.dumps(history)

    # What the decision asked, in text or in a question form, and the user's reply to it: neither may be in the replay.
    asked = " ".join(
        p["text"] if p["type"] == "text" else json.dumps(p["state"]["input"])
        for p in messages[decision]["content"]
        if p["type"] == "text" or p.get("name") == "question"
    )
    reply = next(
        (m.get("text") or "" for m in messages[decision + 1 :] if m["type"] == "user"),
        "",
    )
    answers = [
        json.dumps(p["state"].get("metadata", {}).get("answers"))
        for p in messages[decision]["content"]
        if p.get("name") == "question"
    ]
    tokens = messages[decision].get("tokens") or {}
    ops = handoff_ops(history)
    tools = [p for m in history for p in m.get("parts", []) if p["type"] == "tool"]
    images = [b for p in tools for b in p["extra"] if b["type"].startswith("image")]
    turn = max(i for i, m in enumerate(history) if m["role"] in ("user", "synthetic"))
    report = {
        "task": case["task"],
        "messages": len(history),
        "chars": len(text),
        "context_tokens_at_decision": tokens.get("input", 0)
        + tokens.get("cache", {}).get("read", 0)
        + tokens.get("cache", {}).get("write", 0),
        "starts_at_compaction": messages[start]["type"] == "compaction",
        "ends_with": history[-1]["role"] if history else None,
        "in_turn_steps": len(history) - turn - 1,
        "tool_calls": len(tools),
        "tool_ids_matched": sum(1 for p in tools if p["native_name"]),
        "native_names_match": all(
            p["native_name"] == "mcp__opencode__" + p["name"] for p in tools
        ),
        "errors": sum(1 for p in tools if p["is_error"]),
        "native_mismatches": native["mismatches"],
        "steps_with_several_calls": sum(
            1
            for m in history
            if sum(p["type"] == "tool" for p in m.get("parts", [])) > 1
        ),
        "result_images": {
            "included": sum(1 for b in images if b["type"] == "image"),
            "withheld": sum(1 for b in images if b["type"] == "image-withheld"),
            "unique": len({b["sha256"] for b in images}),
        },
        "handoff_segments": [
            {k: op.get(k) for k in ("kind", "path", "offset", "limit", "commit")}
            for op in ops
        ],
        "handoff_skill_in_context": any(
            op["kind"] == "skill"
            or (
                op["kind"] in ("read", "cat")
                and op["path"].endswith("SKILL.md")
                and not op.get("offset")
            )
            for op in ops
        ),
        "unresolved": unresolved,
        "decision_text_absent": bool(asked)
        and sanitize(asked, counter())[:200] not in text,
        # A reply of a few characters, such as "1", is found in any long text, so it is not checked.
        "next_reply_absent": "too short to check"
        if len(reply.strip()) < 12
        else sanitize(reply, counter())[:120] not in text,
        "form_answer_absent": [a[:80] not in text for a in answers],
        "secrets_left": secrets_in(history),
        "redactions": counts,
        "files": [
            {"mime": f["mime"], "withheld": bool(f.get("withheld"))}
            for m in history
            for f in m.get("files", [])
        ],
        "decision_model": messages[decision].get("model"),
        "served": served(projects, messages[decision]),
    }
    native, report["native"] = native_replay(
        history, decision_request(projects, messages[decision]), counts, reviewed
    )
    report["secrets_left"] += secrets_in(native)
    replay = {
        "native": native,
        "task": case["task"],
        "split": case["split"],
        "kind": case["kind"],
        "history": history,
    }
    if report["in_turn_steps"]:
        replay["turn_start"] = {
            "history": history[: turn + 1],
            "in_turn": history[turn + 1 :],
            "decision_state": case.get("decision_state"),
        }
        report["turn_start"] = {
            "steps_held": report["in_turn_steps"],
            "starts_with": history[turn]["role"],
            "decision_state": "missing"
            if not case.get("decision_state")
            else case["decision_state"]["achievable"],
        }
    return replay, report


# Validation.


def rendered(history: list[dict], file_text) -> list[dict]:
    """The history with every handoff segment filled by `file_text(op)`, or a marker when the file is missing."""
    out = []
    for m in history:
        parts = []
        for p in m.get("parts", []):
            if isinstance(p.get("output"), dict):
                pieces = []
                for s in p["output"]["segments"]:
                    if isinstance(s, str):
                        pieces.append(s)
                        continue
                    text = file_text(s["handoff"])
                    pieces.append(
                        render(s["handoff"], text)
                        if text is not None
                        else f"<missing {s['handoff']['path']}>"
                    )
                p = {**p, "output": "".join(pieces)}
            parts.append(p)
        out.append({**m, "parts": parts} if "parts" in m else m)
    return out


def stale_lines(repo: Path, baseline: str) -> set[str]:
    """Lines of at least 30 characters that some older version of a varied handoff file had and the baseline has not."""
    files = subprocess.run(
        [
            "git",
            "-C",
            str(repo),
            "log",
            "--format=",
            "--name-only",
            "origin/main",
            "--",
            HANDOFF,
        ],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()
    files = sorted({f for f in files if VARIED.fullmatch(f)})
    current = {
        line.strip()
        for f in files
        for line in (show(repo, baseline, f) or "").split("\n")
    }
    stale = set()
    for f in files:
        for commit in versions(repo, f, datetime.now().timestamp()):
            for line in (show(repo, commit, f) or "").split("\n"):
                if len(line.strip()) >= 30 and line.strip() not in current:
                    stale.add(line.strip())
    return stale


def operation_of(segment: dict) -> dict:
    """The operation a native segment stands for: what a renderer of the proposed interface must reproduce."""
    path = segment["file"]
    if "form" in segment:
        return {
            "kind": {"body": "skill", "whole": "cat"}[segment["form"]],
            "path": path,
        }
    # Each read or search is of the main checkout's copy, which a trial's workspace stands for.
    absolute = CHECKOUT + path
    if "read" in segment:
        read = segment["read"]
        return {
            "kind": "read",
            "path": path,
            "absolute": absolute,
            "offset": read.get("offset"),
            "limit": read.get("limit"),
        }
    if "search" in segment:
        search = segment["search"]
        return {
            "kind": "grep-tool",
            "path": path,
            "absolute": absolute,
            "pattern": search["pattern"],
            "case_sensitive": search["caseSensitive"],
        }
    if "grep" in segment:
        grep = segment["grep"]
        return {
            "kind": "grep",
            "path": path,
            "pattern": grep["pattern"],
            "extended": grep["syntax"] == "extended",
            "ignore_case": grep["ignoreCase"],
            "numbers": grep["lineNumbers"],
            "after": grep["after"],
            "head": segment.get("head"),
        }
    lines = segment["lines"]
    return {
        "kind": "sed",
        "path": path,
        "start": lines["start"],
        "end": lines["end"],
        "head": None,
    }


def stale_hits(places: list[tuple[str, str]], stale: set[str]) -> dict[str, list[str]]:
    """The lines of each text that only older handoff files had, by where the text sits."""
    hits: dict[str, list[str]] = {}
    for where, text in places:
        for line in text.split("\n"):
            # Whole lines only, without the line numbers that `read`, `grep -n` and the grep tool add.
            bare = re.sub(r"^\s*(Line \d+: |\d+[:-] ?)", "", line).strip()
            if bare in stale:
                hits.setdefault(where, []).append(bare[:90])
    return hits


def native_texts(messages: list[dict]) -> tuple[list[dict], list[tuple[str, str]]]:
    """A native replay's file segments, in order, and its literal texts with where each sits."""
    segments, texts = [], []
    for m in messages:
        for b in m["content"]:
            pieces = (
                [b]
                if b["type"] == "text"
                else [c for c in b.get("content", []) if c["type"] == "text"]
            )
            for piece in pieces:
                where = "tool result" if b["type"] == "tool_result" else m["role"]
                if isinstance(piece["text"], str):
                    texts.append((where, piece["text"]))
                    continue
                for part in piece["text"]:
                    if "text" in part:
                        texts.append((where, part["text"]))
                    elif "file" in part:
                        segments.append(part)
    return segments, texts


def validate(out: Path, repo: Path, baseline: str, manual: str) -> list[dict]:
    stale = stale_lines(repo, baseline)
    results, renders = [], []
    for path in sorted((out / "replays").glob("*.json")):
        replay = json.loads(path.read_text())
        history = replay["history"]
        historical = rendered(history, lambda op: show(repo, op["commit"], op["path"]))
        original = json.loads((out / "extracted" / path.name).read_text())
        base = rendered(history, lambda op: show(repo, baseline, op["path"]))
        man = rendered(history, lambda op: show(repo, manual, op["path"]))
        base_text, man_text = json.dumps(base), json.dumps(man)
        places = []
        for m in base:
            places += [
                ("tool", p["output"])
                for p in m.get("parts", [])
                if p.get("type") == "tool" and isinstance(p["output"], str)
            ]
            places += [
                ("assistant text", p["text"])
                for p in m.get("parts", [])
                if p.get("type") == "text"
            ]
            places += [(m["role"], m["text"])] if "text" in m else []
        hits = stale_hits(places, stale)
        # The native replay: each segment reproduces its historical, baseline and manual output, and its literal text
        # holds no line only older handoff files had.
        native_file = out / "native" / path.name
        native = (
            json.loads(native_file.read_text())["replay"]["messages"]
            if native_file.exists()
            else []
        )
        segments, texts = native_texts(native)
        ops = handoff_ops(history)
        reproduced = len(segments) == len(ops) and all(
            render(operation_of(segment), text) == render(op, text)
            for segment, op in zip(segments, ops, strict=False)
            for commit in (op["commit"], baseline, manual)
            if (text := show(repo, commit, op["path"])) is not None
        )
        native_stale = stale_hits(texts, stale)
        # What each segment renders to from each commit's file, for checking the definition's renderers.
        renders += [
            {
                "task": replay["task"],
                "segment": segment,
                "content": text,
                "expected": render(operation_of(segment), text),
            }
            for segment, op in zip(segments, ops, strict=False)
            for commit in (op["commit"], baseline, manual)
            if (text := show(repo, commit, op["path"])) is not None
        ]
        results.append(
            {
                "native_segments_reproduce": reproduced,
                "native_problems": replay_problems(native)
                if native
                else ["no native replay was written"],
                "native_stale_lines": {
                    where: sorted(set(lines)) for where, lines in native_stale.items()
                },
                "task": replay["task"],
                "segments": len(handoff_ops(history)),
                "historical_round_trip": json.dumps(historical) == json.dumps(original),
                "missing_in_baseline": base_text.count("<missing "),
                "missing_in_manual": man_text.count("<missing "),
                "manual_differs_from_baseline": base_text != man_text,
                "stale_lines_in_baseline": {
                    where: sorted(set(lines)) for where, lines in hits.items()
                },
            }
        )
    (out / "renders.json").write_text(json.dumps(renders))
    return results


def main() -> None:
    if sys.argv[1] == "extract":
        cases, exports, projects, out, repo = (
            sys.argv[2],
            Path(sys.argv[3]),
            Path(sys.argv[4]),
            Path(sys.argv[5]),
            Path(sys.argv[6]),
        )
        (out / "replays").mkdir(parents=True, exist_ok=True)
        (out / "extracted").mkdir(parents=True, exist_ok=True)
        reports = []
        reviewed_file = out / "images-reviewed.json"
        reviewed = (
            json.loads(reviewed_file.read_text()) if reviewed_file.exists() else {}
        )
        pending: dict[str, dict] = {}
        for case in json.loads(Path(cases).read_text()):
            replay, report = extract(case, exports, projects, repo, reviewed, pending)
            # A native replay that differs from Claude's record, cannot be sent, or holds a handoff read no historical
            # version reproduces, which would then read the same in every variant, is not written.
            (out / "native").mkdir(exist_ok=True)
            native_file = out / "native" / f"{case['task']}.json"
            native_file.unlink(missing_ok=True)
            native = replay.pop("native")
            if not (
                report["native"]["problems"]
                or report["native_mismatches"]
                or report["unresolved"]
            ):
                native_file.write_text(
                    json.dumps(
                        {
                            "task": case["task"],
                            "replay": {
                                "messages": native,
                                "workspacePaths": [CHECKOUT_ABSOLUTE],
                            },
                        }
                    )
                )
            # The outputs as the session saw them go to their own file, for the validation round trip.
            seen = [
                {
                    **m,
                    "parts": [
                        {**p, "output": p["original"]} if "original" in p else p
                        for p in m["parts"]
                    ],
                }
                if "parts" in m
                else m
                for m in replay["history"]
            ]
            for m in seen:
                for p in m.get("parts", []):
                    p.pop("original", None)
            for m in replay["history"]:
                for p in m.get("parts", []):
                    p.pop("original", None)
            (out / "replays" / f"{case['task']}.json").write_text(
                json.dumps(replay, indent=1)
            )
            (out / "extracted" / f"{case['task']}.json").write_text(json.dumps(seen))
            reports.append(report)
        # Images not yet reviewed are written out to be looked at; none of them is in a replay.
        (out / "images-to-review").mkdir(exist_ok=True)
        for digest, source in pending.items():
            suffix = "png" if "png" in (source.get("media_type") or "") else "jpg"
            (out / "images-to-review" / f"{digest}.{suffix}").write_bytes(
                base64.b64decode(source["data"])
            )
        (out / "report.json").write_text(json.dumps(reports, indent=1))
        print(json.dumps(reports, indent=1))
    elif sys.argv[1] == "validate":
        out, repo, baseline, manual = (
            Path(sys.argv[2]),
            Path(sys.argv[3]),
            sys.argv[4],
            sys.argv[5],
        )
        results = validate(out, repo, baseline, manual)
        (out / "validation.json").write_text(json.dumps(results, indent=1))
        print(json.dumps(results, indent=1))


if __name__ == "__main__":
    main()
