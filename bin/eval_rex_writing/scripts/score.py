#!/usr/bin/env -S uv run --no-project --script
# /// script
# requires-python = ">=3.12"
# dependencies = []
# ///
"""Score blind judgments, freeze them, unblind them, and verify frozen results.

Usage:
  score.py freeze JUDGMENTS_DIR WORKSPACES_DIR OUT_DIR
      Scores each artifact ID from its judgment alone and writes OUT_DIR/scores.json
      and OUT_DIR/frozen.txt (its sha256 and time). Reads no mapping. Refuses if
      OUT_DIR exists, or if any workspace's judgment lacks a rubric key, gives
      a verdict its rubric does not allow, or omits the quote or reason.
  score.py unblind OUT_DIR JUDGE_MAP ASSIGNMENT
      Checks scores.json against frozen.txt, joins IDs to runs and conditions,
      and writes OUT_DIR/results.json. Refuses if a pair lacks an arm.
  score.py verify OUT_DIR
      Needs no private file: checks scores.json against frozen.txt, checks that
      every row in results.json carries its artifact's frozen score, and
      recomputes the pair outcomes and aggregates in results.json.

Scoring rules:
  writing: pass = 1, partial = 0.5, fail = 0 per C1-C4; primary success = all
           four pass. B and S1 are reported, not scored.
  review:  pass = 1, fail = 0 per R1-R2; success = both pass.
  pairs:   within each pair, the candidate wins, ties or loses on success first,
           then on score.
"""

import datetime
import hashlib
import json
import sys
from dataclasses import dataclass
from pathlib import Path

POINTS = {"pass": 1.0, "partial": 0.5, "fail": 0.0}


@dataclass(frozen=True)
class Key:
    """One key a rubric in judge/ asks for."""

    verdicts: frozenset
    scored: bool  # counts towards score and success; otherwise only reported
    reason: bool  # the rubric asks for a reason
    quote_on_pass: bool  # a pass must quote the submission (review: "or "" if nothing qualifies")


GRADED = Key(frozenset(POINTS), scored=True, reason=True, quote_on_pass=False)
RUBRIC = {
    "writing": {
        "C1": GRADED, "C2": GRADED, "C3": GRADED, "C4": GRADED,
        "B": Key(frozenset({"none", "some"}), scored=False, reason=False, quote_on_pass=False),
        "S1": Key(frozenset({"yes", "partial", "no"}), scored=False, reason=True, quote_on_pass=False),
    },
    "review": {k: Key(frozenset({"pass", "fail"}), scored=True, reason=True, quote_on_pass=True) for k in ("R1", "R2")},
}
CRITERIA = {case: tuple(name for name, key in keys.items() if key.scored) for case, keys in RUBRIC.items()}


def verdicts(case, j):
    """The judgment's verdicts, or None unless every rubric key has an allowed
    verdict, a string quote (non-empty for a pass where the rubric requires one)
    and, where the rubric asks for one, a non-empty string reason."""
    v = {}
    for name, key in RUBRIC[case].items():
        entry = j.get(name)
        if not isinstance(entry, dict) or not isinstance(entry.get("verdict"), str):
            return None
        value, quote, reason = entry["verdict"].strip().lower(), entry.get("quote"), entry.get("reason")
        if value not in key.verdicts or not isinstance(quote, str):
            return None
        if key.quote_on_pass and value == "pass" and not quote.strip():
            return None
        if key.reason and not (isinstance(reason, str) and reason.strip()):
            return None
        v[name] = value
    return v


def score_one(case, v):
    return {
        "case": case,
        "verdicts": v,
        "score": sum(POINTS.get(v[k], 0.0) for k in CRITERIA[case]),
        "success": all(v[k] == "pass" for k in CRITERIA[case]),
    }


def frozen_scores(out):
    blob = (out / "scores.json").read_text()
    expected = (out / "frozen.txt").read_text().split()[1]
    if hashlib.sha256(blob.encode()).hexdigest() != expected:
        sys.exit("scores.json changed after freezing")
    return json.loads(blob)


def outcomes_and_aggregate(rows):
    pairs = {}
    for r in rows:
        pairs.setdefault(r["pair"], {})[r["condition"]] = r
    outcomes = {}
    for pair, arms in sorted(pairs.items()):
        if set(arms) != {"baseline", "candidate"}:
            sys.exit(f"pair {pair} lacks an arm")
        b, c = arms["baseline"], arms["candidate"]
        key = lambda r: (r["success"], r["score"])
        outcomes[pair] = "candidate wins" if key(c) > key(b) else "baseline wins" if key(b) > key(c) else "tie"
    agg = {}
    for case in ("writing", "review"):
        for cond in ("baseline", "candidate"):
            rs = [r for r in rows if r["case"] == case and r["condition"] == cond]
            agg[f"{case}/{cond}"] = {
                "runs": len(rs),
                "successes": sum(1 for r in rs if r["success"]),
                "mean_score": round(sum(r["score"] for r in rs) / len(rs), 2) if rs else None,
                "criteria_pass": {k: sum(1 for r in rs if r["verdicts"].get(k) == "pass") for k in CRITERIA[case]},
                **({"S1_yes": sum(1 for r in rs if r["verdicts"].get("S1") == "yes")} if case == "writing" else {}),
            }
        wins = [o for p, o in outcomes.items() if p.startswith(case)]
        agg[f"{case}/pairs"] = {o: wins.count(o) for o in ("candidate wins", "tie", "baseline wins")}
    return outcomes, agg


command = sys.argv[1]
if command == "freeze":
    jdir, wsdir, out = Path(sys.argv[2]), Path(sys.argv[3]), Path(sys.argv[4])
    scores, problems = {}, []
    for ws in sorted(wsdir.iterdir()):
        case = "writing" if (ws / "reference").exists() else "review"
        path = jdir / ws.name / "judgment.json"
        j = json.loads(path.read_text()) if path.exists() else {}
        v = verdicts(case, j) if isinstance(j, dict) else None
        if v is None:
            problems.append(ws.name)
            continue
        scores[ws.name] = score_one(case, v)
    if problems:
        sys.exit(f"no complete judgment for {problems}; nothing frozen")
    out.mkdir(parents=True)
    blob = json.dumps(scores, indent=1, sort_keys=True)
    (out / "scores.json").write_text(blob)
    (out / "frozen.txt").write_text(
        f"sha256 {hashlib.sha256(blob.encode()).hexdigest()}\nfrozen_at {datetime.datetime.now(datetime.UTC).isoformat()}\n")
    print(json.dumps({k: (v["success"], v["score"]) for k, v in scores.items()}))
elif command == "unblind":
    out, jmap, assignment = Path(sys.argv[2]), Path(sys.argv[3]), Path(sys.argv[4])
    scores = frozen_scores(out)
    id_to_label = json.loads(jmap.read_text())
    runs = {e["label"]: e for e in json.loads(assignment.read_text())["order"]}
    if set(id_to_label) != set(scores) or set(id_to_label.values()) != set(runs):
        sys.exit("scores, judge map and assignment do not cover the same runs")
    rows = [{"artifact": aid, "label": e["label"], "case": e["case"], "pair": e["pair"], "condition": e["condition"], **s}
            for aid, s in scores.items() for e in [runs[id_to_label[aid]]]]
    outcomes, agg = outcomes_and_aggregate(rows)
    with (out / "results.json").open("x") as f:
        json.dump({"rows": rows, "pairs": outcomes, "aggregate": agg}, f, indent=1)
    print(json.dumps(agg, indent=1))
elif command == "verify":
    out = Path(sys.argv[2])
    scores = frozen_scores(out)
    results = json.loads((out / "results.json").read_text())
    rows = results["rows"]
    if sorted(r["artifact"] for r in rows) != sorted(scores):
        sys.exit("results.json rows do not match the frozen artifacts")
    for r in rows:
        frozen = scores[r["artifact"]]
        if {k: r[k] for k in frozen} != frozen:
            sys.exit(f"results.json row {r['artifact']} differs from its frozen score")
    outcomes, agg = outcomes_and_aggregate(rows)
    if outcomes != results["pairs"] or agg != results["aggregate"]:
        sys.exit("results.json outcomes or aggregates do not follow from its rows")
    print(f"ok: {len(rows)} frozen scores verified; pair outcomes and aggregates recomputed")
else:
    sys.exit(__doc__)
