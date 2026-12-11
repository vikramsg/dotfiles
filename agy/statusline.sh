#!/bin/bash
set -euo pipefail

# Prints the active model family's 5-hour quota bar below agy's built-in status line
# (statusLine.stack_with_default), and publishes {conversation_id, cwd} to AGY_OSC7577_STATE,
# which the OSC 7577 wrapper sets and watches. Prints nothing when the payload has no 5-hour bucket.

# Bash reads the entire payload without a cat process, including JSON without a final newline.
PAYLOAD=""
IFS= read -r -d '' PAYLOAD || :
if [ -n "${AGY_OSC7577_STATE:-}" ]; then
  (
    umask 077
    temporary=$(mktemp "${AGY_OSC7577_STATE}.XXXXXX") || exit 1
    trap 'rm -f "$temporary"' EXIT
    jq -ce '
      select(type == "object")
      | select((.conversation_id | type) == "string" and (.cwd | type) == "string")
      | {conversation_id, cwd}
    ' <<< "$PAYLOAD" > "$temporary" &&
      mv -f "$temporary" "$AGY_OSC7577_STATE"
  ) 2>/dev/null || :
fi

# ─── 5-hour bucket: 3p-5h for Claude/GPT, gemini-5h otherwise, else the first *-5h ──
QUOTA_5H=$(
  jq -r '
    (.quota // {}) as $q
    | ((.model.display_name // .model.id // "") | ascii_downcase) as $m
    | if ($m | test("claude|gpt")) and (($q["3p-5h"].remaining_fraction | type) == "number") then
        $q["3p-5h"]
      elif (($q["gemini-5h"].remaining_fraction | type) == "number") then
        $q["gemini-5h"]
      else
        ($q | to_entries | map(select((.key | endswith("-5h")) and ((.value.remaining_fraction | type) == "number"))) | .[0].value // empty)
      end
    | "\(.remaining_fraction * 100) \(if (.reset_in_seconds | type) == "number" then (.reset_in_seconds | floor) else 0 end)"
  ' <<< "$PAYLOAD" 2>/dev/null
) || exit 0
[ -n "$QUOTA_5H" ] || exit 0
read -r QUOTA_5H_PCT QUOTA_5H_RESET_SECS <<< "$QUOTA_5H"

# ─── ANSI Helpers (Standard 16-color palette only) ───────────────────────────
R="\033[0m"
B="\033[1m"
FG_GRAY="\033[90m"
FG_BRIGHT_RED="\033[91m"
FG_BRIGHT_YELLOW="\033[93m"
FG_BRIGHT_WHITE="\033[97m"

# ─── Bar Renderer (15 segments, fine-grain Unicode) ──────────────────────────
render_bar() {
  local pct_int="$1"
  local bar_len="$2"
  local filled remainder bar i

  if [ "$pct_int" -lt 0 ]; then
    pct_int=0
  elif [ "$pct_int" -gt 100 ]; then
    pct_int=100
  fi

  filled=$((pct_int * bar_len / 100))
  remainder=$(( (pct_int * bar_len) % 100 ))
  bar=""
  for ((i = 0; i < bar_len; i++)); do
    if [ "$i" -lt "$filled" ]; then
      bar="${bar}█"
    elif [ "$i" -eq "$filled" ]; then
      if [ "$remainder" -ge 75 ]; then
        bar="${bar}▓"
      elif [ "$remainder" -ge 50 ]; then
        bar="${bar}▒"
      elif [ "$remainder" -ge 25 ]; then
        bar="${bar}░"
      else
        bar="${bar}·"
      fi
    else
      bar="${bar}·"
    fi
  done
  printf "%s" "$bar"
}

# ─── 5-Hour Quota Bar (remaining %) ──────────────────────────────────────────
# Use LC_NUMERIC=C to prevent bash printf errors in locales that use commas for decimals
Q5H_INT=$(LC_NUMERIC=C printf "%.0f" "$QUOTA_5H_PCT")
if [ "$Q5H_INT" -le 10 ]; then
  Q5H_BAR_COLOR="$FG_BRIGHT_RED"
elif [ "$Q5H_INT" -le 40 ]; then
  Q5H_BAR_COLOR="$FG_BRIGHT_YELLOW"
else
  Q5H_BAR_COLOR="$FG_BRIGHT_WHITE"
fi
Q5H_BAR=$(render_bar "$Q5H_INT" 15)

Q5H_RESET=""
if [ "$QUOTA_5H_RESET_SECS" -gt 0 ] && [ "$Q5H_INT" -lt 100 ]; then
  Q5H_HRS=$((QUOTA_5H_RESET_SECS / 3600))
  Q5H_MINS=$(( (QUOTA_5H_RESET_SECS % 3600) / 60 ))
  if [ "$Q5H_HRS" -gt 0 ] && [ "$Q5H_MINS" -gt 0 ]; then
    Q5H_RESET=" ${FG_GRAY}${Q5H_HRS}h${Q5H_MINS}m${R}"
  elif [ "$Q5H_HRS" -gt 0 ]; then
    Q5H_RESET=" ${FG_GRAY}${Q5H_HRS}h${R}"
  elif [ "$Q5H_MINS" -gt 0 ]; then
    Q5H_RESET=" ${FG_GRAY}${Q5H_MINS}m${R}"
  else
    Q5H_RESET=" ${FG_GRAY}<1m${R}"
  fi
fi

echo -e "${FG_GRAY}5h ${Q5H_BAR_COLOR}${Q5H_BAR} ${FG_BRIGHT_WHITE}${B}${Q5H_INT}%${R}${Q5H_RESET}"
