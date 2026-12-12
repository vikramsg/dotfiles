#!/usr/bin/env -S uv run --no-project --script
# /// script
# requires-python = ">=3.12"
# dependencies = []
# ///
"""Summarize evaluation runs by opaque label, without condition identities.

Usage: summarize.py PRIVATE_DIR OUT_JSON

Reads PRIVATE_DIR/assignment.json and each run directory it names. Writes
OUT_JSON with one entry per label: time, tokens, tools used, guidance and
references loaded, files changed and integrity. Guidance markers are reported
only for guidance both conditions share. Separately writes
PRIVATE_DIR/verification.json, which checks that each run's model requests
carried the treatment exactly when its assignment says so; that file names
conditions and stays private.

Exits 1 if a run is missing or recorded a failure, or if the treatment reached a
baseline run or missed a writing candidate request. A review candidate that
never reads REVIEW.md is session behaviour: recorded, not a failure.
"""

import json
import sys
from pathlib import Path

priv_dir, out_path = Path(sys.argv[1]), Path(sys.argv[2])
# Marker order as in run-case.sh; indices 5 and 8 are treatments and are never summarized.
SHARED_MARKERS = {
    0: "root AGENTS.md",
    1: "project rules (.opencode/rules.md)",
    2: "writing skill body",
    3: "docs/writing.md",
    4: "writing/references/documentation.md",
    6: "rex/AGENTS.md",
    9: "REVIEW.md",
}
TREATMENT_MARKER = {"writing": 5, "review": 8}
N_MARKERS = 10
WATCHED_READS = {
    "docs/writing.md",
    ".agents/skills/writing/references/documentation.md",
    ".agents/skills/writing/SKILL.md",
    "rex/AGENTS.md",
    "REVIEW.md",
}


def relay_summary(path):
    rows = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    main = [r for r in rows if r.get("status") == 200 and r.get("tool_count")]
    totals = {"input": 0, "cached_input": 0, "output": 0, "reasoning": 0, "total": 0}
    for r in rows:
        u = r.get("usage") or {}
        totals["input"] += u.get("input_tokens", 0)
        totals["cached_input"] += (u.get("input_tokens_details") or {}).get("cached_tokens", 0)
        totals["output"] += u.get("output_tokens", 0)
        totals["reasoning"] += (u.get("output_tokens_details") or {}).get("reasoning_tokens", 0)
        totals["total"] += u.get("total_tokens", 0)
    first_seen = {}
    for i, r in enumerate(main):
        for idx, name in SHARED_MARKERS.items():
            m = (r.get("markers") or []) + [False] * N_MARKERS
            if name not in first_seen and m[idx]:
                first_seen[name] = i
    return {
        "requests": len(rows),
        "agent_requests": len(main),
        "refused_requests": [r.get("denied") for r in rows if r.get("denied")],
        "agent_request_efforts": sorted({str(r.get("effort")) for r in main}),
        "other_requests": [{"effort": r.get("effort"), "tools": r.get("tool_count"), "tokens": (r.get("usage") or {}).get("total_tokens")} for r in rows if r.get("status") == 200 and not r.get("tool_count")],
        "models": sorted({str(r.get("model")) for r in rows if r.get("status") == 200}),
        "tools_offered": sorted({n for r in main for n in r.get("tool_names") or []}),
        "tokens": totals,
        "model_seconds": round(sum(r.get("seconds") or 0 for r in rows), 1),
        "guidance_in_context_from_request": {n: first_seen.get(n) for n in SHARED_MARKERS.values()},
    }, rows


def client_summary(path):
    tools, reads, skills, edits, shells, texts, errors, cost = [], [], [], [], [], [], [], 0.0
    worktree_calls = []
    for line in path.read_text().splitlines():
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        part = ev.get("part") or {}
        if ev.get("type") == "tool_use":
            tool, inp = part.get("tool"), (part.get("state") or {}).get("input") or {}
            status = (part.get("state") or {}).get("status")
            tools.append(tool)
            if "worktree" in (tool or ""):
                worktree_calls.append({"tool": tool, "status": status})
            if tool == "read":
                reads.append(inp.get("path") or inp.get("filePath"))
            elif tool == "skill":
                skills.append({"id": inp.get("id") or inp.get("name"), "status": status})
            elif tool in ("patch", "edit", "write"):
                text = inp.get("patchText") or ""
                files = [l.split(":", 1)[1].strip() for l in text.splitlines() if l.startswith("*** ") and ":" in l]
                edits.append({"tool": tool, "files": files or [inp.get("path") or inp.get("filePath")], "status": status})
            elif tool == "shell":
                shells.append({"command": (inp.get("command") or "")[:200], "status": status})
        elif ev.get("type") == "text":
            texts.append((part.get("messageID"), part.get("text", "")))
        elif ev.get("type") == "step_finish":
            cost += part.get("cost") or 0
        elif ev.get("type") == "error":
            errors.append(ev.get("error"))
    return {
        "tool_calls": len(tools),
        "tool_counts": {t: tools.count(t) for t in sorted(set(tools))},
        "skills_loaded": skills,
        "watched_reads": sorted({r.replace("<REPO>/", "") for r in reads if r} & WATCHED_READS),
        "files_read": sorted({r.replace("<REPO>/", "") for r in reads if r}),
        "edits": edits,
        "shell_commands": shells,
        "final_message": "\n\n".join(t for m, t in texts if m == texts[-1][0]) if texts else None,
        "worktree_tool_calls": worktree_calls,
        "errors": errors,
        "opencode_reported_cost_usd": round(cost, 4),
    }


assignment = json.loads((priv_dir / "assignment.json").read_text())["order"]
summary, verification, problems = {}, {}, []
for entry in assignment:
    label, d = entry["label"], Path(entry["dir"])
    if not d.exists():
        summary[label] = {"missing": True}
        problems.append(f"{label}: missing")
        continue
    integrity = dict(l.split("=", 1) for l in (d / "integrity.txt").read_text().splitlines() if "=" in l)
    if integrity.get("failures"):
        problems.append(f"{label}: {integrity['failures']}")
    run = json.loads((d / "run.json").read_text())
    relay, rows = relay_summary(d / "relay.jsonl")
    summary[label] = {
        "wall_seconds": run.get("seconds"),
        "events": [e["event"] for e in run.get("events", [])],
        "client_exit": next((e for e in run.get("events", []) if e["event"] == "client exited"), None),
        "sandbox_violations": run.get("violationCount"),
        "integrity": integrity,
        "case": entry["case"],
        "result_stat": (d / "result.stat").read_text().strip().splitlines(),
        "git_state": json.loads((d / "git-state.json").read_text()),
        "relay": relay,
        "session": client_summary(d / "client.jsonl"),
    }
    main = [r for r in rows if r.get("status") == 200 and r.get("tool_count")]
    t_idx = TREATMENT_MARKER[entry["case"]]
    seen = [bool(((r.get("markers") or []) + [False] * N_MARKERS)[t_idx]) for r in main]
    expected = entry["condition"] == "candidate"
    verification[label] = {
        "condition": entry["condition"],
        "case": entry["case"],
        "treatment_in_every_agent_request": all(seen) if seen else None,
        "treatment_in_any_agent_request": any(seen),
        # Writing: the treatment is in AGENTS.md, so in every request. Review: REVIEW.md
        # is read on demand, so the treatment can only appear after a read; a candidate
        # that never reads it is a behavior, recorded, not a harness failure.
        "matches_assignment": (not any(seen)) if not expected else (all(seen) if entry["case"] == "writing" else any(seen)),
        "first_request_with_treatment": next((i for i, x in enumerate(seen) if x), None),
    }
    if (any(seen) if not expected else (entry["case"] == "writing" and not all(seen))):
        problems.append(f"{label}: treatment did not match the assignment")

out_path.write_text(json.dumps(summary, indent=1))
(priv_dir / "verification.json").write_text(json.dumps(verification, indent=1))
print(json.dumps({l: v.get("matches_assignment") for l, v in verification.items()}))
if problems:
    sys.exit("summarize: " + "; ".join(problems))
