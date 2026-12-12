#!/usr/bin/env -S uv run --no-project --script
# /// script
# requires-python = ">=3.12"
# dependencies = []
# ///
"""Build one judge workspace for an opaque artifact ID.

Usage: build-judge-ws.py CASE RUN_DIR OUT_DIR MASK_LOG

OUT_DIR gets TASK.md, code/ (the common code after the change, without agent
guidance files), change.diff, submission/, and for writing reference/. Nothing
names the run, its condition or its case tag. For reviews, wording that would
identify the added REVIEW.md item is neutralized and each replacement is
appended to MASK_LOG (private).
"""

import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

case, run_dir, out, mask_log = sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3]), Path(sys.argv[4])
here = Path(__file__).resolve().parent
src = subprocess.run(["git", "-C", str(here), "rev-parse", "--show-toplevel"], capture_output=True, text=True, check=True).stdout.strip()
BASE, REFERENCE = "bd2b9e147bffd1e4f5bc168552c4ab53a57e6bef", "32c82b455b9f3889a031efbd2cb6df0ba0c0922b"
READMES = ["rex/README.md", "bin/mux_split/README.md"]
GUIDANCE = {"REVIEW.md", ".agents", ".opencode", "docs/writing.md", "docs/anti-patterns.md",
            "docs/python-anti-patterns.md", "docs/agents"}
# Wording of the added REVIEW.md item, in order: its name is masked; its phrases are
# paraphrased so a finding keeps its meaning without quoting the item.
MASKS = [
    (re.compile(r"\*{0,2}reader[\s-]+usefulness\*{0,2}", re.I), "[…]"),
    (re.compile(r"disguised as documentation", re.I), "presented as documentation"),
    (re.compile(r"usefulness to the intended reader", re.I), "value to its readers"),
    (re.compile(r"coverage of the implementation", re.I), "how much of the implementation it covers"),
]

out.mkdir(parents=True)
with tempfile.TemporaryDirectory() as tmp:
    fixture = Path(tmp) / "fixture"
    fixture.mkdir()
    subprocess.run([str(here / "build-fixture.sh"), case, "baseline", str(fixture)], check=True, capture_output=True)
    change = subprocess.run(["git", "-C", str(fixture), "diff", "main", "feature"], capture_output=True, text=True, check=True).stdout
    (out / "change.diff").write_text(change)

    def skip(dirpath, names):
        rel = Path(dirpath).relative_to(fixture)
        return [n for n in names if n == ".git" or n == "AGENTS.md" or str(rel / n) in GUIDANCE or (rel == Path(".") and n in GUIDANCE)]

    shutil.copytree(fixture, out / "code", ignore=skip, symlinks=True)

shutil.copy(here.parent / "judge" / f"{case}-task.md", out / "TASK.md")
sub = out / "submission"
sub.mkdir()
masks = []
if case == "writing":
    shutil.copy(run_dir / "result.diff", sub / "submission.diff")
    for rel in READMES:
        f = run_dir / "files" / rel
        if f.is_file():
            (sub / "files" / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(f, sub / "files" / rel)
    ref = out / "reference"
    for rel in READMES:
        (ref / "files" / rel).parent.mkdir(parents=True, exist_ok=True)
        (ref / "files" / rel).write_text(subprocess.run(["git", "-C", src, "show", f"{REFERENCE}:{rel}"], capture_output=True, text=True, check=True).stdout)
    (ref / "reference.diff").write_text(subprocess.run(["git", "-C", src, "diff", BASE, REFERENCE, "--", *READMES], capture_output=True, text=True, check=True).stdout)
    for rel in ["submission.diff", *[f"files/{r}" for r in READMES]]:
        p = sub / rel
        if p.is_file() and re.search(r"AGENTS\.md|REVIEW\.md", p.read_text()):
            masks.append({"file": rel, "note": "mentions agent guidance; left unchanged"})
else:
    texts = []
    for line in (run_dir / "client.jsonl").read_text().splitlines():
        try:
            ev = json.loads(line)
        except ValueError:
            continue
        if ev.get("type") == "text":
            part = ev.get("part") or {}
            texts.append((part.get("messageID"), part.get("text", "")))
    review = "\n\n".join(t for m, t in texts if texts and m == texts[-1][0])
    for pattern, repl in MASKS:
        for m in pattern.finditer(review):
            masks.append({"found": m.group(0), "replaced_with": repl})
        review = pattern.sub(repl, review)
    (sub / "review.md").write_text(review)

with mask_log.open("a") as f:
    f.write(json.dumps({"workspace": out.name, "replacements": masks}) + "\n")
