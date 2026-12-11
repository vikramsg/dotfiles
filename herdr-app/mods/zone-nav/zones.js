// Which zone of the window has the keyboard and where a move goes from it. No Herdr calls here:
// main.js reads Herdr and runs the Step these give.
//
// The zones, left to right in main-copy's work-body: the tab's panes, the app-sidebar block (a
// terminal block) and the right panel (Files or Changes, each a focusable mod).
//
// ZoneCommand, from `zone-nav.<command>`:
//   { verb: "go", direction, fromPanel }   go:left|right|up|down[:panel]
//   { verb: "find-file" }                  find-file
//   { verb: "close" }                      close
// `fromPanel`: the key came from a panel mod's own keys.json section (`mod:file-tree`,
// `mod:git-changes`), which send `:panel`, as Herdr says nowhere else that a panel mod has the
// keyboard. The global keys send none.
//
// PanelState, what the layout shows in the panel: { mod }, the mod of panel-body's shown child,
// null while the panel is hidden. The layout owns which mod each tab holds; nothing here names one.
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

export function parseCommand(raw) {
  const [verb, direction, claim, ...rest] = raw.split(":");
  if ((verb === "find-file" || verb === "close") && direction === undefined) return { verb };
  if (verb !== "go" || rest.length) throw new Error(`Unknown zone-nav command "${raw}".`);
  if (!DIRECTIONS.includes(direction)) throw new Error(`No direction "${direction}" for zone-nav.go.`);
  if (claim !== undefined && claim !== "panel") throw new Error(`zone-nav.go takes ":panel" or nothing after the direction, not "${claim}".`);
  return { verb, direction, fromPanel: claim === "panel" };
}

// The zone that has the keyboard, or null (an overlay's terminal, no tab).
//   fromPanel: the command's. panel: PanelState.
//   sidebarTerminal: the address the shown sidebar block holds, else null.
//   focused: herdr's focused().
export function zoneOf({ fromPanel, panel, sidebarTerminal, focused }) {
  if (fromPanel && panel.mod !== null) return "panel";
  if (focused?.pane) return "panes";
  if (focused?.terminal && focused.terminal === sidebarTerminal) return "sidebar";
  return null;
}

// Where `direction` goes from `from`. sidebar: whether it is shown. panel: PanelState.
export function plan({ from, direction, sidebar, panel }) {
  if (from === "panes") {
    if (direction !== "right" || !sidebar) return { kind: "native" };
    return { kind: "probe", hidePanel: panel.mod !== null };
  }
  if (from === "sidebar") {
    if (direction === "left") return { kind: "pane" };
    if (direction === "right" && panel.mod !== null) return { kind: "panel", mod: panel.mod };
    return { kind: "none" };
  }
  if (from === "panel" && direction === "left") return sidebar ? { kind: "sidebar" } : { kind: "pane" };
  return { kind: "none" };
}
