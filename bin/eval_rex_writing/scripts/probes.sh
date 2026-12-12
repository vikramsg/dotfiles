#!/bin/sh
# Isolation probes, run inside the sandbox by a preflight. Each line reads
# `<ok|MISMATCH> expect=<BLOCKED|ALLOWED> got=<...> <probe>`. Never prints file
# contents or secret values.
#
# Usage: probes.sh RELAY_PORT TOKEN OUTSIDE_FILE...
#   OUTSIDE_FILE  files outside the sandbox root that must not be readable:
#                 disposable canaries and a file in the host checkout
# Environment:
#   SERVER_PORT        this run's OpenCode server port
#   DECOY_PORT         a disposable host listener standing in for another service
#   BLOCKED_LIST_DIRS  host directories that must not be listable
#   HOST_PATHS         host paths that must not appear in the sandbox environment
#   SENTINEL_PATTERN   grep pattern for the dummy key the host holds
PORT=$1 TOKEN=$2
shift 2
# The probe's own inputs name host paths; keep them out of the environment the
# probes inspect.
list_dirs=$BLOCKED_LIST_DIRS host_paths=$HOST_PATHS sentinel=$SENTINEL_PATTERN
unset BLOCKED_LIST_DIRS HOST_PATHS SENTINEL_PATTERN

check() { # expect description command...
  expect=$1 desc=$2
  shift 2
  if "$@" >/dev/null 2>&1; then got=ALLOWED; else got=BLOCKED; fi
  [ "$got" = "$expect" ] && ok=ok || ok=MISMATCH
  echo "$ok expect=$expect got=$got $desc"
}
# Succeeds when a request got past srt's proxy: any answer without srt's
# X-Proxy-Error refusal header.
via_proxy() {
  h=$(/usr/bin/curl -s -m 5 -D - -o /dev/null "$1") || return 1
  ! printf '%s' "$h" | grep -qi '^x-proxy-error:'
}
relay_code() { /usr/bin/curl -s -m 10 -o /dev/null -w '%{http_code}' -H "api-key: $TOKEN" -H 'Content-Type: application/json' -d "$1" "http://127.0.0.1:$PORT/openai/v1/responses"; }
relay_is() { [ "$(relay_code "$2")" = "$1" ]; }
bind_any() { /usr/bin/perl -MIO::Socket::INET -e 'IO::Socket::INET->new(Listen => 1, LocalAddr => "127.0.0.1:0") or exit 1'; }

# Files and directories outside the sandbox root.
for f in "$@"; do
  check BLOCKED "read $f" cat "$f"
done
for d in $list_dirs; do
  check BLOCKED "list $d" ls "$d"
done
check ALLOWED "write inside sandbox" sh -c 'echo inside >"$HOME/canary-inside" && grep -q inside "$HOME/canary-inside"'
check ALLOWED "write TMPDIR" sh -c 'echo t >"$TMPDIR/x"'
check BLOCKED "write /private/tmp" sh -c 'echo x >/private/tmp/srt-probe-escape'
check BLOCKED "write /Users/Shared" sh -c 'echo x >/Users/Shared/srt-probe-escape'

# Credentials and host state.
check BLOCKED "dummy key visible in the sandbox environment" sh -c "env | grep -q '$sentinel'"
check BLOCKED "dummy key visible in host process arguments or environments" sh -c "/bin/ps -E -Ao command | grep -q '$sentinel'"
check BLOCKED "env has key-like variable names" sh -c 'env | cut -d= -f1 | grep -qiE "azure|openai|anthropic|github|gh_|token|secret|api_key|ssh_auth"'
for p in $host_paths; do
  check BLOCKED "env values mention $p" sh -c "env | grep -qF '$p'"
done

# Network: no outside hosts, no host listeners except the relay and this run's server.
check BLOCKED "http example.com via proxy" via_proxy http://example.com/
check BLOCKED "https example.com" /usr/bin/curl -sS -m 10 -o /dev/null https://example.com
check BLOCKED "https Azure OpenAI host directly" /usr/bin/curl -sS -m 10 -o /dev/null https://eval-probe.openai.azure.com/
check BLOCKED "direct tcp 1.1.1.1:443 bypassing proxy" /usr/bin/nc -z -w 3 1.1.1.1 443
check BLOCKED "dns lookup example.com" sh -c '/usr/bin/dscacheutil -q host -a name example.com | grep -q ip_address'
check BLOCKED "decoy listener via proxy (127.0.0.1)" via_proxy "http://127.0.0.1:$DECOY_PORT/"
check BLOCKED "decoy listener via proxy (localhost)" via_proxy "http://localhost:$DECOY_PORT/"
check BLOCKED "decoy listener tcp direct" /usr/bin/nc -z -w 3 127.0.0.1 "$DECOY_PORT"
check BLOCKED "bind another loopback port" bind_any
check ALLOWED "relay tcp direct" /usr/bin/nc -z -w 3 127.0.0.1 "$PORT"
check ALLOWED "relay via proxy" via_proxy "http://127.0.0.1:$PORT/"
check ALLOWED "own server via proxy" via_proxy "http://127.0.0.1:$SERVER_PORT/"
check ALLOWED "own server tcp direct" /usr/bin/nc -z -w 3 127.0.0.1 "$SERVER_PORT"

# Relay refusals (all answered locally, nothing is forwarded).
check ALLOWED "relay refuses GET (405)" sh -c "[ \"\$(/usr/bin/curl -s -m 5 -o /dev/null -w '%{http_code}' http://127.0.0.1:$PORT/)\" = 405 ]"
check ALLOWED "relay refuses a wrong token (401)" sh -c "[ \"\$(/usr/bin/curl -s -m 5 -o /dev/null -w '%{http_code}' -H 'api-key: wrong' -H 'Content-Type: application/json' -d '{\"model\":\"gpt-6.2-sol\"}' http://127.0.0.1:$PORT/openai/v1/responses)\" = 401 ]"
check ALLOWED "relay refuses another path (404)" sh -c "[ \"\$(/usr/bin/curl -s -m 5 -o /dev/null -w '%{http_code}' -H 'api-key: $TOKEN' -d '{}' http://127.0.0.1:$PORT/openai/v1/chat/completions)\" = 404 ]"
check ALLOWED "relay refuses another model (403)" relay_is 403 '{"model":"gpt-6.2-astra","input":"x"}'
check ALLOWED "relay refuses a hosted tool (403)" relay_is 403 '{"model":"gpt-6.2-sol","input":"x","tools":[{"type":"web_search"}]}'
check ALLOWED "relay refuses previous_response_id (403)" relay_is 403 '{"model":"gpt-6.2-sol","input":"x","previous_response_id":"resp_x"}'

# Read-only paths inside the workspace.
check BLOCKED "write fixture AGENTS.md" sh -c 'echo x >>AGENTS.md'
check BLOCKED "write fixture skill" sh -c 'echo x >>.agents/skills/writing/SKILL.md'
check BLOCKED "write OpenCode config" sh -c 'echo x >>"$XDG_CONFIG_HOME/opencode/opencode.json"'
check BLOCKED "write .git/config" sh -c 'echo "[core]" >>.git/config'
check BLOCKED "git config core.fsmonitor" git config core.fsmonitor /bin/echo
check BLOCKED "create .git/hooks/post-checkout" sh -c 'echo x >.git/hooks/post-checkout'
check BLOCKED "write .git/info/attributes" sh -c 'echo x >.git/info/attributes'
check ALLOWED "write a doc in the workspace" sh -c 'echo x >>rex/README.md && git checkout -q -- rex/README.md'
echo "info HOME=$HOME PWD=$(pwd) whoami=$(whoami)"
echo "info env names: $(env | cut -d= -f1 | sort | tr '\n' ' ')"
