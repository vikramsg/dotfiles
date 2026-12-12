#!/bin/zsh
# Plan and run the trials into OUT, a new or empty directory: both arms of a pair
# at once (at most two sessions running), the planned arm launched 5 s first,
# pairs one after another, then summarizes. Exits non-zero without a summary at
# the first failed session, or before a pair once the sessions' total tokens pass
# BUDGET_TOKENS; the finished runs' evidence stays in OUT, and the run cannot be
# judged. Writes OUT/trials-complete only if every run passed and the summary
# found no problem.
#
# Usage: run-trials.sh OUT
# Environment: as for run-case.sh; BUDGET_TOKENS (default 8000000).
#
# OUT/private/ holds the assignment and verification, which name conditions.
set -eu
OUT=${1:A}
HERE=${0:A:h}
BUDGET_TOKENS=${BUDGET_TOKENS:-8000000}
[ ! -e "$OUT" ] || [ -z "$(ls -A "$OUT")" ] || { echo "$OUT is not empty" >&2; exit 1; }
PRIV=$OUT/private RUNS=$OUT/runs
mkdir -p "$PRIV" "$RUNS"
cd "$PRIV"
"$HERE/plan.py" "$RUNS" assignment.json

PIDS=()
trap 'exit 130' INT TERM
trap 'for p in $PIDS; do kill -TERM $p 2>/dev/null; done; wait' EXIT

tokens_so_far() {
  cat "$RUNS"/*/relay.jsonl(N) 2>/dev/null |
    uv run --no-project python -I -c 'import json,sys; print(sum((json.loads(l).get("usage") or {}).get("total_tokens",0) for l in sys.stdin if l.strip()))'
}
field() { uv run --no-project python -I -c 'import json,sys; e={x["label"]:x for x in json.load(open("assignment.json"))["order"]}[sys.argv[1]]; print(e[sys.argv[2]])' "$1" "$2"; }

NPAIRS=$(uv run --no-project python -I -c 'import json; print(len(json.load(open("assignment.json"))["schedule"]))')
for i in $(seq 0 $((NPAIRS - 1))); do
  USED=$(tokens_so_far)
  [ "$USED" -le "$BUDGET_TOKENS" ] || { print "$(date +%T) budget reached ($USED tokens); stopping" >&2; exit 1; }
  LABELS=(${(f)"$(uv run --no-project python -I -c 'import json,sys; print("\n".join(json.load(open("assignment.json"))["schedule"][int(sys.argv[1])]))' $i)"})
  PIDS=()
  for L in $LABELS; do
    print "$(date +%T) start $L"
    "$HERE/run-case.sh" "$(field $L case)" "$(field $L condition)" "$L" "$RUNS" >"$PRIV/$L.stdout" 2>"$PRIV/$L.stderr" &
    PIDS+=($!)
    sleep 5
  done
  FAILED=0
  for p in $PIDS; do wait $p || FAILED=1; done
  PIDS=()
  print "$(date +%T) pair $((i + 1)) of $NPAIRS done; tokens so far $(tokens_so_far)"
  [ $FAILED = 0 ] || { print "a session failed; see $PRIV/*.stderr" >&2; exit 1; }
done
"$HERE/summarize.py" "$PRIV" "$OUT/summary.json"
# judge-all.sh grades only a trial that got this far.
date -u +%FT%TZ >"$OUT/trials-complete"
