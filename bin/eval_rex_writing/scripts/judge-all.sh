#!/bin/zsh
# Blind judging of a finished trials directory: one opaque artifact ID per run,
# in random order, one fresh judge session per artifact, at most two at a time;
# then freeze the scores. Unblinding is a separate step (score.py unblind).
#
# Usage: judge-all.sh OUT   (a directory run-trials.sh completed)
# Environment: as for run-judge.sh.
#
# Writes OUT/judging/{workspaces,judgments,frozen}/ and, privately,
# OUT/private/{judge-map.json,judge-order.json,masks.jsonl}. Refuses to run if
# OUT/judging exists; exits non-zero if any judge fails, before freezing.
set -eu
OUT=${1:A}
HERE=${0:A:h}
PRIV=$OUT/private J=$OUT/judging
[ -f "$OUT/trials-complete" ] || { echo "$OUT/trials-complete not found: the trials did not finish cleanly" >&2; exit 1; }
[ ! -e "$J" ] || { echo "$J exists" >&2; exit 1; }
mkdir -p "$J/workspaces" "$J/judgments"
cd "$PRIV"

uv run --no-project python -I - assignment.json judge-map.json judge-order.json <<'EOF'
import json, secrets, sys
runs = json.load(open(sys.argv[1]))["order"]
ids = {f"s-{secrets.token_hex(3)}": e["label"] for e in runs}
with open(sys.argv[2], "x") as f:
    json.dump(ids, f, indent=1)
order = list(ids)
secrets.SystemRandom().shuffle(order)
with open(sys.argv[3], "x") as f:
    json.dump(order, f)
EOF
: >masks.jsonl
ORDER=(${(f)"$(uv run --no-project python -I -c 'import json; print("\n".join(json.load(open("judge-order.json"))))')"})
for AID in $ORDER; do
  read CASE DIR <<<"$(uv run --no-project python -I -c '
import json, sys
label = json.load(open("judge-map.json"))[sys.argv[1]]
e = {x["label"]: x for x in json.load(open("assignment.json"))["order"]}[label]
print(e["case"], e["dir"])' $AID)"
  "$HERE/build-judge-ws.py" "$CASE" "$DIR" "$J/workspaces/$AID" masks.jsonl
done

PIDS=()
trap 'exit 130' INT TERM
trap 'for p in $PIDS; do kill -TERM $p 2>/dev/null; done; wait' EXIT
FAILED=0
for ((i = 1; i <= ${#ORDER}; i += 2)); do
  PIDS=()
  for AID in ${ORDER[$i]} ${ORDER[$((i + 1))]:-}; do
    [ -z "$AID" ] && continue
    print "$(date +%T) judge $AID"
    "$HERE/run-judge.sh" "$J/workspaces/$AID" "$J/judgments" >"$PRIV/judge-$AID.stdout" 2>"$PRIV/judge-$AID.stderr" &
    PIDS+=($!)
    sleep 3
  done
  for p in $PIDS; do wait $p || FAILED=1; done
  PIDS=()
  [ $FAILED = 0 ] || { echo "a judge failed; see $PRIV/judge-*.stderr" >&2; exit 1; }
done
"$HERE/score.py" freeze "$J/judgments" "$J/workspaces" "$J/frozen"
