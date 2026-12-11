// What the sidebar knows per tab, and the commands it takes, parsed once. No Herdr calls here:
// main.js reads Herdr and acts on what these say.
//
// SidebarCommand, from `app-sidebar.<command>`:
//   { verb: "toggle", app }               toggle:<app>, an app in apps.js
//   { verb: "go", direction }             go:left|right|up|down
//   { verb: "open", target: FileTarget }  open:[<line>[:<column>]:]<absolute path>
//   { verb: "preview", path }             preview:<absolute path>
//   { verb: "hide", what: "preview" }     hide:preview
// FileTarget: { path, line, column }, line and column 1-based or null; a column only with a line.
// The senders (File Explorer, Go to File) only send absolute paths, so a leading number is never
// part of the path, and a path may hold colons.
//
// ShownState, what a tab's sidebar shows while the tab is focused:
//   { kind: "hidden" } | { kind: "app", app } | { kind: "preview", path }

import { APPS } from "./apps.js";

export function parseCommand(raw) {
  const at = raw.indexOf(":");
  const verb = at < 0 ? raw : raw.slice(0, at);
  const arg = at < 0 ? "" : raw.slice(at + 1);
  if (verb === "toggle") {
    if (!Object.hasOwn(APPS, arg)) throw new Error(`No app "${arg}" in app-sidebar/apps.js.`);
    return { verb, app: arg };
  }
  if (verb === "go") {
    if (!["left", "right", "up", "down"].includes(arg)) throw new Error(`No direction "${arg}" for app-sidebar.go.`);
    return { verb, direction: arg };
  }
  if (verb === "open") {
    const m = /^(?:(\d+)(?::(\d+))?:)?(\/.*)$/.exec(arg);
    if (!m) throw new Error(`app-sidebar.open takes [<line>[:<column>]:]<absolute path>, not "${arg}".`);
    return { verb, target: { path: m[3], line: m[1] ? Number(m[1]) : null, column: m[2] ? Number(m[2]) : null } };
  }
  if (verb === "preview") {
    if (!arg.startsWith("/")) throw new Error(`app-sidebar.preview takes an absolute path, not "${arg}".`);
    return { verb, path: arg };
  }
  if (verb === "hide" && arg === "preview") return { verb, what: "preview" };
  throw new Error(`Unknown sidebar command "${raw}".`);
}

export class TabState {
  shown = { kind: "hidden" };
  // The sidebar's weight against the tab's panes at 1, as it was last seen or dragged.
  ratio = SidebarState.DEFAULT_RATIO;
  // The tab's pane focused last, for leaving the sidebar.
  lastPane = null;

  // What `toggle:<app>` does, given whether the block shows this tab's sidebar:
  // { kind: "hide" } | { kind: "show", app } | { kind: "handoff", target: FileTarget }.
  // A handoff opens the previewed file in nvim; a preview that is not on screen has none.
  toggle(app, visible) {
    const shown = this.shown;
    if (visible && shown.kind === "app" && shown.app === app) return { kind: "hide" };
    if (visible && shown.kind === "preview" && app === "nvim") return { kind: "handoff", target: { path: shown.path, line: null, column: null } };
    return { kind: "show", app };
  }
}

export class SidebarState {
  // 40% of the row the sidebar shares with the panes.
  static DEFAULT_RATIO = 0.6667;
  tabs = new Map(); // tab id -> TabState

  tab(id) {
    let state = this.tabs.get(id);
    if (!state) this.tabs.set(id, (state = new TabState()));
    return state;
  }

  // Forgets the tabs not in `open`, the ids of the tabs that still exist.
  prune(open) {
    for (const id of this.tabs.keys()) if (!open.has(id)) this.tabs.delete(id);
  }
}
