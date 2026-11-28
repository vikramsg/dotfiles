# main-copy's status bar as three blocks: Herdr's status, usage-limits centered between,
# and the palette hint on the right. Rewrites only a bar this repository's installers
# made, and fails (the layout left as it was) on any other, rather than lose a block.

def shape: [.id, .content.mod?];
def blocks: [.children[]? | shape];

def recognized:
  if .id == "status-row" then
    blocks as $b
    | $b == [["status", "workspace-status"], ["usage-limits", "usage-limits"], ["status-spacer", "spacer"]]
      or $b == [["status", "usage-status"]]
      or $b == [["status", "status-side"], ["usage-limits", "usage-limits"], ["status-hint", "status-side"]]
  elif .id == "status" then
    .content.mod? == "workspace-status" or .content.mod? == "usage-status"
  else false end;

def row: {id: "status-row", type: "row", size: {px: 28}, resizable: false, children: [
  {id: "status", type: "block", size: {weight: 1}, content: {mod: "status-side", props: {side: "left"}}},
  {id: "usage-limits", type: "block", size: {weight: 1}, min: 130, content: {mod: "usage-limits"}},
  {id: "status-hint", type: "block", size: {weight: 1}, content: {mod: "status-side", props: {side: "right"}}}]};

# A status row is never searched inside: a row this file doesn't know is someone else's,
# and a status block in it is not the bar.
def bars:
  if type != "object" then empty
  elif .id == "status-row" or recognized then .
  else .children[]? | bars end;

def replaced:
  if type != "object" then .
  elif .id == "status-row" or recognized then row
  elif has("children") then .children |= map(replaced)
  else . end;

[bars] as $found
| if ($found | length) == 1 and ($found[0] | recognized) then replaced
  else error("main-copy's status bar is not one these installers made; left unchanged") end
