// The panel's Files tab: the focused pane's folder as a tree with file icons and git marks, and
// a search over the whole project. Files preview in the tab's sidebar leaf and open in its
// sidebar nvim (app-sidebar), on this Mac or the space's machine.
//
// Built from Herdr's shipped `files` mod (mods/files/main.js in the app's home): its location,
// its folder listing and its watch-and-poll refresh with git's timing. Its text preview and its
// status cache shared between panel copies are left out (there is one copy here). After a Herdr
// update, compare that file with this one.
//
// Commands (`file-tree.<command>`): focus (pane.go landed here, and files-panel's show), leave
// (files-panel's hide), search (zone-nav's Cmd+O, and this panel's own), and up, down, escape
// from the search field (keys.json's `mod:file-tree > Input`, installed by bindFieldKeys).
//
// Its edge is accent while the tree or the search field has the keyboard, like a focused pane's.

import { View, div, svg, image } from "gpui-kit";
import { v_flex, h_flex, InputState, Input, ScrollHandle } from "gpui-base";
import { appHome, checking, exec, focused, keys, nextCommand, panes, readTextFile, run, spaces, theme, watchFolder, window } from "herdr";
import { GitStatus, Tree } from "./tree.js";
import { FileIndex, parseQuery, resultStep } from "./search.js";
import { IconTheme } from "./icons.js";

// Where the tree is: the focused pane's folder and its space's machine; for the sidebar's
// terminal (no pane), its folder and the machine in its address.
function location() {
  const space = spaces().find((s) => s.active), f = focused();
  const pane = f?.pane ? panes().find((p) => p.pane === f.pane) : null;
  const on = f && f.pane === null ? (f.terminal?.includes("/") ? f.terminal.split("/")[0] : null) : (space?.machine ?? null);
  const cwd = pane?.cwd || f?.cwd || space?.folder || null;
  return { key: JSON.stringify([on, cwd]), cwd, on };
}

const under = (root, path) => `${root.endsWith("/") ? root : `${root}/`}${path}`;
const baseName = (path) => path.slice(path.lastIndexOf("/") + 1);

export default class FileTree extends View {
  // The search field's section in keys.json. A key the field binds and handles itself reaches
  // this mod only through a binding made as deep as the field: `cx.bind_keys` under this context
  // (a keys.json section name binds one mod only). Herdr drops these bindings whenever keys.json's
  // mtime changes; plain Up and Down then still reach on_key_down, as a one-line field binds them
  // but has no handler for them.
  static FIELD_SECTION = "mod:file-tree > Input";
  static FIELD_CONTEXT = "mod == file-tree > Input";
  // How long the selection must rest before an arrow previews it, so holding an arrow starts one
  // leaf rather than one per row.
  static PREVIEW_AFTER = 150;
  // How often the view checks whether it still has the keyboard (see init).
  static FOCUS_CHECK = 100;

  init(_props, cx) {
    this.handle = cx.focus_handle();
    this.scroll = ScrollHandle.new();
    this.resultsScroll = ScrollHandle.new();
    this.input = InputState.new({ placeholder: "Search files" });
    this.inputFocused = false; // InputState has no is_focused(); its focus and blur events keep this
    this.input.on("change", (_e, cx) => { this.typed(); cx.notify(); });
    this.input.on("submit", (_e, cx) => { this.submit(); cx.notify(); });
    this.input.on("focus", (_e, cx) => { this.inputFocused = true; this.enterSearch(cx); cx.notify(); });
    this.input.on("blur", (_e, cx) => { this.inputFocused = false; cx.notify(); });
    this.trees = new Map(); // location key -> Tree, kept across visits
    this.place = null; // see visit()
    // SearchMode: { kind: "tree" } | { kind: "search", index: FileIndex | null, error, rows, total, at }
    this.mode = { kind: "tree" };
    this.previewTurn = 0;
    this.icons = null;
    this.fieldKeys = null;
    if (checking()) return;
    this.bindFieldKeys(cx);
    cx.spawn(async (cx) => {
      const text = await readTextFile(`${appHome()}/mods/file-icons/map.json`).catch(() => null);
      if (text) this.icons = new IconTheme(JSON.parse(text));
      cx.notify();
    });
    cx.spawn(async (cx) => {
      for (;;) {
        const c = await nextCommand();
        if (c === "focus") (this.mode.kind === "search" ? this.input : this.handle).focus();
        else if (c === "leave") this.leave();
        else if (c === "search") { this.enterSearch(cx); this.input.focus(); }
        else if (c === "up" || c === "down") this.move(c === "up" ? -1 : 1, cx);
        else if (c === "escape") this.exitSearch(true);
        cx.notify();
      }
    });
    cx.timer.every(500, (cx) => this.tick(cx));
    // GPUI tells a script nothing when its FocusHandle loses the keyboard, and Herdr redraws a
    // mod only when Herdr's own state changes. A move to the terminal Herdr already has focused,
    // such as zone-nav's from the panel back to the sidebar, changes none of it, and the accent
    // edge stayed beside the sidebar's. So the view looks, and redraws when it changed.
    this.drawnFocused = false;
    cx.timer.every(FileTree.FOCUS_CHECK, (cx) => { if (this.focusedHere() !== this.drawnFocused) cx.notify(); });
    this.visit(location(), cx);
  }

  // Installs the search field's keys from keys.json. Herdr drops every binding when keys.json
  // changes and puts back only its own, so render() installs them again when keys() changes.
  bindFieldKeys(cx) {
    const all = keys() ?? [], sign = JSON.stringify(all);
    if (sign === this.fieldKeys) return;
    this.fieldKeys = sign;
    const list = all.filter((k) => k.section === FileTree.FIELD_SECTION && k.keys && k.action).map((k) => ({ keystroke: k.keys, action: k.action, context: FileTree.FIELD_CONTEXT }));
    if (list.length) cx.bind_keys(list);
  }

  // Place, what the panel shows for one location: { key, cwd, on, tree, status: GitStatus | null,
  // error, loading, dirty: the watch saw a change, watchAt: a change refreshes from then,
  // pollAt: a refresh is due then anyway, watch: the pending watchFolder }.
  visit(where, cx) {
    this.place?.watch?.cancel();
    this.cancelPreview();
    this.exitSearch(false);
    let tree = this.trees.get(where.key);
    if (!tree) this.trees.set(where.key, (tree = new Tree()));
    this.place = { ...where, tree, status: null, error: null, loading: false, dirty: false, watchAt: 0, pollAt: 0, watch: null };
    if (!where.cwd) return;
    this.watch(this.place, cx);
    this.refresh(cx);
  }

  tick(cx) {
    const where = location();
    if (where.key !== this.place?.key) return this.visit(where, cx);
    const place = this.place, now = Date.now();
    if (!place.cwd || place.loading || window()?.active === false) return;
    if ((place.dirty && now >= place.watchAt) || now >= place.pollAt) this.refresh(cx);
  }

  // Watches a folder on this Mac for changes; a machine's folders are polled.
  watch(place, cx) {
    if (place.on) return;
    cx.spawn(async () => {
      try {
        while (this.place === place) {
          place.watch = watchFolder(place.cwd);
          if ((await place.watch).length && this.place === place) place.dirty = true;
        }
      } catch {
        // The watch was refused (too many folders): the poll still refreshes.
      }
    });
  }

  // Lists the root and every open folder again, then asks git. git runs again only after
  // 10 s, or after a change once five times as long as it took has passed (the shipped panel's
  // timing, so a slow repository is not asked all the time).
  refresh(cx) {
    const place = this.place;
    place.loading = true;
    place.dirty = false;
    cx.spawn(async (cx) => {
      try {
        for (const folder of ["", ...place.tree.open]) {
          // Closed since the refresh began: its parent's listing no longer has it.
          if (folder && !place.tree.open.has(folder)) continue;
          const list = await this.listFolder(place, folder);
          if (this.place !== place) return;
          if (!folder || place.tree.open.has(folder)) place.tree.setEntries(folder, list);
        }
        const top = await exec("git", ["rev-parse", "--show-toplevel"], { cwd: place.cwd, on: place.on });
        let delay = 0;
        if (top.code === 0) {
          const started = Date.now();
          const r = await exec("git", GitStatus.ARGS, { cwd: top.stdout.trim(), on: place.on });
          const took = Date.now() - started;
          delay = took < 500 ? 0 : Math.min(60000, 5 * took);
          if (r.code === 0) place.status = GitStatus.parse(r.stdout, top.stdout.trim());
        } else place.status = null;
        place.watchAt = Date.now() + delay;
        place.pollAt = Date.now() + Math.max(10000, delay);
        place.error = null;
      } catch (e) {
        place.error = String(e?.message ?? e);
        place.pollAt = Date.now() + 10000;
      } finally {
        place.loading = false;
        cx.notify();
      }
    });
  }

  async listFolder(place, folder) {
    const r = await exec("sh", ["-c", Tree.LIST, "file-tree", folder ? under(place.cwd, folder) : place.cwd], { on: place.on });
    if (r.code !== 0) throw new Error(r.stderr.trim() || "Cannot list this folder");
    return Tree.parseListing(r.stdout);
  }

  // Lists a folder that just opened.
  load(path, cx) {
    const place = this.place;
    cx.spawn(async (cx) => {
      try {
        const list = await this.listFolder(place, path);
        if (this.place === place && place.tree.open.has(path)) place.tree.setEntries(path, list);
      } catch (e) {
        if (this.place === place) place.error = String(e?.message ?? e);
      } finally {
        cx.notify();
      }
    });
  }

  act(action, cx, { wait }) {
    if (action.kind === "load") this.load(action.path, cx);
    else if (action.kind === "open") this.open(under(this.place.cwd, action.path));
    else if (action.kind === "preview") {
      const path = under(this.place.cwd, action.path);
      if (wait) this.previewSoon(path, cx);
      else this.preview(path);
    }
  }

  // Previews and opens go to the tab's sidebar (app-sidebar): a preview leaves the keyboard here,
  // an open gives it to nvim.
  preview(path) {
    this.cancelPreview();
    run(`app-sidebar.preview:${path}`);
  }

  previewSoon(path, cx) {
    const turn = ++this.previewTurn;
    cx.timer.after(FileTree.PREVIEW_AFTER, () => { if (turn === this.previewTurn) run(`app-sidebar.preview:${path}`); });
  }

  // Every key that moves the selection, click, Esc, typing, switch between tree and search, and
  // change of location calls this,
  // so a preview waiting for the selection to rest never lands after nvim opened.
  cancelPreview() {
    this.previewTurn++;
  }

  open(path, line = null, column = null) {
    this.cancelPreview();
    const at = line ? `${line}:${column ? `${column}:` : ""}` : "";
    run(`app-sidebar.open:${at}${path}`);
  }

  // Whether the tree or the search field has the keyboard.
  focusedHere() {
    return this.handle.is_focused() || this.inputFocused;
  }

  // Gives the keyboard back to where Herdr has its focus: the tab's pane, or the sidebar.
  leave() {
    const f = focused();
    if (f?.pane) run("pane.focus", { pane: f.pane });
    else if (f?.terminal) run("pane.focus", { terminal: f.terminal });
  }

  treeKey(e, cx) {
    if (this.mode.kind !== "tree" || !this.handle.is_focused()) return;
    const m = e.modifiers ?? {};
    if (m.control || m.alt || m.platform || m.function) return;
    const tree = this.place?.tree;
    if (e.key === "escape") {
      this.cancelPreview();
      this.leave();
    } else if (e.key_char === "/") {
      this.enterSearch(cx);
      this.input.focus();
    } else if (tree && ["up", "down", "left", "right", "enter"].includes(e.key)) {
      // A new selection, a file or not, replaces the preview still waiting for the last one.
      this.cancelPreview();
      this.act(tree.key(e.key), cx, { wait: true });
      const at = tree.rows().findIndex((r) => r.path === tree.selected);
      if (at >= 0) this.scroll.scroll_to_item(at);
    } else return;
    cx.stop_propagation();
    cx.notify();
  }

  clickRow(row, count, cx) {
    this.cancelPreview();
    this.handle.focus();
    this.place.tree.selected = row.path;
    if (row.dir) {
      if (count === 1) this.act(this.place.tree.toggle(row.path), cx, { wait: false });
    } else if (count === 1) this.preview(under(this.place.cwd, row.path));
    else this.open(under(this.place.cwd, row.path));
    cx.notify();
  }

  // Search lists the project's files once, on its machine, each time it opens.
  enterSearch(cx) {
    if (this.mode.kind === "search" || !this.place?.cwd) return;
    this.cancelPreview();
    const mode = (this.mode = { kind: "search", index: null, error: null, rows: [], total: 0, at: 0 });
    const place = this.place;
    cx.spawn(async (cx) => {
      try {
        const r = await exec("sh", ["-c", FileIndex.SCRIPT, "file-tree", String(FileIndex.MOST + 1)], { cwd: place.cwd, on: place.on });
        if (r.code === 127) mode.error = `ripgrep (rg) is not installed on ${place.on ?? "this computer"}`;
        else if (r.code !== 0) mode.error = r.stderr.trim() || "The files could not be listed";
        else mode.index = FileIndex.read(r.stdout, place.cwd);
      } catch (e) {
        mode.error = String(e?.message ?? e);
      }
      if (this.mode === mode) this.typed();
      cx.notify();
    });
  }

  // Back to the tree; `focus`: the tree takes the keyboard (Esc), else it stays where it went
  // (nvim, after Enter).
  exitSearch(focus) {
    if (this.mode.kind !== "search") return;
    this.cancelPreview();
    this.mode = { kind: "tree" };
    this.input.set_value("");
    if (focus) this.handle.focus();
  }

  // The best matches for what the field says, the first one selected. Typing previews nothing,
  // and drops a preview still waiting for the last results.
  typed() {
    const mode = this.mode;
    if (mode.kind !== "search" || !mode.index) return;
    this.cancelPreview();
    const { rows, total } = mode.index.rank(parseQuery(this.input.value()).terms);
    Object.assign(mode, { rows, total, at: 0 });
    this.resultsScroll.scroll_to_item(0);
  }

  move(by, cx) {
    const mode = this.mode;
    if (mode.kind !== "search" || !mode.rows.length) return;
    mode.at = Math.max(0, Math.min(mode.rows.length - 1, mode.at + by));
    this.resultsScroll.scroll_to_item(mode.at);
    this.previewSoon(under(mode.index.root, mode.rows[mode.at]), cx);
  }

  submit() {
    const mode = this.mode;
    const path = mode.kind === "search" ? mode.rows[mode.at] : null;
    if (!path) return;
    const q = parseQuery(this.input.value());
    this.open(under(mode.index.root, path), q.line, q.column);
    this.exitSearch(false);
  }

  clickResult(i, count) {
    const mode = this.mode;
    mode.at = i;
    if (count === 1) {
      this.preview(under(mode.index.root, mode.rows[i]));
      this.input.focus();
    } else {
      this.submit();
    }
  }

  icon(name, parent, dir, open, t) {
    if (!this.icons) return svg(`mods/files/${dir ? "folder" : "file"}.svg`).size(14).flex_none().text_color(t.muted);
    return image(dir ? this.icons.folderIcon(name, parent, open) : this.icons.fileIcon(name, parent)).size(16).flex_none();
  }

  treeRow(row, t, focusedHere) {
    const { cwd, tree, status } = this.place;
    const abs = under(cwd, row.path);
    const mark = row.dir ? null : status?.marks.get(abs);
    const changed = row.dir && status?.changed.has(abs);
    const parent = baseName(row.path.includes("/") ? row.path.slice(0, row.path.lastIndexOf("/")) : cwd.replace(/\/+$/, ""));
    const selected = tree.selected === row.path;
    return h_flex().id(`ft-${row.path}`).h(24).flex_none().pl(6 + row.depth * 14).pr(8).gap(6).items_center().rounded(6).cursor_pointer()
      .when(selected, (el) => el.bg(focusedHere ? t.selected : t.hover))
      .hover((s) => s.bg(t.hover))
      .when(Boolean(status?.isIgnored(abs)), (el) => el.opacity(0.45))
      .on_click((e, cx) => this.clickRow(row, e.click_count, cx))
      .child(row.dir ? svg(`mods/files/chevron-${row.open ? "down" : "right"}.svg`).size(12).flex_none().text_color(t.dim) : div().w(12).flex_none())
      .child(this.icon(row.name, parent, row.dir, row.open, t))
      .child(div().flex_1().min_w(0).truncate().child(row.name))
      .when(Boolean(changed), (el) => el.child(div().flex_none().text_size(10).text_color(t.blocked).child("●")))
      .when(Boolean(mark), (el) => el.child(div().flex_none().text_size(11).text_color(mark === "A" ? t.ansi2 : mark === "M" ? t.blocked : t.ansi1).child(mark)));
  }

  resultRow(path, i, t) {
    const name = baseName(path), folder = path.slice(0, Math.max(0, path.length - name.length - 1));
    return h_flex().id(`fs-${i}`).h(26).flex_none().px(8).gap(6).items_center().rounded(6).cursor_pointer()
      .when(i === this.mode.at, (el) => el.bg(t.selected))
      .hover((s) => s.bg(t.hover))
      .on_click((e, cx) => { this.clickResult(i, e.click_count); cx.notify(); })
      .child(this.icon(name, baseName(folder), false, false, t))
      .child(div().flex_none().max_w(220).truncate().child(name))
      .child(div().flex_1().min_w(0).truncate().text_size(11.5).text_color(t.dim).child(folder));
  }

  note(text, t) {
    return div().p(8).text_size(12).text_color(t.dim).child(text);
  }

  searchStatus() {
    const mode = this.mode;
    if (mode.error) return mode.error;
    if (!mode.index) return "Listing the project's files…";
    const n = mode.index.paths.length.toLocaleString("en-US");
    if (!parseQuery(this.input.value()).terms.length) return mode.index.cut ? `Type to search the first ${n} files` : `Type to search ${n} files`;
    if (!mode.rows.length) return "No file matches";
    return mode.total > mode.rows.length ? `The best ${mode.rows.length} of ${mode.total.toLocaleString("en-US")} matches` : `${mode.total} matches`;
  }

  render(cx) {
    if (!checking()) {
      const where = location();
      if (where.key !== this.place?.key) this.visit(where, cx);
      if (JSON.stringify(keys() ?? []) !== this.fieldKeys) cx.spawn(async (cx) => { await cx.sleep(0); this.bindFieldKeys(cx); });
    }
    const t = theme(), place = this.place, mode = this.mode;
    const focusedHere = (this.drawnFocused = this.focusedHere());
    const rows = place?.tree.rows() ?? [];
    const search = h_flex().h(32).flex_none().mx(6).mt(6).px(8).gap(6).items_center().rounded(7).border_1()
      .border_color(mode.kind === "search" ? t.accent : t.border).bg(t.background)
      .child(svg("mods/workspace-chrome/search.svg").size(13).flex_none().text_color(t.dim))
      .child(Input.new(this.input).flex_1().h_full().text_size(12.5).text_color(t.foreground));
    const body = mode.kind === "search"
      ? v_flex().flex_1().min_h(0)
        .child(v_flex().id("fs-rows").flex_1().min_h(0).overflow_y_scrollbar().track_scroll(this.resultsScroll).p(6).children(mode.rows.map((p, i) => this.resultRow(p, i, t))))
        .child(div().flex_none().px(12).py(6).text_size(11).text_color(mode.error ? t.blocked : t.dim).child(this.searchStatus()))
      : v_flex().id("ft-rows").flex_1().min_h(0).overflow_y_scrollbar().track_scroll(this.scroll).p(6)
        .children(rows.map((r) => this.treeRow(r, t, focusedHere)))
        .when(Boolean(place?.error) || !rows.length, (el) => el.child(this.note(place?.error || (place?.loading ? "Loading files…" : place?.cwd ? "No files" : "No folder"), t)))
        .when(Boolean(place?.tree.cut.size), (el) => el.child(this.note(`Folders show their first ${Tree.PER_FOLDER} entries`, t)));
    return v_flex().id("file-tree").track_focus(this.handle).size_full().min_h(0).overflow_hidden().rounded(6).border_1()
      .border_color(focusedHere ? t.accent : t.border).text_color(t.foreground).text_size(13)
      .on_key_down((e, cx) => {
        if (this.mode.kind !== "search") return this.treeKey(e, cx);
        const step = resultStep(e);
        if (e.key === "escape") this.exitSearch(true);
        else if (step !== null) this.move(step, cx);
        else return;
        cx.stop_propagation();
        cx.notify();
      })
      .child(search)
      .child(body);
  }
}
