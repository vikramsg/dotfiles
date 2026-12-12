#!/usr/bin/env -S uv run --no-project --script
# /// script
# requires-python = ">=3.12"
# dependencies = []
# ///
"""Plan the trials: PAIRS baseline/candidate pairs per case, under opaque labels.

Usage: plan.py RUNS_DIR OUT_ASSIGNMENT [PAIRS]   (PAIRS defaults to 3)

Each pair's two arms run at the same time. Which arm launches first is
counterbalanced within each case, as evenly as the number of pairs allows, and
pair order is shuffled. OUT_ASSIGNMENT names conditions and is private; it must
not exist yet.
"""

import json
import secrets
import sys
from pathlib import Path

runs_dir, out_path = Path(sys.argv[1]), Path(sys.argv[2])
n_pairs = int(sys.argv[3]) if len(sys.argv) > 3 else 3
rng = secrets.SystemRandom()


def first_arms(n):
    """Which condition launches first in each of n pairs, as balanced as possible."""
    arms = ["baseline", "candidate"] * (n // 2) + ([rng.choice(["baseline", "candidate"])] if n % 2 else [])
    rng.shuffle(arms)
    return arms


pairs = [(case, f"{case}-{i}", first) for case in ("writing", "review") for i, first in enumerate(first_arms(n_pairs), start=1)]
rng.shuffle(pairs)
entries, schedule = [], []
for case, pair, first in pairs:
    other = "candidate" if first == "baseline" else "baseline"
    batch = []
    for launch, cond in enumerate((first, other)):
        label = f"{case[0]}-{secrets.token_hex(3)}"
        entries.append({"label": label, "condition": cond, "case": case, "pair": pair, "launch": launch, "dir": str(runs_dir / label)})
        batch.append(label)
    schedule.append(batch)
with out_path.open("x") as f:
    json.dump({"order": entries, "schedule": schedule}, f, indent=1)
print(len(schedule), "pairs planned")
