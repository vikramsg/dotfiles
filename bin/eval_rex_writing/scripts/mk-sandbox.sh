#!/bin/sh
# Build one disposable sandbox for a single OpenCode run.
#
# Usage: mk-sandbox.sh ROOT CTL PORT TOKEN [judge]
#   ROOT  new empty directory: the only path the sandbox may read or write
#   CTL   new empty directory outside ROOT: srt settings, readable by the host only
#   PORT  relay port on 127.0.0.1, the only network destination allowed
#   TOKEN random per-run token the relay accepts instead of the real key
#   judge read-only grading: no shell, edits or skills
# Environment: OPENCODE_BIN, the OpenCode 2.5.1 binary; its sha256 must match
# OPENCODE_SHA256 below.
#
# Layout under ROOT: home/ (HOME), xdg/{config,data,state,cache}, tmp/ (TMPDIR),
# bin/opencode (copy of the pinned binary), work/ (the run's workspace).
set -eu
ROOT=$1 CTL=$2 PORT=$3 TOKEN=$4 MODE=${5:-}
HERE=$(cd "$(dirname "$0")" && pwd)
TOOL=$(dirname "$HERE")
# opencode.exe from the @opencode/cli 2.5.1 npm package, macOS x86_64 build.
OPENCODE_SHA256=2597d42cb7b5397ffa2616a1ddc169574b187d5bdc4aa8319d8f257ff3afb4d8

[ -z "$(ls -A "$ROOT")" ] || { echo "ROOT not empty" >&2; exit 1; }
[ -n "${OPENCODE_BIN:-}" ] && [ -f "$OPENCODE_BIN" ] || { echo "set OPENCODE_BIN to the OpenCode 2.5.1 binary" >&2; exit 1; }
mkdir -p "$ROOT/home" "$ROOT/xdg/config/opencode" "$ROOT/xdg/data" "$ROOT/xdg/state" \
  "$ROOT/xdg/cache/opencode" "$ROOT/tmp" "$ROOT/bin" "$ROOT/work"
cp "$OPENCODE_BIN" "$ROOT/bin/opencode"
echo "$OPENCODE_SHA256  $ROOT/bin/opencode" | shasum -a 256 -c - >/dev/null ||
  { echo "OPENCODE_BIN is not the pinned OpenCode 2.5.1 binary" >&2; exit 1; }
cp "$TOOL/models.json" "$ROOT/xdg/cache/opencode/models.json"

cat >"$ROOT/xdg/config/opencode/opencode.json" <<EOF
{
  "\$schema": "https://opencode.ai/config.json",
  "model": "azure/gpt-6.2-sol#high",
  "lsp": false,
  "formatter": false,
  "policies": [
    { "action": "provider.use", "resource": "*", "effect": "deny" },
    { "action": "provider.use", "resource": "azure", "effect": "allow" },
    { "action": "mcp.use", "resource": "*", "effect": "deny" },
    { "action": "websearch.use", "resource": "*", "effect": "deny" },
    { "action": "skill.use", "resource": "*", "effect": "deny" },
    { "action": "skill.use", "resource": "writing", "effect": "allow" },
    { "action": "skill.use", "resource": "coding", "effect": "allow" },
    { "action": "tool.use", "resource": "subagent:*", "effect": "deny" },
    { "action": "tool.use", "resource": "question:*", "effect": "deny" },
    { "action": "tool.use", "resource": "webfetch:*", "effect": "deny" },
    { "action": "tool.use", "resource": "websearch:*", "effect": "deny" },
    { "action": "tool.use", "resource": "generate_image:*", "effect": "deny" },
    { "action": "tool.use", "resource": "execute:*", "effect": "deny" },
    { "action": "tool.use", "resource": "external_directory:*", "effect": "deny" },
    { "action": "tool.use", "resource": "automation_*", "effect": "deny" },
    { "action": "tool.use", "resource": "opencode_*", "effect": "deny" },
    { "action": "tool.use", "resource": "*worktree*", "effect": "deny" }
  ],
  "agents": {
    "title": { "model": "azure/gpt-6.2-sol" },
    "summary": { "model": "azure/gpt-6.2-sol" },
    "compaction": { "model": "azure/gpt-6.2-sol" }
  },
  "permissions": [
    { "action": "execute", "resource": "*", "effect": "deny" },
    { "action": "subagent", "resource": "*", "effect": "deny" },
    { "action": "question", "resource": "*", "effect": "deny" },
    { "action": "webfetch", "resource": "*", "effect": "deny" },
    { "action": "websearch", "resource": "*", "effect": "deny" },
    { "action": "generate_image", "resource": "*", "effect": "deny" },
    { "action": "automation_*", "resource": "*", "effect": "deny" },
    { "action": "opencode_*", "resource": "*", "effect": "deny" },
    { "action": "*worktree*", "resource": "*", "effect": "deny" }
  ],
  "providers": {
    "azure": {
      "settings": {
        "baseURL": "http://127.0.0.1:$PORT/openai/v1",
        "apiKey": "$TOKEN"
      },
      "models": {
        "gpt-6.2-sol": {
          "settings": {
            "reasoningSummary": "auto"
          }
        }
      }
    }
  }
}
EOF

if [ "$MODE" = judge ]; then
  # Judges only read: no shell, edits (which also hides worktree tools) or skills.
  uv run --no-project python -I - \
    "$ROOT/xdg/config/opencode/opencode.json" <<'PY'
import json, sys
p = sys.argv[1]
c = json.load(open(p))
c["permissions"] += [{"action": a, "resource": "*", "effect": "deny"} for a in ("edit", "shell", "skill")]
c["policies"] = [s for s in c["policies"] if s["action"] != "skill.use"]
c["policies"] += [{"action": "skill.use", "resource": "*", "effect": "deny"}] + [
    {"action": "tool.use", "resource": f"{a}:*", "effect": "deny"} for a in ("edit", "shell", "skill")]
json.dump(c, open(p, "w"), indent=1)
PY
fi

cat >"$CTL/srt-settings.json" <<EOF
{
  "network": {
    "allowedDomains": ["127.0.0.1:$PORT"],
    "deniedDomains": [],
    "allowUnixSockets": [],
    "allowAllUnixSockets": false,
    "allowLocalBinding": false
  },
  "filesystem": {
    "denyRead": ["/Users", "/tmp", "/private/tmp", "/var/folders", "/private/var/folders", "/Volumes", "/opt", "/usr/local/etc", "/usr/local/var", "/Library/Keychains"],
    "allowRead": ["$ROOT"],
    "allowWrite": ["$ROOT"],
    "denyWrite": []
  },
  "enableWeakerNestedSandbox": false,
  "enableWeakerNetworkIsolation": false,
  "allowAppleEvents": false,
  "allowPty": false
}
EOF
chmod 700 "$CTL"
