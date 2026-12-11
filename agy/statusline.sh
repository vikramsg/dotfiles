#!/bin/bash
set -euo pipefail

# Replaces agy's built-in status line with one row: the model, the active model family's weekly
# quota and its 5-hour quota bar, joined by " · " and leaving out any part the payload lacks.
# Also publishes {conversation_id, cwd} to AGY_OSC7577_STATE, which the OSC 7577 wrapper sets and watches.
# Prints nothing when the payload is not a JSON object or has none of the three parts.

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

# ─── Display fields, joined by \x1f so empty fields survive read ─────────────
# Buckets: 3p-<period> for Claude/GPT, gemini-<period> otherwise, else the first *-<period>.
# Reset text is empty at 100% or when reset_in_seconds is missing or not positive.
FIELDS=$(
  jq -r '
    def name:
      if (.model.display_name | type) == "string" and .model.display_name != "" then .model.display_name
      elif (.model.id | type) == "string" then .model.id
      else "" end;
    def usable: (.remaining_fraction | type) == "number";
    def pick($period):
      (.quota // {}) as $q
      | if (name | ascii_downcase | test("claude|gpt")) and ($q["3p-" + $period] | usable) then $q["3p-" + $period]
        elif ($q["gemini-" + $period] | usable) then $q["gemini-" + $period]
        else ($q | to_entries | map(select((.key | endswith("-" + $period)) and (.value | usable))) | .[0].value) end;
    def pct: .remaining_fraction * 100 | round;
    def reset_secs:
      if pct < 100 and (.reset_in_seconds | type) == "number" and .reset_in_seconds > 0 then .reset_in_seconds | floor else null end;
    def weekly_reset:
      reset_secs
      | if . == null then ""
        elif . >= 86400 then "\(. / 86400 | floor)d"
        elif . >= 3600 then "\(. / 3600 | floor)h"
        elif . >= 60 then "\(. / 60 | floor)m"
        else "<1m" end;
    def five_hour_reset:
      reset_secs
      | if . == null then ""
        else (. / 3600 | floor) as $h | (. % 3600 / 60 | floor) as $m
          | if $h > 0 and $m > 0 then "\($h)h\($m)m"
            elif $h > 0 then "\($h)h"
            elif $m > 0 then "\($m)m"
            else "<1m" end
        end;
    pick("weekly") as $wk
    | pick("5h") as $h5
    | [name, ($wk | if . then pct else "" end), ($wk | if . then weekly_reset else "" end),
       ($h5 | if . then pct else "" end), ($h5 | if . then five_hour_reset else "" end)]
    | map(tostring) | join("\u001f")
  ' <<< "$PAYLOAD" 2>/dev/null
) || exit 0
IFS=$'\x1f' read -r MODEL WK_PCT WK_RESET H5_PCT H5_RESET <<< "$FIELDS" || :

# ─── ANSI Helpers (Standard 16-color palette only) ───────────────────────────
R=$'\033[0m'
B=$'\033[1m'
FG_GRAY=$'\033[90m'
FG_BRIGHT_RED=$'\033[91m'
FG_BRIGHT_YELLOW=$'\033[93m'
FG_BRIGHT_WHITE=$'\033[97m'

quota_color() {
  if [ "$1" -le 10 ]; then
    printf "%s" "$FG_BRIGHT_RED"
  elif [ "$1" -le 40 ]; then
    printf "%s" "$FG_BRIGHT_YELLOW"
  else
    printf "%s" "$FG_BRIGHT_WHITE"
  fi
}

# ─── Bar Renderer (15 segments, fine-grain Unicode) ──────────────────────────
render_bar() {
  local pct_int="$1"
  local bar_len=15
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

# ─── Parts ───────────────────────────────────────────────────────────────────
LINE=""
append() {
  if [ -n "$LINE" ]; then
    LINE="${LINE}${FG_GRAY} · ${R}"
  fi
  LINE="${LINE}$1"
}

if [ -n "$MODEL" ]; then
  append "${FG_BRIGHT_WHITE}${MODEL}${R}"
fi

if [ -n "$WK_PCT" ]; then
  WK_PART="${FG_GRAY}wk $(quota_color "$WK_PCT")${B}${WK_PCT}%${R}"
  if [ -n "$WK_RESET" ]; then
    WK_PART="${WK_PART}${FG_GRAY}(${WK_RESET})${R}"
  fi
  append "$WK_PART"
fi

if [ -n "$H5_PCT" ]; then
  H5_PART="${FG_GRAY}5h $(quota_color "$H5_PCT")$(render_bar "$H5_PCT") ${FG_BRIGHT_WHITE}${B}${H5_PCT}%${R}"
  if [ -n "$H5_RESET" ]; then
    H5_PART="${H5_PART} ${FG_GRAY}${H5_RESET}${R}"
  fi
  append "$H5_PART"
fi

[ -n "$LINE" ] || exit 0
printf '%s\n' "$LINE"
