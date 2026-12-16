// Moves the keyboard across the window's zones, left to right: the tab's panes, the
// app-sidebar block and the right panel (Files or Changes), skipping hidden ones. zones.js
// decides each move; this runs it. Herdr's pane.go alone reaches the panel's focusable mods
// but not the sidebar's terminal block, and does nothing while that block has the keyboard.
//
// Shown in main-modded as a floating block that draws nothing, so it always hears its keys
// (`zone-nav.go:<direction>[:panel]`, `zone-nav.resize:<direction>[:panel]`,
// `zone-nav.find-file`, `zone-nav.close[:panel]`). It also records each tab's last focused
// pane, for leaving the sidebar.
//
// `close` (Cmd+W) closes the focused pane, as Herdr's pane.close does, but while the sidebar has
// the keyboard it hides the sidebar instead: pane.close does nothing in a layout terminal block.
// From the panel it hides the panel, as Herdr still has the pane behind it focused.
//
// `resize` (Cmd+Alt+H/J/K/L) runs Herdr's pane.resize while the panes have the keyboard. In the
// sidebar pane.resize fails, and from the panel it would resize the pane behind it, so there it
// moves the sidebar's or the panel's left border instead.
//
// The panel gets the keyboard through its mod's "focus" command, as a pane.go landing gives it,
// and Herdr's own focus stays on the pane (or the sidebar): the panel's Files tab follows that
// pane's folder. Herdr applies a command by the next turn of the script: `await cx.sleep(0)`
// after run("pane.go") shows where the focus went.

import { View, div } from "gpui-kit";
import { checking, focused, layout, nextCommand, notify, panes, run, settings, terminals } from "herdr";
import { RESIZE_PX, afterPanel, parseCommand, plan, resizeStep, zoneOf } from "./zones.js";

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

// main-modded's work-body row as zones.js's WorkBody. The row's width is the window's less the
// Spaces sidebar left of it and the divider between them, which are all the root row holds.
function workBody() {
  const root = layout(), body = find(root, "work-body"), spaces = find(root, "sidebar");
  if (!body) throw new Error("This layout has no work-body row to resize in.");
  const zoom = Number(settings().zoom) || 1;
  const left = spaces && !spaces.hidden ? (spaces.size?.px ?? 0) + (root.divider?.width ?? 0) : 0;
  const child = (id) => body.children.find((c) => c.id === id && !c.hidden) ?? null;
  const main = body.children.find((c) => c.content?.tab === "active");
  const sidebar = child("app-sidebar"), panel = child("panel");
  const padding = Array.isArray(body.padding) ? body.padding[1] : (body.padding ?? 0);
  return {
    width: globalThis.window.viewport_size().width / zoom - left,
    padding,
    gap: body.gap ?? 0,
    main: { id: main.id, weight: main.size?.weight ?? 1 },
    sidebar: sidebar && { weight: sidebar.size?.weight ?? 1, min: sidebar.min ?? null, max: sidebar.max ?? null },
    panel: panel && { px: panel.size?.px ?? 0, min: panel.min ?? null, max: panel.max ?? null },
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
          else if (command.verb === "resize") this.resize(command);
          else if (command.verb === "close") this.close(command);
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

  // Cmd+W: hides the panel or the sidebar while it has the keyboard, giving the keyboard to an
  // area that stays, and closes the focused pane otherwise. app-sidebar ends a preview's leaf and
  // leaves an app running. The panel's mod hears `hide` to drop what it has open, previews
  // waiting for the selection to rest included, so none shows after the panel went.
  close({ fromPanel }) {
    this.record();
    const f = focused(), { sidebarTerminal, panel } = shown();
    const zone = zoneOf({ fromPanel, panel, sidebarTerminal, focused: f });
    if (zone === "panel") {
      run(`${panel.mod}.hide`);
      // app-sidebar labels a preview's leaf `app-sidebar.app=leaf`; hiding the panel ends it.
      const preview = terminals().some((t) => t.address === sidebarTerminal && t.labels?.["app-sidebar.app"] === "leaf");
      if (afterPanel({ focused: f, sidebarTerminal, preview }).kind === "sidebar") run("pane.focus", { terminal: sidebarTerminal });
      else {
        const pane = this.pane();
        if (pane) run("pane.focus", { pane });
      }
      run("layout.hide", { id: "panel" });
      run("app-sidebar.hide:preview");
      return;
    }
    if (zone !== "sidebar") {
      // A panel's Cmd+W that arrives after the panel went closes nothing.
      if (!fromPanel) run("pane.close");
      return;
    }
    const pane = this.pane();
    if (pane) run("pane.focus", { pane });
    run("app-sidebar.hide");
  }

  resize({ direction, fromPanel }) {
    const { sidebarTerminal, panel } = shown();
    const zone = zoneOf({ fromPanel, panel, sidebarTerminal, focused: focused() });
    if (!zone) return;
    const step = resizeStep({ zone, direction, body: workBody() });
    if (step.kind === "pane") run("pane.resize", { direction, px: RESIZE_PX });
    else if (step.kind === "layout") for (const { id, size } of step.sizes) run("layout.resize", { id, ...size });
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
