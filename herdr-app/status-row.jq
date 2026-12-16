# main-modded's status bar in equal thirds: Herdr's status, usage-limits centered, and a
# right third holding the date, the palette hint and Power Tools' Back and Forward, when
# installed. Only a bar this repository's installers made is changed: an earlier one becomes
# this bar, keeping the blocks it already had, and this bar itself stays as it is, sizes and
# props included. Any other bar fails, the layout left as it was, rather than lose a block.

# The palette hint's width: "⌘⇧P  commands" measured 94 px, plus 28 px padding and 10 to spare.
# The date beside it takes the rest of the right third.
def hint_px: 132;

def date_block: {id: "date-time", type: "block", size: {weight: 1}, content: {mod: "date-time"}};

def right($blocks): {id: "status-right", type: "row", size: {weight: 1}, resizable: false, children: $blocks};

# Paths to status bars. A status row or block is not searched inside: a status block in a
# row this file doesn't know is part of that row, not the bar.
def bars:
  if .id? == "status-row" or .id? == "status" then []
  else .children? // [] | to_entries[] | ["children", .key] + (.value | bars) end;

# A bar child's id, mod and side, and its children's when it is a row.
def part: [.id, .content.mod?, .content.props.side?] + (if .children? then [[.children[] | part]] else [] end);

# This bar as the installers make it, or nothing if it is not one they made.
def migrated:
  [.id, .content.mod?, [.children[]? | part]] as $shape
  | [["status", "status-side", "left"], ["usage-limits", "usage-limits", null]] as $ends
  | ["status-hint", "status-side", "right"] as $hint
  | ["back-forward", "back-and-forward", null] as $arrows
  | ["status-right", null, null, [["date-time", "date-time", null], $hint]] as $right
  | if $shape == ["status-row", null, $ends + [$right]]
      or $shape == ["status-row", null, $ends + [$right | .[3] += [$arrows]]] then .
    elif $shape == ["status-row", null, $ends + [$hint]] or $shape == ["status-row", null, $ends + [$hint, $arrows]] then
      .children = .children[0:2] + [right([date_block, (.children[2] | .size = {px: hint_px})] + .children[3:])]
    elif [
      ["status", "workspace-status", []],
      ["status", "usage-status", []],
      ["status-row", null, [["status", "workspace-status", null], ["usage-limits", "usage-limits", null], ["status-spacer", "spacer", null]]],
      ["status-row", null, [["status", "usage-status", null]]]
    ] | any(. == $shape) then
      {id: "status-row", type: "row", size: {px: 28}, resizable: false, children: [
        {id: "status", type: "block", size: {weight: 1}, content: {mod: "status-side", props: {side: "left"}}},
        {id: "usage-limits", type: "block", size: {weight: 1}, min: 130, content: {mod: "usage-limits"}},
        right([date_block, {id: "status-hint", type: "block", size: {px: hint_px}, content: {mod: "status-side", props: {side: "right"}}}])]}
    else empty end;

[bars] as $paths
| [$paths[] as $path | getpath($path) | migrated] as $bars
| if ($paths | length) == 1 and ($bars | length) == 1 then setpath($paths[0]; $bars[0])
  else error("main-modded's status bar is not one these installers made; left unchanged") end
