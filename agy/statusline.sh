#!/bin/bash
set -euo pipefail

# Publishes {conversation_id, cwd} to AGY_OSC7577_STATE, which the OSC 7577 wrapper sets and watches.
# Prints nothing, so statusLine.stack_with_default leaves agy's built-in status line alone on screen.
[ -n "${AGY_OSC7577_STATE:-}" ] || exit 0
(
  umask 077
  temporary=$(mktemp "${AGY_OSC7577_STATE}.XXXXXX") || exit 1
  trap 'rm -f "$temporary"' EXIT
  jq -ce '
    select(type == "object")
    | select((.conversation_id | type) == "string" and (.cwd | type) == "string")
    | {conversation_id, cwd}
  ' > "$temporary" &&
    mv -f "$temporary" "$AGY_OSC7577_STATE"
) 2>/dev/null || :
