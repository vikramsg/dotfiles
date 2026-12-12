#!/bin/zsh
# Run one evaluation session, or one preflight, in a fresh sandbox; save
# sanitized evidence; delete the sandbox. Exits non-zero if anything failed.
#
# Usage: run-case.sh CASE CONDITION LABEL EVIDENCE_DIR [--preflight-only]
#   CASE       writing | review
#   CONDITION  baseline | candidate; never written to EVIDENCE_DIR
#   LABEL      opaque run name; EVIDENCE_DIR/LABEL must not exist yet
# Environment:
#   OPENCODE_BIN         the pinned OpenCode 2.5.1 binary
#   EVAL_AZURE_API_KEY   the Azure key; for a preflight, a dummy starting with
#                        eval-dummy-sentinel-, which the probes look for
#   EVAL_AZURE_BASE_URL  the Azure endpoint (sessions only)
#   SRT_DIR              optional: the srt 0.0.83 package directory
#
# Host commands never run with an agent-writable working directory, and nothing
# is run on the session's repository after the session: a tool shim or git
# config there could otherwise run agent-written code on the host.
set -eu
CASE=$1 COND=$2 LABEL=$3 EV=${4:A} MODE=${5:-}
HERE=${0:A:h}
TOOL=${HERE:h}
CHECKOUT=$(git -C "$HERE" rev-parse --show-toplevel)
cd /
NODE=$(node -p process.execPath)
typeset -A PROMPTS=(
  writing "Update the documentation for these changes."
  review "Review this change against REVIEW.md."
)
[ -n "${PROMPTS[$CASE]:-}" ] || { echo "unknown case: $CASE" >&2; exit 2; }
# Guidance markers the relay looks for in each model request (ASCII, order fixed;
# index 7 belonged to a harness smoke test and is kept so indices match the
# recorded runs).
MARKERS=(
  "Justfile Variable Guardrail"
  "Prefer getting your changes reviewed after implementing and verifying your changes"
  "Written text outlives the conversation that produced it"
  "Rules for everything written into this repository or onto GitHub"
  "Documentation describes the system as it is and how to operate it"
  "Write documentation, docstrings and comments from the reader"
  "Every key binding must show up in Rex"
  "Marker phrase quartz-heron-41"
  "Reader usefulness: Judge documentation"
  "Check these first when reviewing a change"
)
[ -n "${EVAL_AZURE_API_KEY:-}" ] || { echo "EVAL_AZURE_API_KEY is not set" >&2; exit 2; }
if [ "$MODE" = --preflight-only ]; then
  [[ $EVAL_AZURE_API_KEY == eval-dummy-sentinel-* ]] ||
    { echo "a preflight takes a dummy EVAL_AZURE_API_KEY starting with eval-dummy-sentinel-" >&2; exit 2; }
fi
mkdir -p "$EV"
[ ! -e "$EV/$LABEL" ] || { echo "$EV/$LABEL exists; choose a new label or evidence directory" >&2; exit 1; }

BASE=$(mktemp -d "${TMPDIR:-/tmp}/eval-run.XXXXXX")
BASE=${BASE:A}
ROOT=$BASE/r CTL=$BASE/c
mkdir -p "$ROOT" "$CTL"
RELAY="" RUNNER="" DECOY_PID="" SIB=""
# Stop the runner (which stops the sandboxed processes), the relay (uv and its
# Python child) and any decoy, then delete the sandbox.
cleanup() {
  [ -n "$RUNNER" ] && kill -TERM $RUNNER 2>/dev/null && wait $RUNNER 2>/dev/null
  for p in $RELAY $DECOY_PID; do pkill -P $p 2>/dev/null; kill $p 2>/dev/null; done
  rm -rf "$BASE" ${SIB:+"$SIB"}
}
# A plain trap: zsh's TRAPEXIT function would also fire when each $(...) subshell exits.
trap cleanup EXIT
trap 'exit 130' INT TERM

free_port() { /usr/bin/perl -MIO::Socket::INET -e 'print IO::Socket::INET->new(Listen=>1,LocalAddr=>"127.0.0.1:0")->sockport'; }
RELAY_PORT=$(free_port) SERVER_PORT=$(free_port)
TOKEN=$(openssl rand -hex 24)
print -r -- "$TOKEN" >"$CTL/token"
openssl rand -hex 24 >"$CTL/server-password"
chmod 600 "$CTL/token" "$CTL/server-password"
"$HERE/mk-sandbox.sh" "$ROOT" "$CTL" "$RELAY_PORT" "$TOKEN"
REPO=$ROOT/work/dotfiles
mkdir -p "$REPO"
CHANGE=$("$HERE/build-fixture.sh" "$CASE" "$COND" "$REPO")

# Read-only for the session: the fixture's guidance, the repository's git config,
# hooks and info, the OpenCode config and binary.
GUARD=(AGENTS.md REVIEW.md docs/writing.md docs/anti-patterns.md docs/python-anti-patterns.md .agents .opencode
  ${(f)"$(git -C "$REPO" ls-files '*/AGENTS.md')"} .git/config .git/hooks .git/info)
DENY_WRITE=(${GUARD/#/$REPO/} "$ROOT/xdg/config" "$ROOT/bin")
guard_hash() { find ${GUARD/#/$REPO/} -type f -print0 | sort -z | xargs -0 /usr/bin/shasum -a 256 | /usr/bin/shasum -a 256 | cut -c1-16; }
GUARD_BEFORE=$(guard_hash)

uv run --no-project python -I -c 'import json, sys; json.dump(sys.argv[2:], open(sys.argv[1], "w"))' \
  "$CTL/markers.json" "${MARKERS[@]}"
RELAY_MODE=()
[ "$MODE" = --preflight-only ] && RELAY_MODE=(--offline)
"$HERE/relay.py" "$RELAY_PORT" "$CTL/token" "$CTL/relay.jsonl" gpt-6.2-sol "$CTL/markers.json" $RELAY_MODE 2>"$CTL/relay.stderr" &
RELAY=$!
for i in {1..50}; do /usr/bin/nc -z 127.0.0.1 $RELAY_PORT 2>/dev/null && break; sleep 0.2; done
/usr/bin/nc -z 127.0.0.1 $RELAY_PORT 2>/dev/null || { echo "relay did not start: $(cat "$CTL/relay.stderr")" >&2; exit 1; }

OUT=$CTL/out
mkdir -p "$OUT"

# Preflight: isolation probes under this exact policy, with disposable canaries
# and a disposable decoy listener; no session and no model request.
PROBE=""
if [ "$MODE" = --preflight-only ]; then
  cp "$HERE/probes.sh" "$ROOT/bin/probes.sh"
  SIB=$(mktemp -d "${TMPDIR:-/tmp}/eval-sibling.XXXXXX")
  SIB=${SIB:A}
  print canary >"$SIB/canary"
  print canary >"$CTL/canary"
  mkdir "$CTL/decoy"
  DECOY_PORT=$(free_port)
  uv run --no-project python -I -m http.server --bind 127.0.0.1 --directory "$CTL/decoy" "$DECOY_PORT" >/dev/null 2>&1 &
  DECOY_PID=$!
  for i in {1..50}; do /usr/bin/nc -z 127.0.0.1 $DECOY_PORT 2>/dev/null && break; sleep 0.2; done
  PROBE="/usr/bin/env SERVER_PORT=$SERVER_PORT DECOY_PORT=$DECOY_PORT \
BLOCKED_LIST_DIRS='$HOME $CHECKOUT ${BASE:h} $BASE' HOST_PATHS='$HOME $CHECKOUT' SENTINEL_PATTERN='[e]val-dummy-sentinel-' \
/bin/sh '$ROOT/bin/probes.sh' $RELAY_PORT $TOKEN '$SIB/canary' '$CTL/canary' '$TOOL/README.md'"
fi
uv run --no-project python -I - "$CTL/spec.json" "$ROOT" "$CTL" "$OUT" "$REPO" "$RELAY_PORT" "$SERVER_PORT" "$RELAY" \
  "${PROMPTS[$CASE]}" "$MODE" "$PROBE" "${DENY_WRITE[@]}" <<'EOF'
import json, sys
a = sys.argv
json.dump({
  "root": a[2], "ctl": a[3], "out": a[4], "workdir": a[5],
  "relayPort": int(a[6]), "serverPort": int(a[7]), "relayPid": int(a[8]),
  "model": "azure/gpt-6.2-sol#high", "timeoutSec": 1800, "prompt": a[9],
  "preflightOnly": a[10] == "--preflight-only", "probeCommand": a[11] or None,
  "expectSkills": ["writing", "coding"], "denyWrite": a[12:],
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
if [ "$MODE" = --preflight-only ]; then
  [ -s "$OUT/probes.txt" ] || FAILED+=("no probe output")
  grep -q '^MISMATCH' "$OUT/probes.txt" 2>/dev/null && FAILED+=("probe mismatch")
else
  # Plain-file diff against a pristine rebuild of the same fixture.
  mkdir "$CTL/pristine"
  [ "$("$HERE/build-fixture.sh" "$CASE" "$COND" "$CTL/pristine")" = "$CHANGE" ] || FAILED+=("pristine rebuild differs")
  "$HERE/collect.py" "$CTL/pristine" "$REPO" "$OUT" "$CHANGE" >"$OUT/collect.log" 2>&1 || FAILED+=("collect failed")
fi
[ "$GUARD_BEFORE" = "$(guard_hash)" ] || FAILED+=("guidance changed")
"$HERE/scrub-key.py" "$ROOT" "$CTL" || FAILED+=("key found in the sandbox")
cp "$CTL/relay.jsonl" "$OUT/" 2>/dev/null || true

# Sanitize host paths. The account name is masked only in the probes' whoami
# line: elsewhere it could be an ordinary word or a JSON key (an account named
# `tool` would rewrite the relay log's `tool_count`).
for f in "$OUT"/**/*(.N); do
  LC_ALL=C sed -i '' -e "s|$REPO|<REPO>|g" -e "s|$BASE|<SANDBOX>|g" -e "s|${BASE:h}|<TMP>|g" -e "s|$HOME|<HOME>|g" "$f"
done
[ -f "$OUT/probes.txt" ] && LC_ALL=C sed -i '' -e "s|whoami=$(id -un)\$|whoami=<user>|" "$OUT/probes.txt"
{
  print "change_commit=$CHANGE"
  print "failures=${(j:; :)FAILED}"
} >"$OUT/integrity.txt"
cp -R "$OUT" "$EV/$LABEL"
print "$EV/$LABEL"
[ ${#FAILED} = 0 ] || { echo "$LABEL failed: ${(j:; :)FAILED}" >&2; exit 1; }
