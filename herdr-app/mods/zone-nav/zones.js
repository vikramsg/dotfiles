// Which zone of the window has the keyboard and where a move goes from it. No Herdr calls here:
// main.js reads Herdr and runs the Step these give.
//
// The zones, left to right in main-copy's work-body: the tab's panes, the app-sidebar block (a
// terminal block) and the right panel (Files or Changes, each a focusable mod).
//
// ZoneCommand, from `zone-nav.<command>`:
//   { verb: "go", direction, claim }   go:left|right|up|down[:files|:changes]
//   { verb: "find-file" }              find-file
//   { verb: "close" }                  close
// `claim` is the panel tab the key came from: keys.json's `mod:file-tree` section sends
// `:files` and `mod:gitview` sends `:changes`, as Herdr says nowhere else that a panel mod
// has the keyboard. The global keys send none.
//
// Zone: "panes" | "sidebar" | "panel".
// Step, what a move does:
//   { kind: "native" }       pane.go
//   { kind: "probe", hidePanel }
//                            pane.go right, with the panel hidden around it when hidePanel;
//                            focus the sidebar when the focus stayed (the panes' right edge)
//   { kind: "sidebar" }      focus the sidebar's terminal
//   { kind: "pane" }         focus the tab's pane
//   { kind: "panel", mod }   give the panel's mod the keyboard (`<mod>.focus`)
//   { kind: "none" }

const DIRECTIONS = ["left", "right", "up", "down"];

// The mod each panel tab shows, so a key from that mod's own pane (gitview's Cmd+G tab) is
// not taken for the panel.
export const PANEL_MODS = { files: "file-tree", changes: "gitview" };

export function parseCommand(raw) {
  const [verb, direction, claim, ...rest] = raw.split(":");
  if ((verb === "find-file" || verb === "close") && direction === undefined) return { verb };
  if (verb !== "go" || rest.length) throw new Error(`Unknown zone-nav command "${raw}".`);
  if (!DIRECTIONS.includes(direction)) throw new Error(`No direction "${direction}" for zone-nav.go.`);
  if (claim !== undefined && !Object.hasOwn(PANEL_MODS, claim)) throw new Error(`No panel tab "${claim}" for zone-nav.go.`);
  return { verb, direction, claim: claim ?? null };
}

// The zone that has the keyboard, or null (an overlay's terminal, no tab).
//   claim: the command's claim. panel: { shown, active: panel-body's shown child }.
//   sidebarTerminal: the address the shown sidebar block holds, else null.
//   focused: herdr's focused(). paneMod: the `mod` of the focused pane, if it is a mod pane.
export function zoneOf({ claim, panel, sidebarTerminal, focused, paneMod }) {
  if (claim && panel.shown && panel.active === claim && paneMod !== PANEL_MODS[claim]) return "panel";
  if (focused?.pane) return "panes";
  if (focused?.terminal && focused.terminal === sidebarTerminal) return "sidebar";
  return null;
}

// Where `direction` goes from `from`. sidebar: whether it is shown. panel: the tab the shown
// panel shows ("files", "changes", or another child of the stack), null while hidden.
export function plan({ from, direction, sidebar, panel }) {
  if (from === "panes") {
    if (direction !== "right" || !sidebar) return { kind: "native" };
    return { kind: "probe", hidePanel: panel !== null };
  }
  if (from === "sidebar") {
    if (direction === "left") return { kind: "pane" };
    if (direction === "right" && Object.hasOwn(PANEL_MODS, panel ?? "")) return { kind: "panel", mod: PANEL_MODS[panel] };
    return { kind: "none" };
  }
  if (from === "panel" && direction === "left") return sidebar ? { kind: "sidebar" } : { kind: "pane" };
  return { kind: "none" };
}
