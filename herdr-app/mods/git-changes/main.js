// The panel's Changes tab: the files changed in the focused pane's repository as a tree, on this
// Mac or the space's machine. A file's diff shows in the tab's sidebar (app-sidebar) in
// `leaf diff`, and Enter opens the file in the sidebar's nvim. It changes nothing in the
// repository.
//
// Scopes and bases are changes.js's, the tree tree.js's and the base picker bases.js's; this
// view runs git and wires them to the app. Its location and its watch-and-poll refresh are
// file-tree's.
//
// Commands (`git-changes.<command>`): focus (changes-panel's show, zone-nav's landing), leave
// (changes-panel's hide), and picker:up, picker:down, picker:escape from the base picker's
// search field (bound on each open, see openPicker).
//
// Its edge is accent while the tree or the picker has the keyboard, like a focused pane's.

import { View, div } from "gpui-kit";
import { v_flex, h_flex, InputState, Input, ScrollHandle } from "gpui-base";
import { checking, exec, focused, nextCommand, panes, run, setShared, shared, spaces, theme, watchFolder, window } from "herdr";
import {
  BRANCHES_ARGS, FALLBACK_BASES, ORIGIN_HEAD_ARGS, STATUS_ARGS, UNTRACKED_ARGS, automaticBase, baseRef, nameStatusArgs,
  parseNameStatus, parseStatus, sidebarDiff, worktreeKey,
} from "./changes.js";
import { ChangeTree } from "./tree.js";
import { BasePicker, sameBase } from "./bases.js";

// Where the changes are: the focused pane's folder and its space's machine; for the sidebar's
// terminal (no pane), its folder and the machine in its address. As file-tree's.
function location() {
  const space = spaces().find((s) => s.active), f = focused();
  const pane = f?.pane ? panes().find((p) => p.pane === f.pane) : null;
  const on = f && f.pane === null ? (f.terminal?.includes("/") ? f.terminal.split("/")[0] : null) : (space?.machine ?? null);
  const cwd = pane?.cwd || f?.cwd || space?.folder || null;
  return { key: JSON.stringify([on, cwd]), cwd, on };
}

const BASES = "git-changes.base"; // shared: worktreeKey -> chosen branch name
const under = (root, path) => `${root.endsWith("/") ? root : `${root}/`}${path}`;

export default class GitChanges extends View {
  // How long the selection must rest before an arrow shows its diff, as file-tree's preview.
  static PREVIEW_AFTER = 150;
  static PICKER_CONTEXT = "mod == git-changes > GitChangesBases > Input";
  // How often the view checks whether it still has the keyboard (see init).
  static FOCUS_CHECK = 100;

  init(_props, cx) {
    this.handle = cx.focus_handle();
    this.scroll = ScrollHandle.new();
    this.scope = { kind: "uncommitted" };
    this.tree = new ChangeTree();
    this.place = null; // see visit()
    this.picker = null; // BasePicker while open
    this.pickerTurn = 0; // the branch listing that may open the picker; closePicker moves it on
    this.pickerLoading = false;
    this.pickerScroll = ScrollHandle.new();
    this.note = null; // a line about the last action, such as a deleted file's Enter
    this.previewTurn = 0;
    this.query = InputState.new({ placeholder: "Filter branches" });
    this.queryFocused = false; // InputState has no is_focused(); its focus and blur events keep this
    this.query.on("change", (_e, cx) => {
      if (!this.picker) return;
      this.picker.filter(this.query.value());
      this.pickerScroll.scroll_to_item(0);
      cx.notify();
    });
    this.query.on("submit", (_e, cx) => { this.choose(cx); cx.notify(); });
    this.query.on("focus", (_e, cx) => { this.queryFocused = true; cx.notify(); });
    this.query.on("blur", (_e, cx) => { this.queryFocused = false; cx.notify(); });
    if (checking()) return;
    cx.spawn(async (cx) => {
      for (;;) {
        const c = await nextCommand();
        if (c === "focus") (this.picker ? this.query : this.handle).focus();
        else if (c === "leave") this.leave();
        else if ((c === "picker:up" || c === "picker:down") && this.picker) {
          this.picker.move(c === "picker:up" ? -1 : 1);
          this.pickerScroll.scroll_to_item(this.picker.selected);
        }
        else if (c === "picker:escape") this.closePicker();
        cx.notify();
      }
    });
    cx.timer.every(500, (cx) => this.tick(cx));
    // GPUI tells a script nothing when its FocusHandle loses the keyboard, and Herdr redraws a
    // mod only when Herdr's own state changes. A move to the terminal Herdr already has focused,
    // such as zone-nav's from the panel back to the sidebar, changes none of it, and the accent
    // edge stayed beside the sidebar's. So the view looks, and redraws when it changed.
    this.drawnFocused = false;
    cx.timer.every(GitChanges.FOCUS_CHECK, (cx) => { if (this.focusedHere() !== this.drawnFocused) cx.notify(); });
    this.visit(location(), cx);
  }

  // Place, what the panel shows for one location: { key, cwd, on, root, files, error, loading,
  // dirty: the watch saw a change, watchAt, pollAt, watch, turn: the refresh that may write it,
  // base: the branch scope's ref, null when there is none, undefined until resolved }.
  visit(where, cx) {
    this.place?.watch?.cancel();
    this.cancelPreview();
    this.closePicker(false);
    this.place = { ...where, root: null, files: [], error: null, loading: false, dirty: false, watchAt: 0, pollAt: 0, watch: null, turn: 0, base: undefined };
    this.tree = new ChangeTree();
    this.note = null;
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

  // The worktree's Base, from the app's shared state.
  baseOf(place) {
    const ref = (shared(BASES) ?? {})[worktreeKey(place.on, place.root)];
    return ref ? { kind: "chosen", ref } : { kind: "automatic" };
  }

  // Asks git for the scope's files. git runs again after 10 s, or after a change once five
  // times as long as it took has passed (file-tree's timing). A refresh started later, or for
  // another scope or base, wins: an earlier one's answer is dropped.
  refresh(cx) {
    const place = this.place, turn = ++place.turn, scope = this.scope;
    const git = (args, cwd) => exec("git", args, { cwd, on: place.on });
    const current = () => this.place === place && place.turn === turn;
    place.loading = true;
    place.dirty = false;
    cx.spawn(async (cx) => {
      let delay = 0;
      try {
        const top = await git(["rev-parse", "--show-toplevel"], place.cwd);
        if (!current()) return;
        if (top.code !== 0) {
          Object.assign(place, { root: null, files: [], error: "Not a git repository" });
          return;
        }
        const root = top.stdout.trim();
        place.root = root;
        const started = Date.now();
        const base = scope.kind === "branch" || place.base === undefined ? await this.resolveBase(place, root, git) : place.base;
        if (!current()) return;
        place.base = base;
        const files = scope.kind === "uncommitted" ? await this.uncommitted(root, git) : await this.branch(base, root, git);
        delay = Date.now() - started < 500 ? 0 : Math.min(60000, 5 * (Date.now() - started));
        if (!current()) return;
        place.files = files;
        place.error = null;
        this.tree.setFiles(files);
      } catch (e) {
        if (current()) {
          Object.assign(place, { files: [], error: String(e?.message ?? e) });
          this.tree.setFiles([]);
        }
      } finally {
        if (current()) {
          place.loading = false;
          place.watchAt = Date.now() + delay;
          place.pollAt = Date.now() + Math.max(10000, delay);
        }
        cx.notify();
      }
    });
  }

  async uncommitted(root, git) {
    const r = await git(STATUS_ARGS, root);
    if (r.code !== 0) throw new Error(r.stderr.trim() || "git status failed");
    return parseStatus(r.stdout);
  }

  // The branch the branch scope compares with: the worktree's choice, else the one
  // `leaf diff --branch` would pick, or null. refresh() keeps it in place.base for the header.
  async resolveBase(place, root, git) {
    const base = this.baseOf(place);
    let automatic = null;
    if (base.kind === "automatic") {
      // Each git call is a round trip to the repository's machine: stop at the first answer.
      const head = await git(ORIGIN_HEAD_ARGS, root);
      let found = null;
      if (head.code !== 0) {
        for (const name of FALLBACK_BASES) {
          if ((await git(["rev-parse", "--verify", "--quiet", `${name}^{commit}`], root)).code === 0) {
            found = name;
            break;
          }
        }
      }
      automatic = automaticBase(head.code === 0 ? head.stdout.trim() : null, (name) => name === found);
    }
    return baseRef(base, automatic);
  }

  // The files changed since HEAD's merge base with `ref`.
  async branch(ref, root, git) {
    if (!ref) throw new Error("No base branch: no origin/HEAD, origin/main, origin/master, main or master. Press b to pick one.");
    const mb = await git(["merge-base", ref, "HEAD"], root);
    if (mb.code !== 0) throw new Error(`No merge base with ${ref}. Press b to pick another branch.`);
    const [diff, untracked] = await Promise.all([git(nameStatusArgs(mb.stdout.trim()), root), git(UNTRACKED_ARGS, root)]);
    if (diff.code !== 0) throw new Error(diff.stderr.trim() || "git diff failed");
    if (untracked.code !== 0) throw new Error(untracked.stderr.trim() || "git ls-files failed");
    return parseNameStatus(diff.stdout, untracked.stdout);
  }

  // `w`: the other scope, listed at once.
  switchScope(cx) {
    this.cancelPreview();
    this.closePicker();
    this.scope = this.scope.kind === "uncommitted" ? { kind: "branch" } : { kind: "uncommitted" };
    this.note = null;
    if (this.place?.cwd) this.refresh(cx);
  }

  // The diff of a file goes to the tab's sidebar (app-sidebar), which leaves the keyboard here.
  diffCommand(file) {
    return sidebarDiff(this.place.root, file, this.scope, this.place.base);
  }

  preview(file) {
    this.cancelPreview();
    run(this.diffCommand(file));
  }

  previewSoon(file, cx) {
    const turn = ++this.previewTurn, command = this.diffCommand(file);
    cx.timer.after(GitChanges.PREVIEW_AFTER, () => { if (turn === this.previewTurn) run(command); });
  }

  // Every key that moves the selection, click, Esc, open and change of location calls this, so
  // a diff waiting for the selection to rest never lands after nvim opened.
  cancelPreview() {
    this.previewTurn++;
  }

  // Enter and double-click: the file in the sidebar's nvim, which takes the keyboard. A deleted
  // file has nothing to open.
  open(file) {
    this.cancelPreview();
    if (file.status === "D") {
      this.note = `${file.path} is deleted: nothing to open`;
      return;
    }
    this.note = null;
    run(`app-sidebar.open:${under(this.place.root, file.path)}`);
  }

  // Whether the tree or the picker's field has the keyboard.
  focusedHere() {
    return this.handle.is_focused() || this.queryFocused;
  }

  // Gives the keyboard back to where Herdr has its focus: the tab's pane, or the sidebar.
  leave() {
    this.cancelPreview();
    this.closePicker(false);
    const f = focused();
    if (f?.pane) run("pane.focus", { pane: f.pane });
    else if (f?.terminal) run("pane.focus", { terminal: f.terminal });
  }

  act(action, cx) {
    if (action.kind === "preview") this.previewSoon(action.file, cx);
    else if (action.kind === "open") this.open(action.file);
  }

  treeKey(e, cx) {
    if (this.picker || !this.handle.is_focused()) return;
    const m = e.modifiers ?? {};
    if (m.control || m.alt || m.platform || m.function) return;
    if (e.key === "escape") this.leave();
    else if (e.key_char === "w") this.switchScope(cx);
    else if (e.key_char === "b") this.openPicker(cx);
    else if (["up", "down", "left", "right", "enter"].includes(e.key)) {
      this.cancelPreview();
      this.note = null;
      this.act(this.tree.key(e.key), cx);
      const at = this.tree.rows().findIndex((r) => r.path === this.tree.selected);
      if (at >= 0) this.scroll.scroll_to_item(at);
    } else return;
    cx.stop_propagation();
    cx.notify();
  }

  clickRow(row, count, cx) {
    this.cancelPreview();
    this.handle.focus();
    this.note = null;
    this.tree.selected = row.path;
    if (row.dir) {
      if (count === 1) this.tree.toggle(row.path);
    } else if (count === 1) this.preview(row.file);
    else this.open(row.file);
    cx.notify();
  }

  // `b`: lists the local branches on the repository's machine and opens the picker on the
  // worktree's choice. Its field's Up, Down, Ctrl+P, Ctrl+N and Esc are bound on every open:
  // Herdr drops a script's bindings whenever keys.json reloads, and nothing tells the mod.
  openPicker(cx) {
    const place = this.place;
    if (!place?.root || this.picker || this.pickerLoading) return;
    const turn = ++this.pickerTurn;
    this.pickerLoading = true;
    cx.bind_keys(Object.entries(BasePicker.KEYS).map(([keystroke, to]) => ({ keystroke, action: `git-changes.picker:${to}`, context: GitChanges.PICKER_CONTEXT })));
    cx.spawn(async (cx) => {
      let r;
      try {
        r = await exec("git", BRANCHES_ARGS, { cwd: place.root, on: place.on });
      } catch (e) {
        r = { code: -1, stderr: String(e?.message ?? e) };
      }
      // Esc, leaving the panel or another folder since `b` cancelled it.
      if (this.place !== place || this.pickerTurn !== turn) return;
      this.pickerLoading = false;
      if (r.code !== 0) {
        this.note = r.stderr.trim() || "The branches could not be listed";
      } else {
        // Emptied first: the field's change, with a picker open, selects the first row.
        this.query.set_value("");
        this.picker = new BasePicker(r.stdout.split("\n").filter(Boolean), this.baseOf(place));
        this.query.focus();
        this.pickerScroll.scroll_to_item(this.picker.selected);
      }
      cx.notify();
    });
  }

  // `focus`: the tree takes the keyboard back (Esc), else it stays where it went.
  closePicker(focus = true) {
    this.pickerTurn++;
    this.pickerLoading = false;
    if (!this.picker) return;
    this.picker = null;
    if (focus) this.handle.focus();
  }

  // Enter in the picker: the worktree compares with the selected branch from now on, and the
  // panel shows the branch scope. Automatic forgets the choice.
  choose(cx) {
    const row = this.picker?.current(), place = this.place;
    if (!row || !place?.root) return;
    const all = { ...(shared(BASES) ?? {}) }, key = worktreeKey(place.on, place.root);
    if (!sameBase(row.base, this.baseOf(place))) {
      if (row.base.kind === "chosen") all[key] = row.base.ref;
      else delete all[key];
      setShared(BASES, all);
    }
    this.closePicker();
    this.cancelPreview();
    this.scope = { kind: "branch" };
    this.refresh(cx);
  }

  chip(label, active, t, onClick) {
    return div().id(`gc-chip-${label}`).px(6).py(1).rounded(5).border_1().text_size(11).cursor_pointer()
      .border_color(active ? t.accent : t.border).text_color(active ? t.foreground : t.dim).hover((s) => s.bg(t.hover))
      .on_click((_e, cx) => { onClick(cx); cx.notify(); })
      .child(label);
  }

  header(t) {
    const place = this.place, branch = this.scope.kind === "branch";
    const vs = place?.base ? `vs ${place.base}` : "vs …";
    return h_flex().h(32).flex_none().px(8).gap(6).items_center().border_b(1).border_color(t.border)
      .child(this.chip("Uncommitted", !branch, t, (cx) => { if (branch) this.switchScope(cx); }))
      .child(this.chip(vs, branch, t, (cx) => { if (!branch) this.switchScope(cx); else this.openPicker(cx); }))
      .child(div().flex_1())
      .child(div().text_size(11).text_color(t.dim).child(`${place?.files.length ?? 0} files`));
  }

  pickerView(t) {
    const picker = this.picker;
    return v_flex().key_context("GitChangesBases").flex_1().min_h(0)
      .child(h_flex().h(32).flex_none().mx(6).mt(6).px(8).items_center().rounded(7).border_1().border_color(t.accent).bg(t.background)
        .child(Input.new(this.query).flex_1().h_full().text_size(12.5).text_color(t.foreground)))
      .child(v_flex().id("gc-bases").flex_1().min_h(0).overflow_y_scrollbar().track_scroll(this.pickerScroll).p(6).children(picker.rows().map((row, i) =>
        h_flex().id(`gc-base-${i}`).h(26).flex_none().px(8).items_center().rounded(6).cursor_pointer()
          .when(i === picker.selected, (el) => el.bg(t.selected))
          .when(sameBase(row.base, picker.chosen), (el) => el.font_semibold())
          .hover((s) => s.bg(t.hover))
          .on_click((_e, cx) => { picker.selected = i; this.choose(cx); cx.notify(); })
          .child(div().flex_1().min_w(0).truncate().child(row.label)))))
      .child(div().flex_none().px(12).py(6).text_size(11).text_color(t.dim).child("Enter compares with it · Esc cancels"));
  }

  treeRow(row, t, focusedHere) {
    const selected = this.tree.selected === row.path, s = row.file?.status;
    return h_flex().id(`gc-${row.path}`).h(24).flex_none().pl(6 + row.depth * 14).pr(8).gap(6).items_center().rounded(6).cursor_pointer()
      .when(selected, (el) => el.bg(focusedHere ? t.selected : t.hover))
      .hover((st) => st.bg(t.hover))
      .on_click((e, cx) => this.clickRow(row, e.click_count, cx))
      .child(div().w(12).flex_none().text_size(10).text_color(t.dim).child(row.dir ? (row.open ? "▾" : "▸") : ""))
      .child(div().flex_1().min_w(0).truncate().when(s === "D", (el) => el.text_color(t.dim)).child(row.name))
      .when(!row.dir, (el) => el.child(div().flex_none().text_size(11)
        .text_color(s === "A" ? t.ansi2 : s === "M" ? t.blocked : t.ansi1).child(s)));
  }

  message(text, t, color) {
    return div().p(8).text_size(12).text_color(color ?? t.dim).child(text);
  }

  render(cx) {
    if (!checking()) {
      const where = location();
      if (where.key !== this.place?.key) this.visit(where, cx);
    }
    const t = theme(), place = this.place;
    const focusedHere = (this.drawnFocused = this.focusedHere());
    const rows = this.tree.rows();
    const empty = place?.error || (place?.loading ? "Loading changes…" : !place?.cwd ? "No folder" : this.scope.kind === "branch" ? "No changes on this branch" : "No uncommitted changes");
    const body = this.picker ? this.pickerView(t)
      : v_flex().id("gc-rows").flex_1().min_h(0).overflow_y_scrollbar().track_scroll(this.scroll).p(6)
        .children(rows.map((r) => this.treeRow(r, t, focusedHere)))
        .when(!rows.length, (el) => el.child(this.message(empty, t, place?.error ? t.blocked : null)));
    return v_flex().id("git-changes").track_focus(this.handle).size_full().min_h(0).overflow_hidden().rounded(6).border_1()
      .border_color(focusedHere ? t.accent : t.border).text_color(t.foreground).text_size(13)
      .on_key_down((e, cx) => this.treeKey(e, cx))
      .child(this.header(t))
      .child(body)
      .when(Boolean(this.note), (el) => el.child(this.message(this.note, t, t.blocked)));
  }
}
