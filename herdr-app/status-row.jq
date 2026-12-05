# main-copy's status bar as three blocks: Herdr's status, usage-limits centered between,
# and the palette hint on the right. Only a bar this repository's installers made is
# changed: an earlier one becomes the three blocks, and the three blocks themselves stay as
# they are, sizes and props included, also with Power Tools' Back and Forward block or Live
# ports' block after them, in any order. Any other bar fails, the layout left as it was, rather
# than lose a block.

# Paths to status bars. A status row or block is not searched inside: a status block in a
# row this file doesn't know is part of that row, not the bar.
def bars:
  if .id? == "status-row" or .id? == "status" then []
  else .children? // [] | to_entries[] | ["children", .key] + (.value | bars) end;

# This bar as the three blocks, or nothing if it is not one the installers made.
def migrated:
  [.id, .content.mod?, [.children[]? | [.id, .content.mod?, .content.props.side?]]] as $shape
  | [["status", "status-side", "left"], ["usage-limits", "usage-limits", null], ["status-hint", "status-side", "right"]] as $three
  | [["back-forward", "back-and-forward", null], ["live-ports", "live-ports", null]] as $after
  | if $shape[0:2] == ["status-row", null] and $shape[2][0:3] == $three and ($shape[2][3:] - $after | length) == 0 then .
    elif [
      ["status", "workspace-status", []],
      ["status", "usage-status", []],
      ["status-row", null, [["status", "workspace-status", null], ["usage-limits", "usage-limits", null], ["status-spacer", "spacer", null]]],
      ["status-row", null, [["status", "usage-status", null]]]
    ] | any(. == $shape) then
      {id: "status-row", type: "row", size: {px: 28}, resizable: false, children: [
        {id: "status", type: "block", size: {weight: 1}, content: {mod: "status-side", props: {side: "left"}}},
        {id: "usage-limits", type: "block", size: {weight: 1}, min: 130, content: {mod: "usage-limits"}},
        {id: "status-hint", type: "block", size: {weight: 1}, content: {mod: "status-side", props: {side: "right"}}}]}
    else empty end;

[bars] as $paths
| [$paths[] as $path | getpath($path) | migrated] as $bars
| if ($paths | length) == 1 and ($bars | length) == 1 then setpath($paths[0]; $bars[0])
  else error("main-copy's status bar is not one these installers made; left unchanged") end
