// What the sidebar knows per tab, and the commands it takes, parsed once. No Herdr calls here:
// main.js reads Herdr and acts on what these say.
//
// SidebarCommand, from `app-sidebar.<command>`:
//   { verb: "toggle", app }               toggle:<app>, an app in apps.js
//   { verb: "open", target: FileTarget }  open:[<line>[:<column>]:]<absolute path>
//   { verb: "preview", path }             preview:<absolute path>
//   { verb: "diff", path, base }          diff:[<base>:]<absolute path>, base a branch or null
//   { verb: "commit", path, sha }         commit:<sha>:<absolute path>, the commit's changes to it
//   { verb: "hide", what: "any" }         hide, whatever the tab's sidebar shows
//   { verb: "hide", what: "preview" }     hide:preview, only a preview
//   { verb: "show", request }           show:<JSON request>, from another mod (show.js)
// FileTarget: { path, line, column }, line and column 1-based or null; a column only with a line.
// The senders (file-tree, git-changes) only send absolute paths, so a leading number is never
// part of the path, and a path may hold colons. A git branch name holds no colon and does not
// start with a slash, so it never takes part of the path either, nor does a commit's hash, 7 to
// 64 hex digits (SHA-1 or SHA-256, full or abbreviated).
//
// ShownState, what a tab's sidebar shows while the tab is focused:
//   { kind: "hidden" } | { kind: "app", app } | { kind: "preview", path }
// A preview is the file in leaf or its changes in `leaf diff`; either is the tab's one leaf.

import { APPS } from "./apps.js";

export function parseCommand(raw) {
  const at = raw.indexOf(":");
  const verb = at < 0 ? raw : raw.slice(0, at);
  const arg = at < 0 ? "" : raw.slice(at + 1);
  if (verb === "toggle") {
    if (!Object.hasOwn(APPS, arg)) throw new Error(`No app "${arg}" in app-sidebar/apps.js.`);
    return { verb, app: arg };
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
  if (verb === "diff") {
    if (arg.startsWith("/")) return { verb, path: arg, base: null };
    const m = /^([^/:][^:]*):(\/.*)$/.exec(arg);
    if (!m) throw new Error(`app-sidebar.diff takes [<base>:]<absolute path>, not "${arg}".`);
    return { verb, path: m[2], base: m[1] };
  }
  if (verb === "commit") {
    const m = /^([0-9a-fA-F]{7,64}):(\/.*)$/.exec(arg);
    if (!m) throw new Error(`app-sidebar.commit takes <commit hash>:<absolute path>, not "${arg}".`);
    return { verb, path: m[2], sha: m[1] };
  }
  if (verb === "hide" && at < 0) return { verb, what: "any" };
  if (verb === "hide" && arg === "preview") return { verb, what: "preview" };
  if (verb === "show") return { verb, request: parseShowRequest(arg) };
  throw new Error(`Unknown sidebar command "${raw}".`);
}

function parseShowRequest(arg) {
  let r;
  try {
    r = JSON.parse(arg);
  } catch {
    throw new Error(`app-sidebar.show takes a JSON request, not "${arg}".`);
  }
  const text = (v) => typeof v === "string" && v !== "";
  if (!text(r?.id) || !text(r.tab)) throw new Error("app-sidebar.show needs an id and a tab.");
  if (!Object.hasOwn(APPS, r.app)) throw new Error(`No app "${r.app}" in app-sidebar/apps.js.`);
  if (!(typeof r.cwd === "string" && r.cwd.startsWith("/"))) throw new Error(`app-sidebar.show takes an absolute cwd, not ${JSON.stringify(r.cwd)}.`);
  if (!Number.isFinite(r.deadline)) throw new Error("app-sidebar.show needs a deadline.");
  return { id: r.id, tab: r.tab, app: r.app, cwd: r.cwd, deadline: r.deadline };
}

export class TabState {
  shown = { kind: "hidden" };
  // The sidebar's weight against the tab's panes at 1, as it was last seen or dragged.
  ratio = SidebarState.DEFAULT_RATIO;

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
