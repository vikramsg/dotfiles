// What file-tree's keys do in each of its layers, which one has the keyboard, and its shortcuts
// list. No Herdr or GPUI calls here: main.js does what an intent says.
//
// The layers, bottom to top, each closed by Esc before the one below it:
//   mode   "tree" | "search": the tree, or the search field over it
//   layer  null | Layer: a menu, a prompt or a confirmation, over the tree
//   help   null | { row }: the shortcuts, over everything; row is the highlighted one
// Layer:
//   { kind: "menu", target, at }                    target: actions.js's Target; at: item
//   { kind: "prompt", action, target, error }       action "add" | "folder" | "rename"
//   { kind: "confirm", target, error }              delete target?
// `?` reaches main.js as the `help` command from keys.json, so it is not here.

import { menuItems } from "./actions.js";

const plain = (e) => {
  const m = e.modifiers ?? {};
  return !(m.control || m.alt || m.platform || m.function);
};

// The keys that pick an action, in the tree and in the menu.
const ACTION_KEYS = { a: "add", r: "rename", d: "delete", y: "copy" };
const TREE_KEYS = { up: "up", down: "down", left: "left", right: "right", enter: "enter", k: "up", j: "down", h: "left", l: "l" };

// A key in the tree. null: not the tree's, it goes on (Cmd+Alt+Arrows). Intents:
//   { kind: "tree", key }     a key for Tree.key
//   { kind: "search" }  { kind: "leave" }  { kind: "menu" }
//   { kind: "act", action }   "add" | "rename" | "delete" | "copy" on the selected row
export function treeKey(e) {
  if (e.key === "f10" && e.modifiers?.shift && !e.modifiers?.control && !e.modifiers?.alt && !e.modifiers?.platform) return { kind: "menu" };
  if (!plain(e) || e.modifiers?.shift) return null;
  if (e.key === "escape") return { kind: "leave" };
  if (e.key_char === "/") return { kind: "search" };
  const action = ACTION_KEYS[e.key_char];
  if (action) return { kind: "act", action };
  const key = TREE_KEYS[e.key] ?? TREE_KEYS[e.key_char];
  return key ? { kind: "tree", key } : null;
}

// A key in the menu, which acts on its own target. Every plain key is taken.
//   { kind: "move", by }  { kind: "run", item }  { kind: "close" }  { kind: "none" }
export function menuKey(e, menu) {
  if (e.key === "f10" && e.modifiers?.shift) return { kind: "close" };
  if (!plain(e)) return null;
  const items = menuItems(menu.target);
  if (e.key === "escape") return { kind: "close" };
  if (e.key === "up" || e.key_char === "k") return { kind: "move", by: -1 };
  if (e.key === "down" || e.key_char === "j") return { kind: "move", by: 1 };
  if (e.key === "enter") return { kind: "run", item: items[menu.at].id };
  const item = items.find((i) => i.id === ACTION_KEYS[e.key_char]);
  return item ? { kind: "run", item: item.id } : { kind: "none" };
}

export const moveMenu = (menu, by) => ({ ...menu, at: Math.max(0, Math.min(menuItems(menu.target).length - 1, menu.at + by)) });

// A key while the delete confirmation shows: y deletes, n or Esc keeps; Enter does nothing.
export function confirmKey(e) {
  if (!plain(e)) return null;
  if (e.key_char === "y") return { kind: "delete" };
  if (e.key_char === "n" || e.key === "escape") return { kind: "close" };
  return { kind: "none" };
}

// A key in a prompt's field: Esc cancels; the field keeps every other key.
export function promptKey(e) {
  return e.key === "escape" && plain(e) ? { kind: "close" } : null;
}

// A key while the shortcuts show: Up and Down (or k and j) scroll, Esc closes.
export function helpKey(e) {
  if (!plain(e)) return null;
  if (e.key === "escape") return { kind: "close" };
  if (e.key === "up" || e.key_char === "k") return { kind: "scroll", by: -1 };
  if (e.key === "down" || e.key_char === "j") return { kind: "scroll", by: 1 };
  return { kind: "none" };
}

// What has the keyboard: "root" (the panel's own handle: tree, menu, confirmation and help),
// "search" (the search field) or "name" (a prompt's field).
export function focusOf({ mode, layer, help }) {
  if (help) return "root";
  if (layer?.kind === "prompt") return "name";
  if (mode === "search" && !layer) return "search";
  return "root";
}

// The shortcuts list, in order.
export const SHORTCUTS = [
  { keys: "↑ ↓  j k", what: "Move; a file previews once the selection rests" },
  { keys: "← h", what: "Close a folder, or go to its parent" },
  { keys: "→ l", what: "Open a folder; l on a file opens it in nvim" },
  { keys: "Enter", what: "Open the file in nvim, or open or close a folder" },
  { keys: "a", what: "New file or folder here; end with / for a folder" },
  { keys: "r", what: "Rename" },
  { keys: "d", what: "Delete, after y to confirm" },
  { keys: "y", what: "Copy the path" },
  { keys: "⇧F10", what: "Menu for the selected row; right-click for any row" },
  { keys: "/  ⌘O", what: "Search the project's files" },
  { keys: "Esc", what: "Close what is open, or keyboard back to the pane" },
  { keys: "⌘W", what: "Hide the panel" },
  { keys: "⌘⌥ Arrows", what: "Move to the sidebar or the panes" },
  { keys: "⌘⌥ H L", what: "Widen or narrow the panel" },
  { keys: "?", what: "Show or hide these shortcuts; ↑ ↓ scroll them" },
];

export const helpRow = (row, by) => Math.min(SHORTCUTS.length - 1, Math.max(0, row + by));
