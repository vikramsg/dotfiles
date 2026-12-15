// The panel's Files tab: the focused pane's folder as a tree with file icons and git marks, and
// a search over the whole project. Files preview in the tab's sidebar leaf and open in its
// sidebar nvim (app-sidebar), on this Mac or the space's machine.
//
// Built from Herdr's shipped `files` mod (mods/files/main.js in the app's home): its location,
// its folder listing and its watch-and-poll refresh with git's timing. Its text preview and its
// status cache shared between panel copies are left out (there is one copy here). After a Herdr
// update, compare that file with this one.
//
// File actions (add, rename, delete, copy path) and the menu that lists them are actions.js's,
// what each key does in each layer panel.js's; both act on the tree's machine.
//
// Commands (`file-tree.<command>`): focus (pane.go landed here, and files-panel's show), leave
// (files-panel's hide), hide (zone-nav's Cmd+W: drop what is open, the keyboard goes elsewhere),
// search (zone-nav's Cmd+O, and this panel's own) and help (keys.json's `?`, which a key binding
// takes before the search or prompt field types it).
//
// Keys reach the root's on_key_down from the tree and, as the fields leave Up, Down and Esc to
// it, from the fields: no binding the mod makes is needed, which a keys.json reload would drop.
//
// Its edge is accent while the tree, the search field or a prompt has the keyboard, like a
// focused pane's.

import { View, div, svg, image } from "gpui-kit";
import { v_flex, h_flex, InputState, Input, Popup, ScrollHandle } from "gpui-base";
import { appHome, checking, exec, focused, nextCommand, panes, readTextFile, run, spaces, theme, watchFolder, window } from "herdr";
import { GitStatus, Tree, nameOf, parentOf } from "./tree.js";
import { FileIndex, parseQuery, resultStep } from "./search.js";
import { IconTheme } from "./icons.js";
import { CREATE, DELETE, RENAME, ROOT, addFolder, deleteMode, menuItems, parseAdd, parseRename, targetOf } from "./actions.js";
import { SHORTCUTS, confirmKey, focusOf, helpKey, helpRow, menuKey, moveMenu, promptKey, treeKey } from "./panel.js";

// Where the tree is: the focused pane's folder and its space's machine; for the sidebar's
// terminal (no pane), its folder and the machine in its address.
function location() {
  const space = spaces().find((s) => s.active), f = focused();
  const pane = f?.pane ? panes().find((p) => p.pane === f.pane) : null;
  const on = f && f.pane === null ? (f.terminal?.includes("/") ? f.terminal.split("/")[0] : null) : (space?.machine ?? null);
  const cwd = pane?.cwd || f?.cwd || space?.folder || null;
  return { key: JSON.stringify([on, cwd]), cwd, on };
}

const under = (root, path) => (path ? `${root.endsWith("/") ? root : `${root}/`}${path}` : root);
const join = (folder, path) => (folder ? `${folder}/${path}` : path);
// `content` over the whole tree's area. A scroll area wraps itself for its scrollbar, so the
// absolute box around it is a plain div.
const over = (t, content) => div().absolute().inset_0().bg(t.background).child(content);

export default class FileTree extends View {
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
    // A click in the field closes what is open over the tree and searches.
    this.input.on("focus", (_e, cx) => { this.inputFocused = true; this.layer = null; this.help = null; this.enterSearch(cx); cx.notify(); });
    this.input.on("blur", (_e, cx) => { this.inputFocused = false; cx.notify(); });
    // The add and rename prompts' field.
    this.name = InputState.new({ placeholder: "Name" });
    this.nameFocused = false;
    this.name.on("submit", (_e, cx) => { this.submitPrompt(cx); cx.notify(); });
    this.name.on("focus", (_e, cx) => { this.nameFocused = true; cx.notify(); });
    this.name.on("blur", (_e, cx) => { this.nameFocused = false; cx.notify(); });
    this.trees = new Map(); // location key -> Tree, kept across visits
    this.place = null; // see visit()
    // SearchMode: { kind: "tree" } | { kind: "search", index: FileIndex | null, error, rows, total, at }
    this.mode = { kind: "tree" };
    this.layer = null; // panel.js's Layer, with the place it was opened in
    this.help = null; // { row } while the shortcuts show
    this.helpScroll = ScrollHandle.new();
    this.note = null; // a line about the last action: what was copied, or why one failed
    this.lastMenu = null; // the menu a press outside it closed last, which help from the footer keeps
    this.revealing = null; // a path to scroll to once the refresh that lists it ends
    this.previewTurn = 0;
    this.icons = null;
    if (checking()) return;
    cx.spawn(async (cx) => {
      const text = await readTextFile(`${appHome()}/mods/file-icons/map.json`).catch(() => null);
      if (text) this.icons = new IconTheme(JSON.parse(text));
      cx.notify();
    });
    cx.spawn(async (cx) => {
      for (;;) {
        const c = await nextCommand();
        if (c === "focus") this.refocus();
        else if (c === "leave") this.leave();
        else if (c === "hide") this.drop();
        else if (c === "search") {
          this.drop();
          this.enterSearch(cx);
          this.input.focus();
        } else if (c === "help") this.toggleHelp();
        cx.notify();
      }
    });
    cx.timer.every(500, (cx) => this.tick(cx));
    // GPUI tells a script nothing when its FocusHandle loses the keyboard, and Herdr redraws a
    // mod only when Herdr's own state changes. A move to the terminal Herdr already has focused,
    // such as zone-nav's from the panel back to the sidebar, changes none of it, and the accent
    // edge stayed beside the sidebar's. So the view looks, and redraws when it changed.
    // The menu closes when the keyboard went elsewhere, as a click outside the panel does.
    this.drawnFocused = false;
    cx.timer.every(FileTree.FOCUS_CHECK, (cx) => {
      const here = this.focusedHere();
      if (!here && this.layer?.kind === "menu") this.layer = null;
      if (!here) this.lastMenu = null;
      if (here !== this.drawnFocused) cx.notify();
    });
    this.visit(location(), cx);
  }

  // Place, what the panel shows for one location: { key, cwd, on, tree, status: GitStatus | null,
  // error, loading, dirty: the watch saw a change, watchAt: a change refreshes from then,
  // pollAt: a refresh is due then anyway, watch: the pending watchFolder, turn: counts refreshes,
  // so a listing started before a newer refresh, which a file action starts, is dropped }.
  visit(where, cx) {
    this.place?.watch?.cancel();
    this.cancelPreview();
    this.exitSearch(false);
    // A menu, prompt or confirmation acts on the place it was opened in only.
    this.layer = null;
    this.lastMenu = null;
    this.note = null;
    this.revealing = null;
    let tree = this.trees.get(where.key);
    if (!tree) this.trees.set(where.key, (tree = new Tree()));
    this.place = { ...where, tree, status: null, error: null, loading: false, dirty: false, watchAt: 0, pollAt: 0, watch: null, turn: 0 };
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
    const place = this.place, turn = ++place.turn;
    const current = () => this.place === place && place.turn === turn;
    place.loading = true;
    place.dirty = false;
    cx.spawn(async (cx) => {
      try {
        for (const folder of ["", ...place.tree.open]) {
          // Closed since the refresh began: its parent's listing no longer has it.
          if (folder && !place.tree.open.has(folder)) continue;
          const list = await this.listFolder(place, folder);
          if (!current()) return;
          if (!folder || place.tree.open.has(folder)) place.tree.setEntries(folder, list);
        }
        const top = await exec("git", ["rev-parse", "--show-toplevel"], { cwd: place.cwd, on: place.on });
        let delay = 0;
        if (top.code === 0) {
          const started = Date.now();
          const r = await exec("git", GitStatus.ARGS, { cwd: top.stdout.trim(), on: place.on });
          const took = Date.now() - started;
          delay = took < 500 ? 0 : Math.min(60000, 5 * took);
          if (r.code === 0 && current()) place.status = GitStatus.parse(r.stdout, top.stdout.trim());
        } else if (current()) place.status = null;
        if (!current()) return;
        place.watchAt = Date.now() + delay;
        place.pollAt = Date.now() + Math.max(10000, delay);
        place.error = null;
      } catch (e) {
        if (!current()) return;
        place.error = String(e?.message ?? e);
        place.pollAt = Date.now() + 10000;
      } finally {
        if (!current()) return;
        place.loading = false;
        if (this.revealing) {
          const at = place.tree.rows().findIndex((r) => r.path === this.revealing);
          if (at >= 0) this.scroll.scroll_to_item(at);
          this.revealing = null;
        }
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
    const place = this.place, turn = place.turn;
    cx.spawn(async (cx) => {
      try {
        const list = await this.listFolder(place, path);
        if (this.place === place && place.turn === turn && place.tree.open.has(path)) place.tree.setEntries(path, list);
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

  // Whether the tree, the search field or a prompt has the keyboard.
  focusedHere() {
    return this.handle.is_focused() || this.inputFocused || this.nameFocused;
  }

  // Gives the keyboard to what panel.js says has it now: the field under a closed layer gets it
  // back with its text as it was.
  refocus() {
    const to = focusOf({ mode: this.mode.kind, layer: this.layer, help: this.help });
    (to === "search" ? this.input : to === "name" ? this.name : this.handle).focus();
  }

  // Gives the keyboard back to where Herdr has its focus: the tab's pane, or the sidebar.
  leave() {
    this.drop();
    const f = focused();
    if (f?.pane) run("pane.focus", { pane: f.pane });
    else if (f?.terminal) run("pane.focus", { terminal: f.terminal });
  }

  // Closes the menu, prompt, confirmation and shortcuts, and drops a waiting preview, keeping
  // the tree and the search as they are.
  drop() {
    this.cancelPreview();
    this.layer = null;
    this.help = null;
  }

  toggleHelp() {
    this.help = this.help ? null : { row: 0 };
    if (this.help) this.helpScroll.scroll_to_item(0);
    this.refocus();
  }

  // `point`: where a right-click on blank space was, in the tree's area; null: the target's row.
  openMenu(target, point) {
    if (!this.place?.cwd) return;
    this.cancelPreview();
    this.help = null;
    this.lastMenu = null;
    this.note = null;
    this.layer = { kind: "menu", target, at: 0, point, place: this.place };
    this.handle.focus();
  }

  // An action on `target`, from a key, the menu or the confirmation's button. Rename and delete
  // need an entry, not the root.
  startAction(action, target, cx) {
    this.cancelPreview();
    this.note = null;
    if (!this.place?.cwd || ((action === "rename" || action === "delete") && target.kind === "root")) return;
    const place = this.place;
    if (action === "copy") {
      const path = under(place.cwd, target.kind === "root" ? "" : target.path);
      cx.write_to_clipboard(path);
      this.note = place.on ? `Copied ${path} (on ${place.on})` : `Copied ${path}`;
      this.layer = null;
    } else if (action === "delete") this.layer = { kind: "confirm", target, error: null, place };
    else {
      this.name.set_value(action === "rename" ? nameOf(target.path) : "");
      this.layer = { kind: "prompt", action, target, error: null, place };
    }
    this.refocus();
  }

  // Runs one of actions.js's scripts on the place's machine: null when it worked, else what
  // went wrong.
  async script(place, text, args) {
    try {
      const r = await exec("sh", ["-c", text, "file-tree", ...args], { on: place.on });
      return r.code === 0 ? null : r.stderr.trim() || `It failed (exit ${r.code})`;
    } catch (e) {
      return String(e?.message ?? e);
    }
  }

  // Enter in a prompt. On success the tree lists the new or renamed entry, selected and
  // scrolled to; on failure the prompt stays with the reason.
  submitPrompt(cx) {
    const layer = this.layer;
    if (layer?.kind !== "prompt" || layer.place !== this.place || layer.busy) return;
    const { place, target } = layer;
    let rel, args, script;
    if (layer.action === "rename") {
      const r = parseRename(this.name.value(), nameOf(target.path));
      if (!r.ok) {
        layer.error = r.error;
        return;
      }
      rel = join(parentOf(target.path), r.name);
      [script, args] = [RENAME, [under(place.cwd, target.path), under(place.cwd, rel)]];
    } else {
      const r = parseAdd(this.name.value(), layer.action === "folder");
      if (!r.ok) {
        layer.error = r.error;
        return;
      }
      rel = join(addFolder(target), r.path);
      [script, args] = [CREATE, [r.dir ? "d" : "f", under(place.cwd, rel)]];
    }
    layer.busy = true;
    cx.spawn(async (cx) => {
      const error = await this.script(place, script, args);
      layer.busy = false;
      // Another folder since: the tree it named is gone.
      if (this.place !== place) return;
      if (error) layer.error = error;
      else {
        if (layer.action === "rename") place.tree.rename(target.path, rel);
        this.finish(layer, rel, cx);
      }
      cx.notify();
    });
  }

  // `y` or Delete in the confirmation.
  confirmDelete(cx) {
    const layer = this.layer;
    if (layer?.kind !== "confirm" || layer.place !== this.place || layer.busy) return;
    const { place, target } = layer;
    layer.busy = true;
    cx.spawn(async (cx) => {
      const error = await this.script(place, DELETE, [deleteMode(target), under(place.cwd, target.path)]);
      layer.busy = false;
      if (this.place !== place) return;
      if (error) layer.error = error;
      else {
        place.tree.remove(target.path);
        this.finish(layer, null, cx);
      }
      cx.notify();
    });
  }

  // After `layer`'s action changed the files, the tree lists them again. While the layer still
  // shows, it closes and `reveal` (else the selection) is selected and scrolled to; the tree
  // takes the keyboard only if the panel still has it.
  finish(layer, reveal, cx) {
    if (this.layer === layer) {
      this.layer = null;
      if (reveal) this.place.tree.reveal(reveal);
      this.revealing = this.place.tree.selected;
      if (this.focusedHere()) this.refocus();
    }
    this.refresh(cx);
  }

  runMenu(item, cx) {
    const { target } = this.layer;
    this.startAction(item, target, cx);
  }

  // Every key reaches here, from whatever in the panel has the keyboard; the top layer takes it.
  keyDown(e, cx) {
    let handled = true;
    if (this.help) {
      const k = helpKey(e);
      if (!k) handled = false;
      else if (k.kind === "close") this.toggleHelp();
      else if (k.kind === "scroll") {
        this.help = { row: helpRow(this.help.row, k.by) };
        // The list's first child is its title: row 0 scrolls back to it.
        this.helpScroll.scroll_to_item(this.help.row === 0 ? 0 : this.help.row + 1);
      }
    } else if (this.layer?.kind === "menu") {
      const k = menuKey(e, this.layer);
      if (!k) handled = false;
      else if (k.kind === "close") {
        this.layer = null;
        this.refocus();
      } else if (k.kind === "move") this.layer = moveMenu(this.layer, k.by);
      else if (k.kind === "run") this.runMenu(k.item, cx);
    } else if (this.layer?.kind === "confirm") {
      const k = confirmKey(e);
      if (!k) handled = false;
      else if (k.kind === "delete") this.confirmDelete(cx);
      else if (k.kind === "close") {
        this.layer = null;
        this.refocus();
      }
    } else if (this.layer?.kind === "prompt") {
      if (promptKey(e)) {
        this.layer = null;
        this.refocus();
      } else handled = false;
    } else if (this.mode.kind === "search") {
      const step = resultStep(e);
      if (e.key === "escape") this.exitSearch(true);
      else if (step !== null) this.move(step, cx);
      else handled = false;
    } else handled = this.handle.is_focused() && this.treeKey(e, cx);
    if (!handled) return;
    cx.stop_propagation();
    cx.notify();
  }

  // Whether the tree took the key.
  treeKey(e, cx) {
    const k = treeKey(e), tree = this.place?.tree;
    if (!k || !tree) return false;
    this.note = null;
    const row = tree.rows().find((r) => r.path === tree.selected) ?? null;
    if (k.kind === "leave") this.leave();
    else if (k.kind === "search") {
      this.enterSearch(cx);
      this.input.focus();
    } else if (k.kind === "menu") this.openMenu(targetOf(row), null);
    else if (k.kind === "act") this.startAction(k.action, targetOf(row), cx);
    else {
      // A new selection, a file or not, replaces the preview still waiting for the last one.
      this.cancelPreview();
      this.act(tree.key(k.key), cx, { wait: true });
      const at = tree.rows().findIndex((r) => r.path === tree.selected);
      if (at >= 0) this.scroll.scroll_to_item(at);
    }
    return true;
  }

  clickRow(row, count, cx) {
    this.drop();
    this.note = null;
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
    this.note = null;
    this.lastMenu = null;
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
    const parent = nameOf(row.path.includes("/") ? parentOf(row.path) : cwd.replace(/\/+$/, ""));
    const selected = tree.selected === row.path;
    const menu = this.layer?.kind === "menu" && this.layer.target.kind === "row" && this.layer.target.path === row.path;
    const el = h_flex().id(`ft-${row.path}`).h(24).flex_none().pl(6 + row.depth * 14).pr(8).gap(6).items_center().rounded(6).cursor_pointer()
      .when(selected, (el) => el.bg(focusedHere ? t.selected : t.hover))
      .when(menu, (el) => el.border_1().border_color(t.accent))
      .hover((s) => s.bg(t.hover))
      .when(Boolean(status?.isIgnored(abs)), (el) => el.opacity(0.45))
      .on_click((e, cx) => this.clickRow(row, e.click_count, cx))
      // The menu targets the row without selecting or previewing it.
      .on_mouse_down("right", (_e, cx) => { cx.stop_propagation(); this.openMenu(targetOf(row), null); cx.notify(); })
      .child(row.dir ? svg(`mods/files/chevron-${row.open ? "down" : "right"}.svg`).size(12).flex_none().text_color(t.dim) : div().w(12).flex_none())
      .child(this.icon(row.name, parent, row.dir, row.open, t))
      .child(div().flex_1().min_w(0).truncate().child(row.name))
      .when(Boolean(changed), (el) => el.child(div().flex_none().text_size(10).text_color(t.blocked).child("●")))
      .when(Boolean(mark), (el) => el.child(div().flex_none().text_size(11).text_color(mark === "A" ? t.ansi2 : mark === "M" ? t.blocked : t.ansi1).child(mark)));
    return menu && !this.help ? Popup.new("ft-menu", el).anchor("top_left").content(this.menuView(t)) : el;
  }

  // The context menu's items for its target, its highlighted one marked. A press on an item stops
  // there, so the row under it is not clicked too.
  menuView(t) {
    const menu = this.layer;
    return v_flex().w(200).p(4).rounded(7).border_1().border_color(t.border).bg(t.popover).shadow_md().text_size(12.5)
      .on_mouse_down_out((_e, cx) => {
        if (this.layer === menu) [this.layer, this.lastMenu] = [null, menu];
        cx.notify();
      })
      .children(menuItems(menu.target).map((item, i) => h_flex().id(`ft-menu-${item.id}`).h(26).px(8).gap(8).items_center().rounded(5).cursor_pointer()
        .when(i === menu.at, (el) => el.bg(t.selected))
        .hover((s) => s.bg(t.hover))
        .on_mouse_down("left", (_e, cx) => { cx.stop_propagation(); this.runMenu(item.id, cx); cx.notify(); })
        .child(div().flex_1().child(item.label))
        .child(div().flex_none().text_size(11).text_color(t.dim).child(item.keys))));
  }

  resultRow(path, i, t) {
    const name = nameOf(path), folder = parentOf(path);
    return h_flex().id(`fs-${i}`).h(26).flex_none().px(8).gap(6).items_center().rounded(6).cursor_pointer()
      .when(i === this.mode.at, (el) => el.bg(t.selected))
      .hover((s) => s.bg(t.hover))
      .on_click((e, cx) => { this.clickResult(i, e.click_count); cx.notify(); })
      .child(this.icon(name, nameOf(folder), false, false, t))
      .child(div().flex_none().max_w(220).truncate().child(name))
      .child(div().flex_1().min_w(0).truncate().text_size(11.5).text_color(t.dim).child(folder));
  }

  message(text, t) {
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

  // The prompt or the delete confirmation, between the search field and the tree.
  layerBar(t) {
    const layer = this.layer, target = layer.target;
    const bar = v_flex().flex_none().mx(6).mt(6).p(6).gap(4).rounded(7).border_1().border_color(t.accent).text_size(12);
    const error = (el) => el.when(Boolean(layer.error), (el) => el.child(div().text_size(11).text_color(t.blocked).child(layer.error)));
    if (layer.kind === "confirm") {
      const what = target.dir && !target.link ? `${target.path} and everything in it` : target.path;
      const button = (id, label, onPress) => div().id(id).px(8).py(2).rounded(5).border_1().border_color(t.border).cursor_pointer().hover((s) => s.bg(t.hover))
        .on_click((_e, cx) => { onPress(cx); cx.notify(); }).child(label);
      return error(bar.child(div().child(`Delete ${what}?`))
        .child(h_flex().gap(6).items_center()
          .child(button("ft-delete", "Delete (y)", (cx) => this.confirmDelete(cx)))
          .child(button("ft-cancel", "Cancel (n)", () => { this.layer = null; this.refocus(); }))));
    }
    const folder = addFolder(target);
    const label = layer.action === "rename" ? `Rename ${target.path}`
      : layer.action === "folder" ? `New folder in ${folder || "the top folder"}`
      : `New file in ${folder || "the top folder"} · end with / for a folder`;
    return error(bar.child(div().text_color(t.dim).truncate().child(label))
      .child(h_flex().h(26).px(6).items_center().rounded(5).border_1().border_color(t.border).bg(t.background)
        .child(Input.new(this.name).flex_1().h_full().text_size(12.5).text_color(t.foreground))));
  }

  helpView(t) {
    return over(t, v_flex().id("ft-help").size_full().overflow_y_scrollbar().track_scroll(this.helpScroll).p(8).gap(4)
      .child(div().pb(4).text_size(11).text_color(t.dim).child("Shortcuts · ? or Esc closes"))
      .children(SHORTCUTS.map(({ keys, what }, i) => h_flex().px(4).py(1).gap(8).items_start().rounded(5)
        .when(i === this.help.row, (el) => el.bg(t.selected))
        .child(div().w(72).flex_none().text_size(11.5).font_semibold().child(keys))
        .child(div().flex_1().min_w(0).text_size(11.5).text_color(t.dim).child(what)))));
  }

  // The bottom bar: the search's status or the last action's note, and the `?` that shows the
  // shortcuts.
  footer(t) {
    const text = this.note ?? (this.mode.kind === "search" ? this.searchStatus() : "");
    return h_flex().h(24).flex_none().px(8).gap(6).items_center().border_t(1).border_color(t.border)
      .child(div().flex_1().min_w(0).truncate().text_size(11).text_color(this.mode.error && !this.note ? t.blocked : t.dim).child(text))
      .child(div().id("ft-help-toggle").flex_none().px(6).rounded(5).border_1().text_size(11).cursor_pointer()
        .border_color(this.help ? t.accent : t.border).text_color(this.help ? t.foreground : t.dim).hover((s) => s.bg(t.hover))
        // On the press, before the panel's own forgets the menu that press closed: help shows
        // over it, and Esc brings it back.
        .on_mouse_down("left", (_e, cx) => {
          cx.stop_propagation();
          const menu = this.lastMenu, tree = this.place?.tree;
          const shown = menu?.place === this.place && this.mode.kind === "tree" && (menu.target.kind === "root" || tree.rows().some((r) => r.path === menu.target.path));
          if (!this.help && !this.layer && shown) this.layer = menu;
          this.lastMenu = null;
          this.toggleHelp();
          cx.notify();
        })
        .child("?"));
  }

  render(cx) {
    if (!checking()) {
      const where = location();
      if (where.key !== this.place?.key) this.visit(where, cx);
    }
    const t = theme(), place = this.place, mode = this.mode, layer = this.layer;
    const focusedHere = (this.drawnFocused = this.focusedHere());
    const rows = place?.tree.rows() ?? [];
    const searching = mode.kind === "search";
    const search = h_flex().h(32).flex_none().mx(6).mt(6).px(8).gap(6).items_center().rounded(7).border_1()
      .border_color(searching ? t.accent : t.border).bg(t.background)
      .child(svg("mods/workspace-chrome/search.svg").size(13).flex_none().text_color(t.dim))
      .child(Input.new(this.input).flex_1().h_full().text_size(12.5).text_color(t.foreground));
    // The tree stays laid out under the search and the shortcuts, so its scroll and selection
    // are there when they close; hidden, it takes no clicks.
    const tree = v_flex().id("ft-rows").size_full().overflow_y_scrollbar().track_scroll(this.scroll).p(6)
      .when(searching || Boolean(this.help), (el) => el.invisible())
      .children(rows.map((r) => this.treeRow(r, t, focusedHere)))
      .when(Boolean(place?.error) || !rows.length, (el) => el.child(this.message(place?.error || (place?.loading ? "Loading files…" : place?.cwd ? "No files" : "No folder"), t)))
      .when(Boolean(place?.tree.cut.size), (el) => el.child(this.message(`Folders show their first ${Tree.PER_FOLDER} entries`, t)));
    const results = over(t, v_flex().id("fs-rows").size_full().overflow_y_scrollbar().track_scroll(this.resultsScroll).p(6)
      .children(mode.rows?.map((p, i) => this.resultRow(p, i, t)) ?? []))
      .when(Boolean(this.help), (el) => el.invisible());
    const point = layer?.kind === "menu" && layer.target.kind === "root" ? (layer.point ?? { x: 12, y: 6 }) : null;
    const body = div().id("ft-body").relative().flex_1().min_h(0)
      // A right-click no row took is on blank space: the menu for the top folder, where it was.
      .on_mouse_down("right", (e, cx) => {
        if (searching || this.help) return;
        this.openMenu(ROOT, e.local_position ?? null);
        cx.notify();
      })
      .child(tree)
      .when(searching, (el) => el.child(results))
      .when(Boolean(point) && !this.help, (el) => el.child(Popup.new("ft-menu", div().absolute().left(point.x).top(point.y).size_0()).anchor("top_left").content(this.menuView(t))))
      .when(Boolean(this.help), (el) => el.child(this.helpView(t)));
    return v_flex().id("file-tree").track_focus(this.handle).size_full().min_h(0).overflow_hidden().rounded(6).border_1()
      .border_color(focusedHere ? t.accent : t.border).text_color(t.foreground).text_size(13)
      .on_key_down((e, cx) => this.keyDown(e, cx))
      // Any other press in the panel than the footer's ? forgets the menu it closed.
      .on_mouse_down("left", () => { this.lastMenu = null; })
      .child(search)
      // Under the shortcuts the bar keeps its field's text but takes no clicks.
      .when(layer?.kind === "prompt" || layer?.kind === "confirm", (el) => el.child(this.layerBar(t).when(Boolean(this.help), (el) => el.invisible())))
      .child(body)
      .child(this.footer(t));
  }
}
