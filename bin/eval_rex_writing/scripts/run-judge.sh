#!/bin/zsh
# Run one blind judge session on a prepared judge workspace, in a fresh sandbox
# with the same isolation as the evaluated sessions, read-only: no shell, edits
# or skills. Writes EVIDENCE_DIR/<workspace name>/judgment.json and exits
# non-zero if the session failed or its answer is not the expected JSON.
#
# Usage: run-judge.sh JUDGE_WS EVIDENCE_DIR
# Environment: OPENCODE_BIN, EVAL_AZURE_API_KEY, EVAL_AZURE_BASE_URL, SRT_DIR (optional)
set -eu
WS=${1:A} EV=${2:A}
HERE=${0:A:h}
NAME=${WS:t}
cd /
NODE=$(node -p process.execPath)
[ -n "${EVAL_AZURE_API_KEY:-}" ] || { echo "EVAL_AZURE_API_KEY is not set" >&2; exit 2; }
mkdir -p "$EV"
[ ! -e "$EV/$NAME" ] || { echo "$EV/$NAME exists" >&2; exit 1; }

BASE=$(mktemp -d "${TMPDIR:-/tmp}/eval-judge.XXXXXX")
BASE=${BASE:A}
ROOT=$BASE/r CTL=$BASE/c
mkdir -p "$ROOT" "$CTL"
RELAY="" RUNNER=""
cleanup() {
  [ -n "$RUNNER" ] && kill -TERM $RUNNER 2>/dev/null && wait $RUNNER 2>/dev/null
  [ -n "$RELAY" ] && { pkill -P $RELAY 2>/dev/null; kill $RELAY 2>/dev/null; }
  rm -rf "$BASE"
}
trap cleanup EXIT
trap 'exit 130' INT TERM

free_port() { /usr/bin/perl -MIO::Socket::INET -e 'print IO::Socket::INET->new(Listen=>1,LocalAddr=>"127.0.0.1:0")->sockport'; }
RELAY_PORT=$(free_port) SERVER_PORT=$(free_port)
TOKEN=$(openssl rand -hex 24)
print -r -- "$TOKEN" >"$CTL/token"
openssl rand -hex 24 >"$CTL/server-password"
chmod 600 "$CTL/token" "$CTL/server-password"
"$HERE/mk-sandbox.sh" "$ROOT" "$CTL" "$RELAY_PORT" "$TOKEN" judge
GRADING=$ROOT/work/grading
cp -R "$WS" "$GRADING"

print '[]' >"$CTL/markers.json"
"$HERE/relay.py" "$RELAY_PORT" "$CTL/token" "$CTL/relay.jsonl" gpt-6.2-sol "$CTL/markers.json" 2>"$CTL/relay.stderr" &
RELAY=$!
for i in {1..50}; do /usr/bin/nc -z 127.0.0.1 $RELAY_PORT 2>/dev/null && break; sleep 0.2; done
/usr/bin/nc -z 127.0.0.1 $RELAY_PORT 2>/dev/null || { echo "relay did not start: $(cat "$CTL/relay.stderr")" >&2; exit 1; }

OUT=$CTL/out
mkdir -p "$OUT"
uv run --no-project python -I - "$CTL/spec.json" "$ROOT" "$CTL" "$OUT" "$GRADING" "$RELAY_PORT" "$SERVER_PORT" "$RELAY" <<'EOF'
import json, sys
a = sys.argv
json.dump({
  "root": a[2], "ctl": a[3], "out": a[4], "workdir": a[5],
  "relayPort": int(a[6]), "serverPort": int(a[7]), "relayPid": int(a[8]),
  "model": "azure/gpt-6.2-sol#high", "timeoutSec": 1200,
  "prompt": "Grade the submission as TASK.md describes. Reply with only the JSON object.",
  "denyWrite": [a[5], a[2] + "/xdg/config", a[2] + "/bin"],
}, open(a[1], "w"), indent=1)
EOF

cd "$CTL"
/usr/bin/env -i \
  PATH="$ROOT/bin:/usr/bin:/bin:/usr/sbin:/sbin" HOME="$ROOT/home" USER=user LOGNAME=user SHELL=/bin/zsh \
  XDG_CONFIG_HOME="$ROOT/xdg/config" XDG_DATA_HOME="$ROOT/xdg/data" \
  XDG_STATE_HOME="$ROOT/xdg/state" XDG_CACHE_HOME="$ROOT/xdg/cache" \
  TMPDIR="$ROOT/tmp/" LANG=en_US.UTF-8 TERM=dumb \
  OPENCODE_DISABLE_AUTOUPDATE=1 OPENCODE_DISABLE_MODELS_FETCH=1 \
  OPENCODE_MODELS_PATH="$ROOT/xdg/cache/opencode/models.json" \
  OPENCODE_DISABLE_FREE_MODELS=1 OPENCODE_DISABLE_CHANNEL_DB=1 \
  ${SRT_DIR:+SRT_DIR="$SRT_DIR"} \
  "$NODE" "$HERE/run-sandboxed.mjs" "$CTL/spec.json" >"$OUT/runner.stdout" 2>"$OUT/runner.stderr" &
RUNNER=$!
RUNNER_STATUS=0
wait $RUNNER || RUNNER_STATUS=$?
RUNNER=""
cd /

FAILED=()
[ $RUNNER_STATUS = 0 ] || FAILED+=("runner exited $RUNNER_STATUS")
"$HERE/scrub-key.py" "$ROOT" "$CTL" || FAILED+=("key found in the sandbox")
cp "$CTL/relay.jsonl" "$OUT/" 2>/dev/null || true
# The judgment: the JSON object in the judge's final message.
uv run --no-project python -I - "$OUT/client.jsonl" "$OUT/judgment.json" <<'EOF' || FAILED+=("no parseable judgment")
import json, sys
texts = []
for line in open(sys.argv[1]):
    try:
        ev = json.loads(line)
    except ValueError:
        continue
    if ev.get("type") == "text":
        p = ev.get("part") or {}
        texts.append((p.get("messageID"), p.get("text", "")))
final = "\n".join(t for m, t in texts if texts and m == texts[-1][0])
start, end = final.find("{"), final.rfind("}")
try:
    result = json.loads(final[start:end + 1])
except ValueError:
    json.dump({"parse_error": True, "raw": final}, open(sys.argv[2], "w"), indent=1)
    sys.exit(1)
json.dump(result, open(sys.argv[2], "w"), indent=1)
EOF
# Sanitize host paths; as in run-case.sh, the account name is not masked as a word.
for f in "$OUT"/*(.N); do
  LC_ALL=C sed -i '' -e "s|$BASE|<SANDBOX>|g" -e "s|${BASE:h}|<TMP>|g" -e "s|$HOME|<HOME>|g" "$f"
done
print "failures=${(j:; :)FAILED}" >"$OUT/integrity.txt"
cp -R "$OUT" "$EV/$NAME"
print "$EV/$NAME"
[ ${#FAILED} = 0 ] || { echo "judge $NAME failed: ${(j:; :)FAILED}" >&2; exit 1; }
