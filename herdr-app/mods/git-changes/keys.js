// The keys the panel takes while the tree has the keyboard, and the shortcuts menu (`?`) that
// lists them. No Herdr or GPUI calls here: main.js does what an action says. A picker's search
// field has the keyboard while it is open, so its keys are picker.js's and main.js's bindings.
//
// Body, what the panel shows while the tree has the keyboard: "tree" or "help" (the menu).
// PanelAction:
//   null                       not the panel's: the key goes on to the app (Cmd+Alt+Arrows)
//   { kind: "none" }           taken, nothing to do
//   { kind: "uncommitted" }    show the uncommitted scope
//   { kind: "pick", what }     open the picker, what "base", "commit" or "worktree"
//   { kind: "help", open }     open or close the menu
//   { kind: "leave" }          keyboard back to the pane or sidebar
//   { kind: "tree", key }      a tree key for tree.js: "up", "down", "left", "right", "enter"
//   { kind: "scroll", delta }  move the menu's highlighted row by delta (see helpRow)

// The menu's rows, in order. Keep in step with panelKey.
export const SHORTCUTS = [
  { keys: "u", what: "Uncommitted: the working tree against HEAD" },
  { keys: "b", what: "Pick a branch to compare the working tree with" },
  { keys: "g", what: "Pick a commit to show its changes" },
  { keys: "w", what: "Pick a worktree of this repository to review" },
  { keys: "↑ ↓", what: "Move; a file's diff shows once the selection rests" },
  { keys: "← →", what: "Close or open a folder" },
  { keys: "Enter", what: "Open the file in nvim, or close or open a folder" },
  { keys: "Esc", what: "Keyboard back to the pane" },
  { keys: "⌘⌥ Arrows", what: "Move to the sidebar or the panes" },
  { keys: "?", what: "Show or hide these shortcuts; ↑ ↓ scroll them" },
];

const TREE_KEYS = ["up", "down", "left", "right", "enter"];

// e: a GPUI key event ({ key, key_char, modifiers }).
export function panelKey(body, e) {
  const m = e.modifiers ?? {};
  if (m.control || m.alt || m.platform || m.function) return null;
  const help = body === "help";
  if (e.key_char === "?") return { kind: "help", open: !help };
  if (e.key === "escape") return help ? { kind: "help", open: false } : { kind: "leave" };
  if (e.key_char === "u") return { kind: "uncommitted" };
  if (e.key_char === "b") return { kind: "pick", what: "base" };
  if (e.key_char === "g") return { kind: "pick", what: "commit" };
  if (e.key_char === "w") return { kind: "pick", what: "worktree" };
  if (help && (e.key === "up" || e.key === "down")) return { kind: "scroll", delta: e.key === "up" ? -1 : 1 };
  if (TREE_KEYS.includes(e.key)) return help ? { kind: "none" } : { kind: "tree", key: e.key };
  return null;
}

// The menu's highlighted row after moving it by delta, kept on SHORTCUTS: the menu scrolls to it.
export const helpRow = (row, delta) => Math.min(SHORTCUTS.length - 1, Math.max(0, row + delta));
