// The keys the panel takes while the tree or the shortcuts menu (`?`) has the keyboard, and the
// menu's rows. No Herdr or GPUI calls here: main.js does what an action says. A picker's keys are
// picker.js's. `?` reaches main.js as the `help` command from keys.json, so it is not here.
//
// PanelAction:
//   null                       not the panel's: the key goes on to the app (Cmd+Alt+Arrows)
//   { kind: "none" }           taken, nothing to do
//   { kind: "uncommitted" }    show the uncommitted scope
//   { kind: "pick", what }     open the picker, what "base", "commit" or "worktree"
//   { kind: "leave" }          keyboard back to the pane or sidebar
//   { kind: "tree", key }      a tree key for tree.js: "up", "down", "left", "right", "enter"
//   { kind: "close" }          close the menu (help only)
//   { kind: "scroll", delta }  move the menu's highlighted row by delta (help only, see helpRow)

// The menu's rows, in order. Keep in step with panelKey, helpKey and picker.js.
export const SHORTCUTS = [
  { keys: "u", what: "Uncommitted: the working tree against HEAD" },
  { keys: "b", what: "Pick a branch to compare the working tree with" },
  { keys: "g", what: "Pick a commit to show its changes" },
  { keys: "w", what: "Pick a worktree of this repository to review" },
  { keys: "↑ ↓", what: "Move; a file's diff shows once the selection rests" },
  { keys: "← →", what: "Close or open a folder" },
  { keys: "Enter", what: "Open the file in nvim, or close or open a folder" },
  { keys: "Picker", what: "Type to filter; ↑ ↓ or ⌃P ⌃N move, Enter picks, Esc cancels" },
  { keys: "Esc", what: "Close what is open, or keyboard back to the pane" },
  { keys: "⌘W", what: "Hide the panel" },
  { keys: "⌘⌥ Arrows", what: "Move to the sidebar or the panes" },
  { keys: "⌘⌥ H L", what: "Widen or narrow the panel" },
  { keys: "?", what: "Show or hide these shortcuts; ↑ ↓ scroll them" },
];

const TREE_KEYS = ["up", "down", "left", "right", "enter"];
const plain = (e) => {
  const m = e.modifiers ?? {};
  return !(m.control || m.alt || m.platform || m.function);
};

// The scope keys, which act from the tree and from the menu over it.
function scopeKey(e) {
  if (e.key_char === "u") return { kind: "uncommitted" };
  if (e.key_char === "b") return { kind: "pick", what: "base" };
  if (e.key_char === "g") return { kind: "pick", what: "commit" };
  if (e.key_char === "w") return { kind: "pick", what: "worktree" };
  return null;
}

// A key in the tree. e: a GPUI key event ({ key, key_char, modifiers }).
export function panelKey(e) {
  if (!plain(e)) return null;
  if (e.key === "escape") return { kind: "leave" };
  const scope = scopeKey(e);
  if (scope) return scope;
  return TREE_KEYS.includes(e.key) ? { kind: "tree", key: e.key } : null;
}

// A key while the menu shows over the tree ("tree") or a picker ("picker"). Esc closes it; over
// the tree the scope keys close it and act.
export function helpKey(e, over) {
  if (!plain(e)) return null;
  if (e.key === "escape") return { kind: "close" };
  if (e.key === "up" || e.key === "down") return { kind: "scroll", delta: e.key === "up" ? -1 : 1 };
  return (over === "tree" && scopeKey(e)) || { kind: "none" };
}

// The menu's highlighted row after moving it by delta, kept on SHORTCUTS: the menu scrolls to it.
export const helpRow = (row, delta) => Math.min(SHORTCUTS.length - 1, Math.max(0, row + delta));
