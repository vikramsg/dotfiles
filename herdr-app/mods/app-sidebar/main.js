// A full-height sidebar for terminal apps: the layout's `app-sidebar` block,
// beside the panes, showing one terminal at a time. Each tab has its own
// instance of each app in apps.js, found by its labels and started on the
// tab's machine in its focused pane's folder. Hiding the block leaves the app
// running, state and all. What each tab's sidebar shows, and its width, is kept
// in state.js's SidebarState, in memory only.
//
// Roles, by props:
// - {role: "sync"}: a floating block that draws nothing. It takes the
//   `app-sidebar.<command>` key commands state.js parses, and when the shown tab
//   changes it shows that tab's app or preview at that tab's width, or hides the
//   block if the tab has none open.
// - none: the block itself before any app is put in it; draws nothing.
//
// `app-sidebar.open:...` (file-tree's and git-changes' double-click and Enter)
// opens a file in the tab's sidebar nvim, through the socket each app is given
// as $APP_SIDEBAR_SOCK, on the tab's machine. `app-sidebar.preview:<path>`
// (file-tree's click and arrows) shows the file in a leaf the tab runs only
// while it previews, and `app-sidebar.diff:[<base>:]<path>`
// and `app-sidebar.commit:<sha>:<path>` (git-changes') show its changes, or a
// commit's, in `leaf diff` in that same leaf; all leave the keyboard
// where it is. `app-sidebar.hide` (zone-nav's Cmd+W in the sidebar) hides the
// sidebar, and `app-sidebar.hide:preview` (files-panel, changes-panel) hides only a preview;
// either ends a preview's leaf. Moving the keyboard in and out of the sidebar
// is zone-nav's.
//
// `app-sidebar.show:<request>` (worktree-new) shows an app in a given tab without moving the
// keyboard and answers in shared state; state.js describes the request and its answers.
// `toggle:<app>` is the keyboard's: it shows and focuses the app, or hides it.

import { View, div } from "gpui-kit";
import { checking, exec, focused, hc, layout, nextCommand, notify, props, run, setShared, shared, spaces, terminals } from "herdr";
import { APPS, commitDiffCommand, diffCommand, previewCommand } from "./apps.js";
import { RESULTS_KEY, SidebarState, afterStart, parseCommand, planShow, recordOutcome } from "./state.js";

const ID = "app-sidebar";
const TAB = "app-sidebar.tab";
const APP = "app-sidebar.app";

function find(node, id) {
  if (node?.id === id) return node;
  for (const c of node?.children ?? []) {
    const hit = find(c, id);
    if (hit) return hit;
  }
  return null;
}

// The layout block that shows the focused tab's panes.
function findPanes(node) {
  if (node?.content?.tab === "active") return node;
  for (const c of node?.children ?? []) {
    const hit = findPanes(c);
    if (hit) return hit;
  }
  return null;
}

// The block, right of the tab's panes, for a layout that lost it or never had
// it (`just herdr-app` adds it to main-copy). Returns it, added to `tree`.
function addBlock(tree) {
  const block = { id: ID, type: "block", size: { weight: SidebarState.DEFAULT_RATIO }, min: 320, radius: 6, border: { width: 1, color: "border" }, focus: { border: { width: 1, color: "accent" } } };
  const row = (function parentOf(node) {
    if (node.children?.some((c) => c.content?.tab === "active")) return node;
    for (const c of node.children ?? []) {
      const hit = parentOf(c);
      if (hit) return hit;
    }
    return null;
  })(tree);
  if (!row || row.type !== "row") throw new Error("This layout has no row beside its tab's panes for the sidebar.");
  const at = row.children.findIndex((c) => c.content?.tab === "active");
  row.children.splice(at + 1, 0, block);
  return block;
}

// Run in the sidebar's nvim with [path, line, column] as _A, line and column 1-based or
// vim.NIL (truthy in Lua, hence the type checks): picks a window holding a file (not the
// explorer's, a nofile buffer), opens the path there and puts the cursor at the line and
// column, each clamped to the file.
const OPEN_LUA = [
  "(function(a)",
  "local p, l, c = a[1], a[2], a[3]",
  "for _, w in ipairs(vim.api.nvim_tabpage_list_wins(0)) do",
  "local b = vim.api.nvim_win_get_buf(w)",
  'if vim.bo[b].buftype == "" and vim.api.nvim_win_get_config(w).relative == "" then vim.api.nvim_set_current_win(w) break end',
  "end",
  "vim.cmd.drop(vim.fn.fnameescape(p))",
  'if type(l) == "number" then',
  "local n = math.min(math.max(l, 1), vim.api.nvim_buf_line_count(0))",
  'local text = vim.api.nvim_buf_get_lines(0, n - 1, n, false)[1] or ""',
  'local col = type(c) == "number" and math.min(math.max(c - 1, 0), math.max(#text - 1, 0)) or 0',
  "vim.api.nvim_win_set_cursor(0, { n, col })",
  'vim.cmd("normal! zz")',
  "end",
  "return 1",
  "end)(_A)",
].join(" ");

const machineOf = (address) => (address.includes("/") ? address.split("/")[0] : null);
// Per tab: the tab's id is in the socket's name, so a restarted nvim takes it over.
const socketOf = (tab) => `/tmp/herdr-app-sidebar-${tab.replace(/[^A-Za-z0-9]/g, "_")}.sock`;
const instance = (tab, app) => terminals().find((t) => t.state === "live" && t.labels?.[TAB] === tab && t.labels?.[APP] === app);
// The terminal the block shows, or null while it is hidden or empty.
const shownTerminal = () => {
  const node = find(layout(), ID);
  const address = node && !node.hidden ? node.content?.terminal : null;
  return address ? (terminals().find((t) => t.address === address) ?? null) : null;
};

export default class AppSidebar extends View {
  init(_props, cx) {
    if (checking() || props()?.role !== "sync") return;
    this.state = new SidebarState();
    this.tab = focused()?.tab ?? null;
    this.busy = false;
    // After a restart or reload the block may still show the tab's app, which Cmd+E then hides.
    const t = shownTerminal();
    if (this.tab && t?.labels?.[TAB] === this.tab && Object.hasOwn(APPS, t.labels[APP])) this.state.tab(this.tab).shown = { kind: "app", app: t.labels[APP] };
    cx.spawn(async (cx) => {
      for (;;) {
        const raw = await nextCommand();
        await this.guard(async () => {
          const command = parseCommand(raw);
          // The command acts on the focused tab, so the block catches up with a tab switch
          // made since the last tick first.
          this.sync();
          await this.dispatch(command, cx);
        });
      }
    });
    cx.timer.every(250, () => {
      if (!this.busy) this.guard(async () => this.sync());
    });
  }

  // Records this.tab's width, then, after a tab switch or when the shown app quit, makes the
  // focused tab this.tab and shows its sidebar.
  sync() {
    // The block still shows this.tab's sidebar, also right after a tab switch, so a width
    // dragged since the last tick is kept before a command's show or hide.
    this.record();
    const tab = focused()?.tab ?? null;
    const shown = shownTerminal();
    if (tab === this.tab && !(shown && shown.state !== "live")) return;
    this.tab = tab;
    this.state.prune(new Set(spaces().flatMap((s) => s.tabs.map((t) => t.id))));
    this.follow();
  }

  async guard(action) {
    this.busy = true;
    try {
      await action();
    } catch (e) {
      notify({ title: "Sidebar", body: String(e?.message ?? e), level: "error" });
    } finally {
      this.busy = false;
    }
  }

  async dispatch(command, cx) {
    if (command.verb === "show") return this.answer(command.request, cx);
    const f = focused();
    if (!f?.tab) throw new Error("Open a tab first.");
    const where = { tab: f.tab, cwd: f.cwd, machine: spaces().find((s) => s.id === f.space)?.machine ?? null, state: this.state.tab(f.tab) };
    if (command.verb === "toggle") await this.toggle(command.app, where, cx);
    else if (command.verb === "open") await this.openFile(command.target, where, cx);
    else if (command.verb === "preview") await this.preview(command.path, previewCommand(command.path), where, cx);
    else if (command.verb === "diff") await this.preview(command.path, diffCommand(command.path, command.base), where, cx);
    else if (command.verb === "commit") await this.preview(command.path, commitDiffCommand(command.path, command.sha), where, cx);
    else if (command.verb === "hide") await this.hide(where, command.what);
  }

  // Keeps the ratio of the sidebar's width to the panes' that this.tab's sidebar has on
  // screen, dragged or not, for show() to give it back.
  record() {
    if (!this.tab || shownTerminal()?.labels?.[TAB] !== this.tab) return;
    const root = layout();
    const sidebar = find(root, ID)?.size?.weight, main = findPanes(root)?.size?.weight;
    if (sidebar > 0 && main > 0) this.state.tab(this.tab).ratio = sidebar / main;
  }

  // Shows this.tab's app or preview, or hides the block when the tab has neither running.
  // The app drops the block from the layout when the terminal it shows finishes (`q` in
  // leaf, `:q` in nvim), so show() puts it back for the next tab that has one running.
  follow() {
    const state = this.tab ? this.state.tab(this.tab) : null;
    const shown = state?.shown ?? { kind: "hidden" };
    const mine = shown.kind === "app" ? instance(this.tab, shown.app) : shown.kind === "preview" ? instance(this.tab, "leaf") : null;
    if (mine) this.show(mine.address, state.ratio, false);
    else {
      if (state) state.shown = { kind: "hidden" };
      const node = find(layout(), ID);
      if (node && !node.hidden) run("layout.hide", { id: ID });
    }
  }

  async toggle(app, where, cx) {
    const action = where.state.toggle(app, shownTerminal()?.labels?.[TAB] === where.tab);
    if (action.kind === "hide") await this.hide(where, "any");
    else if (action.kind === "handoff") await this.openFile(action.target, where, cx);
    else await this.present(where, app, await this.ensureApp(where, app, cx), true);
  }

  // Shows the tab's `app`, at `address`, in place of whatever the sidebar showed.
  async present(where, app, address, focus) {
    this.show(address, where.state.ratio, focus);
    where.state.shown = { kind: "app", app };
    await this.endPreview(where.tab);
  }

  // Answers a show request in shared(RESULTS_KEY). Its failures go to the sender, which warns
  // once, rather than to a toast of the sidebar's own.
  async answer(request, cx) {
    let outcome;
    try {
      outcome = await this.showFor(request, cx);
    } catch (e) {
      outcome = { kind: "failed", reason: String(e?.message ?? e) };
    }
    setShared(RESULTS_KEY, recordOutcome(shared(RESULTS_KEY), request, outcome, Date.now()));
  }

  async showFor(request, cx) {
    const { tab, app } = request;
    const shown = shownTerminal();
    const shownApp = shown?.state === "live" && shown.labels?.[TAB] === tab ? shown.labels[APP] : null;
    const plan = planShow(request, { current: focused()?.tab ?? null, shownApp, now: Date.now() });
    if (plan.kind === "shown") this.state.tab(tab).shown = { kind: "app", app };
    if (plan.kind !== "start") return plan;
    const where = { tab, cwd: request.cwd, machine: spaces().find((s) => s.tabs.some((t) => t.id === tab))?.machine ?? null, state: this.state.tab(tab) };
    let got;
    try {
      got = await this.acquire(where, app);
    } catch (e) {
      return { kind: "failed", reason: `${app} did not start: ${e?.message ?? e}` };
    }
    const { address, started } = got;
    // From here on, an instance this request started is ended unless it ends up shown, even
    // when Herdr has not listed it yet; a reused one is never ended.
    const unless = async (outcome) => {
      if (started) await hc(["kill", address]);
      return outcome;
    };
    const listed = started ? await this.listed(address, cx) : true;
    const next = afterStart(request, { current: focused()?.tab ?? null, now: Date.now(), listed });
    if (next.kind === "superseded") return unless({ kind: "superseded" });
    if (next.kind === "unlisted") return unless({ kind: "failed", reason: `${app} started but Herdr did not list it within 5 s.` });
    if (!terminals().some((t) => t.address === address && t.state === "live")) return unless({ kind: "failed", reason: `${app} is not running.` });
    let reason = null;
    try {
      await this.present(where, app, address, false);
      // The layout commands apply by the next turn of the script.
      await cx.sleep(0);
      const now = shownTerminal();
      if (now?.address !== address || now.state !== "live") reason = `the sidebar did not show a running ${app}.`;
    } catch (e) {
      reason = `the sidebar did not show ${app}: ${e?.message ?? e}`;
    }
    if (reason === null) return { kind: "shown" };
    // Not on screen: forget it as shown.
    if (where.state.shown.kind === "app" && where.state.shown.app === app) where.state.shown = { kind: "hidden" };
    return unless({ kind: "failed", reason });
  }

  // Opens the target in the tab's sidebar nvim (starting it first), in its editor
  // window rather than the explorer's, then shows and focuses it.
  async openFile(target, where, cx) {
    const before = instance(where.tab, "nvim");
    const address = await this.ensureApp(where, "nvim", cx);
    const quote = (s) => `'${s.replaceAll("'", "''")}'`;
    const arg = (n) => (n === null ? "v:null" : String(n));
    const expr = `luaeval(${quote(OPEN_LUA)}, [${quote(target.path)}, ${arg(target.line)}, ${arg(target.column)}])`;
    // A new nvim takes a moment to listen.
    let r;
    for (let i = 0; i < 30; i++) {
      r = await exec("zsh", ["-lc", 'exec nvim --server "$1" --remote-expr "$2"', "zsh", socketOf(where.tab), expr], { on: where.machine });
      if (r.code === 0 || before) break;
      await cx.sleep(200);
    }
    if (r.code !== 0) throw new Error(before ? "This tab's nvim was started before it could take files; quit it and open it again." : r.stderr.trim() || "nvim did not take the file.");
    await this.present(where, "nvim", address, true);
  }

  // Runs `command`, a leaf showing `path` or its changes, in place of the tab's last leaf,
  // keeping the keyboard where it is.
  async preview(path, command, where, cx) {
    await this.sweep(where.machine);
    const address = await this.start(where, "leaf", command);
    await this.listed(address, cx);
    where.state.shown = { kind: "preview", path };
    this.show(address, where.state.ratio, false);
    await this.endPreview(where.tab, address);
  }

  // Hides the sidebar while it shows this tab's terminal: a preview's leaf ends, an app keeps
  // running. `what` "preview" leaves an app on screen.
  async hide(where, what) {
    const { shown } = where.state;
    if (shown.kind === "hidden" || shownTerminal()?.labels?.[TAB] !== where.tab) return;
    if (shown.kind === "app") {
      if (what !== "any") return;
      where.state.shown = { kind: "hidden" };
      run("layout.hide", { id: ID });
      return;
    }
    where.state.shown = { kind: "hidden" };
    // Emptied first: the app drops a block from the layout when the terminal it shows is killed.
    const tree = JSON.parse(JSON.stringify(layout()));
    Object.assign(find(tree, ID), { content: { mod: ID }, hidden: true });
    run("layout.set", { layout: tree });
    await this.endPreview(where.tab);
  }

  // Ends the tab's leaf terminals but `keep`. The block must not show them: the app drops a
  // block from the layout when the terminal it shows is killed.
  async endPreview(tab, keep = null) {
    for (const t of terminals()) {
      if (t.state === "live" && t.labels?.[TAB] === tab && t.labels?.[APP] === "leaf" && t.address !== keep) await hc(["kill", t.address]);
    }
  }

  // The address of the tab's instance of `app`, started when it has none.
  async ensureApp(where, app, cx) {
    const { address, started } = await this.acquire(where, app);
    if (started) await this.listed(address, cx);
    return address;
  }

  // The tab's instance of `app`, reused or started now: { address, started }. Only a caller
  // holding `started` may end it.
  async acquire(where, app) {
    const mine = instance(where.tab, app);
    if (mine) return { address: mine.address, started: false };
    await this.sweep(where.machine);
    return { address: await this.start(where, app, APPS[app]), started: true };
  }

  // The block can only show a terminal the app has listed, a moment after `hc run`. Whether it
  // was listed within 5 s.
  async listed(address, cx) {
    for (let i = 0; i < 50; i++) {
      if (terminals().some((t) => t.address === address)) return true;
      await cx.sleep(100);
    }
    return false;
  }

  // `ratio`: the sidebar's weight against the panes at 1. The app rewrites both weights
  // when blocks beside them are shown or hidden, so showing the sidebar sets both again.
  show(address, ratio, focus) {
    const root = layout();
    const node = find(root, ID);
    if (node?.content?.terminal !== address) {
      // The new tree carries the block shown: the set keeps a `hidden` it is given.
      const tree = JSON.parse(JSON.stringify(root));
      const block = find(tree, ID) ?? addBlock(tree);
      block.content = { terminal: address };
      delete block.hidden;
      run("layout.set", { layout: tree });
    }
    run("layout.show", { id: ID });
    const panes = findPanes(layout());
    if (panes?.id) run("layout.resize", { id: panes.id, weight: 1 });
    run("layout.resize", { id: ID, weight: ratio });
    if (focus) run("pane.focus", { terminal: address });
  }

  // Ends the apps of closed tabs on one machine, whose tabs are known here.
  async sweep(machine) {
    const tabs = new Set(spaces().flatMap((s) => s.tabs.map((t) => t.id)));
    for (const t of terminals()) {
      const tab = t.state === "live" ? t.labels?.[TAB] : null;
      if (tab && !tabs.has(tab) && machineOf(t.address) === machine) await hc(["kill", t.address]);
    }
  }

  // Runs `command` (for zsh -lc) labelled as the tab's `app`, and returns its address.
  async start(where, app, command) {
    const args = ["run", "--json", "--bg", "--no-parent", "--label", `${TAB}=${where.tab}`, "--label", `${APP}=${app}`];
    if (where.cwd) args.push("--cwd", where.cwd);
    if (where.machine) args.push("--on", where.machine);
    args.push("--", "zsh", "-lc", `export APP_SIDEBAR_SOCK='${socketOf(where.tab)}'; ${command}`);
    const r = await hc(args);
    if (r.code !== 0) throw new Error(r.stderr.trim() || `hc run exited ${r.code}`);
    return JSON.parse(r.stdout).address;
  }

  render() {
    return div();
  }
}
