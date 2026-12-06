#!/bin/bash
set -euo pipefail

# Based on Google's Antigravity CLI starter statusline.sh.
# Dotfiles customizations: replace artifacts, tasks, and sandbox with a 5-hour quota bar.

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

# ─── ANSI Helpers (Standard 16-color palette only) ───────────────────────────
R="\033[0m"         # Reset
B="\033[1m"         # Bold
I="\033[3m"         # Italic

# Foreground accents (Standard 16 colors)
FG_WHITE="\033[37m"

FG_GRAY="\033[90m"
FG_BRIGHT_RED="\033[91m"
FG_BRIGHT_GREEN="\033[92m"
FG_BRIGHT_YELLOW="\033[93m"
FG_BRIGHT_BLUE="\033[94m"
FG_BRIGHT_MAGENTA="\033[95m"
FG_BRIGHT_CYAN="\033[96m"
FG_BRIGHT_WHITE="\033[97m"

# Number Highlight Color
NUM_COLOR="${FG_BRIGHT_WHITE}${B}"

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

# ─── Parse JSON from stdin (Single jq pass for performance) ──────────────────
# Keep a non-empty value (COLS) on the last line so command substitution never
# strips trailing newlines needed by read -r.
{
  read -r STATE
  read -r USED_PCT
  read -r VCS_BRANCH
  read -r VCS_DIRTY
  read -r SUBAGENTS
  read -r MODEL
  read -r QUOTA_5H_PCT
  read -r QUOTA_5H_RESET_SECS
  read -r COLS
} <<< "$(
  jq -r '
    def pick_5h_bucket:
      (.quota // {}) as $q
      | ((.model.display_name // .model.id // "") | ascii_downcase) as $m
      | if ($m | test("claude|gpt")) and (($q["3p-5h"].remaining_fraction | type) == "number") then
          $q["3p-5h"]
        elif (($q["gemini-5h"].remaining_fraction | type) == "number") then
          $q["gemini-5h"]
        else
          ($q | to_entries | map(select((.key | endswith("-5h")) and ((.value.remaining_fraction | type) == "number"))) | .[0].value // null)
        end;

    pick_5h_bucket as $q5h
    | (.agent_state // "idle"),
      (.context_window.used_percentage // 0),
      (.vcs.branch // ""),
      (.vcs.dirty // false),
      (if .subagents | type == "array" then (.subagents | length) else 0 end),
      (.model.display_name // ""),
      (if $q5h != null then ($q5h.remaining_fraction * 100) else "none" end),
      (if $q5h != null and (($q5h.reset_in_seconds | type) == "number") then ($q5h.reset_in_seconds | floor) else 0 end),
      (.terminal_width // 80)
  ' <<< "$PAYLOAD" 2>/dev/null || printf "idle\n0\n\nfalse\n0\n\nnone\n0\n80\n"
)"

# ─── Computed Values ─────────────────────────────────────────────────────────
# Use LC_NUMERIC=C to prevent bash printf errors in locales that use commas for decimals
PCT_FMT=$(LC_NUMERIC=C printf "%.1f" "$USED_PCT")
PCT_INT=${USED_PCT%.*}; PCT_INT=${PCT_INT:-0}

# ─── State Indicator (No background colors) ──────────────────────────────────
case "$STATE" in
  idle)     S="${FG_BRIGHT_GREEN}${B}● READY${R}" ;;
  thinking) S="${FG_BRIGHT_YELLOW}${B}◆ THINKING${R}" ;;
  working)  S="${FG_BRIGHT_CYAN}${B}⚙ WORKING${R}" ;;
  tool_use) S="${FG_BRIGHT_MAGENTA}${B}🔧 TOOL${R}" ;;
  *)        S="${FG_WHITE}${B}⏳ $(echo "$STATE" | tr '[:lower:]' '[:upper:]')${R}" ;;
esac

# ─── VCS Branch ──────────────────────────────────────────────────────────────
V=""
if [ -n "$VCS_BRANCH" ]; then
  if [ "$VCS_DIRTY" = "true" ]; then
    V="${FG_GRAY} ╱ ${FG_BRIGHT_RED}${VCS_BRANCH}${FG_BRIGHT_YELLOW}*${R}"
  else
    V="${FG_GRAY} ╱ ${FG_BRIGHT_BLUE}${VCS_BRANCH}${R}"
  fi
fi

# ─── Model ───────────────────────────────────────────────────────────────────
M=""
if [ -n "$MODEL" ]; then
  M="${FG_GRAY} ╱ ${FG_BRIGHT_MAGENTA}${I}${MODEL}${R}"
fi

# ─── Context Bar ─────────────────────────────────────────────────────────────
BAR_LEN=15
if [ "$PCT_INT" -ge 90 ]; then
  CTX_BAR_COLOR="$FG_BRIGHT_RED"
elif [ "$PCT_INT" -ge 60 ]; then
  CTX_BAR_COLOR="$FG_BRIGHT_YELLOW"
else
  CTX_BAR_COLOR="$FG_BRIGHT_WHITE"
fi
CTX_BAR=$(render_bar "$PCT_INT" "$BAR_LEN")
CTX="${FG_GRAY}ctx ${CTX_BAR_COLOR}${CTX_BAR} ${NUM_COLOR}${PCT_FMT}%${R}"

# ─── 5-Hour Quota Bar (remaining %) ──────────────────────────────────────────
Q5H=""
if [ "$QUOTA_5H_PCT" != "none" ]; then
  Q5H_INT=$(LC_NUMERIC=C printf "%.0f" "$QUOTA_5H_PCT")
  if [ "$Q5H_INT" -le 10 ]; then
    Q5H_BAR_COLOR="$FG_BRIGHT_RED"
  elif [ "$Q5H_INT" -le 40 ]; then
    Q5H_BAR_COLOR="$FG_BRIGHT_YELLOW"
  else
    Q5H_BAR_COLOR="$FG_BRIGHT_WHITE"
  fi
  Q5H_BAR=$(render_bar "$Q5H_INT" "$BAR_LEN")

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
  Q5H="${FG_GRAY}5h ${Q5H_BAR_COLOR}${Q5H_BAR} ${NUM_COLOR}${Q5H_INT}%${R}${Q5H_RESET}"
fi

# ─── Stats & Separators ──────────────────────────────────────────────────────
SUB_FMT="${FG_GRAY}subagents ${NUM_COLOR}${SUBAGENTS}${R}"
DOT="${FG_GRAY} · ${R}"

# ─── Output ──────────────────────────────────────────────────────────────────
LINE1="${S}${M}${V}"
if [ -n "$Q5H" ]; then
  LINE2=" ${CTX}${DOT}${Q5H}${DOT}${SUB_FMT}"
  NARROW_LINE2="${CTX}${DOT}${Q5H}"
else
  LINE2=" ${CTX}${DOT}${SUB_FMT}"
  NARROW_LINE2="${CTX}"
fi

if [ "$COLS" -ge 120 ]; then
  # Wide: single line
  echo -e "${LINE1}${FG_GRAY}  │  ${R}${LINE2}"
elif [ "$COLS" -ge 80 ]; then
  # Medium: two-line layout with border
  echo -e "${FG_GRAY}╭─${R} ${LINE1}"
  echo -e "${FG_GRAY}╰─${R}${LINE2}"
else
  # Narrow: compact two-line, minimal chrome
  echo -e "${S}${M}"
  echo -e "${NARROW_LINE2}"
fi
