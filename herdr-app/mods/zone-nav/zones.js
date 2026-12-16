// Which zone of the window has the keyboard and where a move goes from it. No Herdr calls here:
// main.js reads Herdr and runs the Step these give.
//
// The zones, left to right in main-modded's work-body: the tab's panes, the app-sidebar block (a
// terminal block) and the right panel (Files or Changes, each a focusable mod).
//
// ZoneCommand, from `zone-nav.<command>`:
//   { verb: "go", direction, fromPanel }       go:left|right|up|down[:panel]
//   { verb: "resize", direction, fromPanel }   resize:left|right|up|down[:panel]
//   { verb: "close", fromPanel }               close[:panel]
//   { verb: "find-file" }                      find-file
// `fromPanel`: the key came from a panel mod's own keys.json section (`mod:file-tree`,
// `mod:git-changes`), which send `:panel`, as Herdr says nowhere else that a panel mod has the
// keyboard. The global and layout keys send none.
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
  const [verb, ...args] = raw.split(":");
  if (verb === "find-file" && !args.length) return { verb };
  if (verb === "close" && args.length <= 1 && (args[0] ?? "panel") === "panel") return { verb, fromPanel: args[0] === "panel" };
  const [direction, claim, ...rest] = args;
  if ((verb !== "go" && verb !== "resize") || rest.length) throw new Error(`Unknown zone-nav command "${raw}".`);
  if (!DIRECTIONS.includes(direction)) throw new Error(`No direction "${direction}" for zone-nav.${verb}.`);
  if (claim !== undefined && claim !== "panel") throw new Error(`zone-nav.${verb} takes ":panel" or nothing after the direction, not "${claim}".`);
  return { verb, direction, fromPanel: claim === "panel" };
}

// The zone that has the keyboard, or null (an overlay's terminal, no tab, or a panel's key that
// arrives after the panel went, which must not act on the pane behind it).
//   fromPanel: the command's. panel: PanelState.
//   sidebarTerminal: the address the shown sidebar block holds, else null.
//   focused: herdr's focused().
export function zoneOf({ fromPanel, panel, sidebarTerminal, focused }) {
  if (fromPanel) return panel.mod !== null ? "panel" : null;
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

// How far a resize key moves a border, in px at zoom 1, as Herdr's pane.resize does.
export const RESIZE_PX = 40;
// Herdr's divider drag keeps both sides at least this wide.
const DRAG_FLOOR = 24;
const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));

// WorkBody, main-modded's work-body row as it is on screen: { width: the row's px at zoom 1,
// padding, gap, main: { id, weight }, sidebar: { weight, min, max } | null while hidden,
// panel: { px, min, max } | null while hidden }. min and max are null when unset.
//
// ResizeStep: { kind: "pane" } (Herdr's pane.resize) | { kind: "none" }
//   | { kind: "layout", sizes: [{ id, size: { px } | { weight } }] } (layout.resize each).
//
// The sidebar and the panel each move their left border: Left widens them, Right narrows them,
// and up and down move nothing. Each step starts from the width on screen, within its min and
// max, and stops where the panes would get narrower than the drag floor or the sidebar than its
// min. The sidebar's width is the share of the row the panes leave it, so its new width rescales
// both weights as a drag of that border does, and the panel keeps its width. The panel's is px.
export function resizeStep({ zone, direction, body }) {
  if (zone === "panes") return { kind: "pane" };
  if (direction !== "left" && direction !== "right") return { kind: "none" };
  const by = direction === "left" ? RESIZE_PX : -RESIZE_PX;
  const { main, sidebar, panel } = body;
  const sidebarMin = sidebar ? Math.max(DRAG_FLOOR, sidebar.min ?? 0) : 0;
  // The px the panes and the sidebar share, less the gaps between the row's shown children.
  const row = body.width - 2 * body.padding - body.gap * ((sidebar ? 1 : 0) + (panel ? 1 : 0));
  if (zone === "panel" && panel) {
    const now = clamp(panel.px, panel.min ?? DRAG_FLOOR, panel.max ?? Infinity);
    const room = row - DRAG_FLOOR - sidebarMin;
    const next = by > 0 ? Math.min(now + by, panel.max ?? Infinity, Math.max(now, room)) : Math.max(now + by, panel.min ?? DRAG_FLOOR);
    return next === now ? { kind: "none" } : { kind: "layout", sizes: [{ id: "panel", size: { px: next } }] };
  }
  if (zone !== "sidebar" || !sidebar) return { kind: "none" };
  const total = row - (panel ? clamp(panel.px, panel.min ?? DRAG_FLOOR, panel.max ?? Infinity) : 0);
  const hi = Math.min(sidebar.max ?? Infinity, total - DRAG_FLOOR);
  if (hi < sidebarMin) return { kind: "none" };
  const sum = main.weight + sidebar.weight;
  const now = clamp((total * sidebar.weight) / sum, sidebarMin, hi);
  const next = clamp(now + by, sidebarMin, hi);
  if (Math.abs(next - now) < 0.5) return { kind: "none" };
  return { kind: "layout", sizes: [{ id: main.id, size: { weight: (sum * (total - next)) / total } }, { id: "app-sidebar", size: { weight: (sum * next) / total } }] };
}

// Where the keyboard goes when Cmd+W hides the panel: back to the sidebar Herdr has focused,
// unless it shows a preview, which hiding the panel ends, else to the tab's pane.
//   focused: herdr's focused(). sidebarTerminal: as zoneOf's. preview: the sidebar shows one.
export function afterPanel({ focused, sidebarTerminal, preview }) {
  const sidebar = !focused?.pane && focused?.terminal != null && focused.terminal === sidebarTerminal;
  return sidebar && !preview ? { kind: "sidebar" } : { kind: "pane" };
}
