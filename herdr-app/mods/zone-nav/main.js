// Moves the keyboard across the window's zones, left to right: the tab's panes, the
// app-sidebar block and the right panel (Files or Changes), skipping hidden ones. zones.js
// decides each move; this runs it. Herdr's pane.go alone reaches the panel's focusable mods
// but not the sidebar's terminal block, and does nothing while that block has the keyboard.
//
// Shown in main-copy as a floating block that draws nothing, so it always hears its keys
// (`zone-nav.go:<direction>[:panel]`, `zone-nav.find-file`, `zone-nav.close`). It
// also records each tab's last focused pane, for leaving the sidebar.
//
// `close` (Cmd+W) closes the focused pane, as Herdr's pane.close does, but while the sidebar has
// the keyboard it hides the sidebar instead: pane.close does nothing in a layout terminal block.
//
// The panel gets the keyboard through its mod's "focus" command, as a pane.go landing gives it,
// and Herdr's own focus stays on the pane (or the sidebar): the panel's Files tab follows that
// pane's folder. Herdr applies a command by the next turn of the script: `await cx.sleep(0)`
// after run("pane.go") shows where the focus went.

import { View, div } from "gpui-kit";
import { checking, focused, layout, nextCommand, notify, panes, run } from "herdr";
import { parseCommand, plan, zoneOf } from "./zones.js";

function find(node, id) {
  if (node?.id === id) return node;
  for (const c of node?.children ?? []) {
    const hit = find(c, id);
    if (hit) return hit;
  }
  return null;
}

// What the layout shows now: the sidebar's terminal (null while hidden or empty) and the panel's
// PanelState (zones.js), the mod in panel-body's shown child.
function shown() {
  const root = layout();
  const sidebar = find(root, "app-sidebar"), panel = find(root, "panel"), body = find(root, "panel-body");
  const active = body ? find(body, body.active) : null;
  return {
    sidebarTerminal: sidebar && !sidebar.hidden ? (sidebar.content?.terminal ?? null) : null,
    panel: { mod: panel && !panel.hidden ? (active?.content?.mod ?? null) : null },
  };
}

export default class ZoneNav extends View {
  init(_props, cx) {
    if (checking()) return;
    this.lastPane = new Map(); // tab id -> the pane focused last there
    cx.spawn(async (cx) => {
      for (;;) {
        const raw = await nextCommand();
        try {
          const command = parseCommand(raw);
          if (command.verb === "go") await this.go(command, cx);
          else if (command.verb === "close") this.close();
          else this.findFile();
        } catch (e) {
          notify({ title: "Zone navigation", body: String(e?.message ?? e), level: "error" });
        }
      }
    });
    cx.timer.every(250, () => this.record());
  }

  record() {
    const f = focused();
    if (f?.tab && f.pane) this.lastPane.set(f.tab, f.pane);
  }

  // The pane to go back to: the one Herdr has focused (also while the panel has the keyboard),
  // else the tab's last one (the sidebar has no pane).
  pane() {
    const f = focused();
    return f?.pane ?? (f?.tab ? this.lastPane.get(f.tab) : null) ?? panes().find((p) => p.tab === f?.tab)?.pane ?? null;
  }

  async go({ direction, fromPanel }, cx) {
    this.record();
    const f = focused();
    const { sidebarTerminal, panel } = shown();
    const from = zoneOf({ fromPanel, panel, sidebarTerminal, focused: f });
    if (!from) return;
    const step = plan({ from, direction, sidebar: Boolean(sidebarTerminal), panel });
    if (step.kind === "native") run("pane.go", { direction });
    else if (step.kind === "sidebar") run("pane.focus", { terminal: sidebarTerminal });
    else if (step.kind === "pane") {
      const pane = this.pane();
      if (pane) run("pane.focus", { pane });
    } else if (step.kind === "panel") run(`${step.mod}.focus`);
    else if (step.kind === "probe") {
      // Hidden for the one turn pane.go runs in, so pane.go can't land in the panel: a panel mod
      // that gets "focus" takes the keyboard back after the sidebar is focused. No frame is drawn
      // in between, so the terminals keep their sizes.
      if (step.hidePanel) run("layout.hide", { id: "panel" });
      run("pane.go", { direction: "right" });
      if (step.hidePanel) run("layout.show", { id: "panel" });
      await cx.sleep(0);
      if (focused()?.pane === f.pane) run("pane.focus", { terminal: sidebarTerminal });
    }
  }

  // Cmd+W: hides the sidebar while it has the keyboard, giving the keyboard back to the tab's
  // pane, and closes the focused pane otherwise. app-sidebar ends a preview's leaf and leaves
  // an app running.
  close() {
    this.record();
    const zone = zoneOf({ fromPanel: false, ...shown(), focused: focused() });
    if (zone !== "sidebar") {
      run("pane.close");
      return;
    }
    const pane = this.pane();
    if (pane) run("pane.focus", { pane });
    run("app-sidebar.hide");
  }

  // Cmd+O: shows the panel's Files tab and opens the search of the mod it holds. A Files copy
  // hears the command in the turn the panel shows it, also when it is drawn for the first time.
  findFile() {
    const mod = find(layout(), "files")?.content?.mod;
    if (!mod) throw new Error("This layout has no Files tab in its panel.");
    run("layout.select", { stack: "panel-body", child: "files" });
    run("layout.show", { id: "panel" });
    run(`${mod}.search`);
  }

  render() {
    return div();
  }
}
