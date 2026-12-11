#!/bin/bash
set -euo pipefail

# Replaces agy's built-in status line with one row in the built-in row's colours and placement:
# "? for shortcuts" on the left and, flush with the right edge, the mode, model, effort and the
# active model family's weekly and 5-hour quota meters, joined by " · " and leaving out any part
# the payload lacks.
# Also publishes {conversation_id, cwd} to AGY_OSC7577_STATE, which the OSC 7577 wrapper sets and watches.
# Prints nothing when the payload is not a JSON object or has none of the right-hand parts.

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

# ─── Row ─────────────────────────────────────────────────────────────────────
# jq builds the whole row because fitting it to terminal_width needs every part's width, and jq
# counts code points whatever locale agy runs the script under.
# Buckets: 3p-<period> for Claude/GPT, gemini-<period> otherwise, else the first *-<period>.
# Reset text is empty at 100% or when reset_in_seconds is missing or not positive.
# Colours are the built-in row's: hint 90, mode 33, model, effort and separators dim, and each
# meter green above 50%, yellow above 20%, red otherwise.
# When the row is wider than terminal_width, it drops the hint, then effort, mode and model; the
# meters stay, and agy truncates them if even they do not fit. A row without meters that does
# not fit prints nothing.
LINE=$(
  jq -r '
    def name:
      if (.model.display_name | type) == "string" and .model.display_name != "" then .model.display_name
      elif (.model.id | type) == "string" then .model.id
      else "" end;
    def text_field: if type == "string" then . else "" end;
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
    def sgr($codes): "\u001b[\($codes)m\(.)\u001b[m";
    # One eighth-block per 12.5%, rounded up; the index is clamped so 0% and below show the
    # lowest block and 100% the full one.
    def meter($reset):
      pct as $p
      | ["▁", "▂", "▃", "▄", "▅", "▆", "▇", "█"][[[($p * 8 / 100 | ceil) - 1, 0] | max, 7] | min]
      | "\(.) \($p)%" + (if $reset == "" then "" else "(\($reset))" end)
      | {text: ., styled: sgr(if $p > 50 then "32" elif $p > 20 then "33" else "31" end)};
    # drop: the order parts leave a row that is too wide; meters never leave.
    def part($drop; $codes): {text: ., styled: sgr($codes), drop: $drop};
    def width: if . == [] then 0 else map(.text | length) | add + 3 * (length - 1) end;
    def spaces: [range(0; .)] | map(" ") | join("");

    (.model.effort | text_field) as $effort
    | (name | if $effort != "" and (ascii_downcase | endswith(" (" + ($effort | ascii_downcase) + ")"))
              then .[0:length - ($effort | length) - 3] else . end) as $model
    | pick("weekly") as $wk
    | pick("5h") as $h5
    | [
        (.cycle_mode | text_field | select(. != "") | part(3; "33")),
        ($model | select(. != "") | part(4; "2")),
        ($effort | select(. != "") | part(2; "2")),
        ($wk | select(.) | meter(weekly_reset) + {drop: 5}),
        ($h5 | select(.) | meter(five_hour_reset) | {text: ("5h " + .text), styled: ("5h" | sgr("2")) + " " + .styled, drop: 5})
      ] as $parts
    | select($parts != [])
    | "? for shortcuts" as $hint
    | .terminal_width as $columns
    | if ($columns | type) != "number" then {hint: false, parts: $parts, gap: 0}
      else first(
        (range(0; 5) as $level
          | {hint: ($level == 0), parts: ($parts | map(select(.drop > $level)))}
          | select((if .hint then ($hint | length) + 2 else 0 end) + (.parts | width) <= $columns)),
        {hint: false, parts: ($parts | map(select(.drop == 5)))}
      )
      | .gap = $columns - (.parts | width) - (if .hint then $hint | length else 0 end) end
    | select(.parts != [])
    | (if .hint then ($hint | sgr("90")) else "" end)
      + ([.gap, 0] | max | spaces)
      + (.parts | map(.styled) | join(" · " | sgr("2")))
  ' <<< "$PAYLOAD" 2>/dev/null
) || exit 0

[ -n "$LINE" ] || exit 0
printf '%s\n' "$LINE"
