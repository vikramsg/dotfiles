// The panel's Changes tab: the files changed in the focused pane's repository as a tree, on this
// Mac or the space's machine, or in another worktree of it picked with `w`. A file's diff shows
// in the tab's sidebar (app-sidebar) in `leaf diff`, and Enter opens the file in the sidebar's
// nvim. It changes nothing in the repository.
//
// Scopes, bases and picker rows are changes.js's, the tree tree.js's, the picker picker.js's and
// the tree's keys and shortcuts menu keys.js's; this view runs git and wires them to the app.
// Its location and its watch-and-poll refresh are file-tree's.
//
// Commands (`git-changes.<command>`): focus (changes-panel's show, zone-nav's landing), leave
// (changes-panel's hide), hide (zone-nav's Cmd+W: close what is open, the keyboard goes
// elsewhere) and help (keys.json's `?`, which a key binding takes before the picker's field
// types it).
//
// Keys reach the root's on_key_down from the tree and, as the field leaves Up, Down, Ctrl+P,
// Ctrl+N and Esc to it, from the picker: no binding the mod makes is needed, which a keys.json
// reload would drop.
//
// Its edge is accent while the tree or the picker has the keyboard, like a focused pane's.

import { View, div } from "gpui-kit";
import { v_flex, h_flex, InputState, Input, ScrollHandle } from "gpui-base";
import { checking, exec, focused, nextCommand, panes, run, setShared, shared, spaces, theme, watchFolder, window } from "herdr";
import {
  BRANCHES_ARGS, FALLBACK_BASES, LOG_ARGS, ORIGIN_HEAD_ARGS, STATUS_ARGS, UNTRACKED_ARGS, WORKTREES_ARGS, automaticBase,
  baseRef, branchRows, commitFilesArgs, commitRows, followsWorkingTree, nameStatusArgs, parseLog, parseNameStatus,
  parseStatus, parseWorktrees, reviewed, sameBase, scopeLabel, sidebarDiff, worktreeKey, worktreeName, worktreeRows,
} from "./changes.js";
import { ChangeTree } from "./tree.js";
import { Picker, pickerKey } from "./picker.js";
import { SHORTCUTS, helpKey, helpRow, panelKey } from "./keys.js";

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
const UNCOMMITTED = { kind: "uncommitted" };
const under = (root, path) => `${root.endsWith("/") ? root : `${root}/`}${path}`;

export default class GitChanges extends View {
  // How long the selection must rest before an arrow shows its diff, as file-tree's preview.
  static PREVIEW_AFTER = 150;
  // How often the view checks whether it still has the keyboard (see init).
  static FOCUS_CHECK = 100;

  init(_props, cx) {
    this.handle = cx.focus_handle();
    this.scroll = ScrollHandle.new();
    this.scope = UNCOMMITTED; // a Scope (changes.js)
    this.tree = new ChangeTree();
    this.place = null; // see visit()
    // What the panel shows below its header, one at a time:
    //   { kind: "tree" } | { kind: "picker", what: "base" | "commit" | "worktree", list: Picker }
    this.body = { kind: "tree" };
    // The shortcuts menu over the body, row its highlighted one, or null. The body stays as it
    // was under it, the picker's query and selection included.
    this.help = null;
    this.pickerTurn = 0; // the listing that may open a picker; closePicker moves it on
    this.pickerLoading = false;
    this.pickerScroll = ScrollHandle.new();
    this.helpScroll = ScrollHandle.new();
    this.note = null; // a line about the last action, such as a deleted file's Enter
    this.previewTurn = 0;
    // One field for both pickers: InputState's placeholder is fixed when it is made.
    this.query = InputState.new({ placeholder: "Type to filter" });
    this.queryFocused = false; // InputState has no is_focused(); its focus and blur events keep this
    this.query.on("change", (_e, cx) => {
      if (this.body.kind !== "picker") return;
      this.body.list.filter(this.query.value());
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
        if (c === "focus") this.refocus();
        else if (c === "leave") this.leave();
        else if (c === "hide") this.drop();
        else if (c === "help") this.toggleHelp();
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

  // Place, what the panel shows for one location: { key, cwd: the folder git runs in, on, root,
  // files, error, loading, dirty: the watch saw a change, watchAt, pollAt, watch, turn: the
  // refresh that may write it, base: the branch scope's ref, null when there is none, undefined
  // until resolved, worktree: the Worktree picked with `w`, null for the pane's own, home: the
  // pane's own worktree's root, null until refresh finds it }.
  // A Worktree is reviewed in place of the pane's folder until the location's key changes; home
  // is then the pane's own, carried over from the place it was picked in.
  visit(where, cx, worktree = null, home = null) {
    this.place?.watch?.cancel();
    this.cancelPreview();
    this.closePicker(false);
    this.place = {
      ...where, cwd: worktree?.path ?? where.cwd, root: null, files: [], error: null, loading: false, dirty: false,
      watchAt: 0, pollAt: 0, watch: null, turn: 0, base: undefined, worktree, home,
    };
    this.tree = new ChangeTree();
    this.note = null;
    // A commit is shown only in its own repository; refresh checks the repository it finds.
    if (!where.cwd) {
      if (this.scope.kind === "commit") this.scope = UNCOMMITTED;
      return;
    }
    this.watch(this.place, cx);
    this.refresh(cx);
  }

  tick(cx) {
    const where = location();
    if (where.key !== this.place?.key) return this.visit(where, cx);
    const place = this.place, now = Date.now();
    if (!place.cwd || place.loading || window()?.active === false || !followsWorkingTree(this.scope)) return;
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
  // times as long as it took has passed (file-tree's timing), except in the commit scope (see
  // tick). A refresh started later, or for another scope or base, wins: an earlier one's answer
  // is dropped.
  refresh(cx) {
    const place = this.place, turn = ++place.turn;
    let scope = this.scope;
    const git = (args, cwd) => exec("git", args, { cwd, on: place.on });
    const current = () => this.place === place && place.turn === turn;
    place.loading = true;
    place.dirty = false;
    cx.spawn(async (cx) => {
      let delay = 0;
      try {
        const top = await git(["rev-parse", "--show-toplevel"], place.cwd);
        if (!current()) return;
        const root = top.code === 0 ? top.stdout.trim() : null;
        // The commit scope shows a commit of another repository, or of none, no longer.
        if (scope.kind === "commit" && (scope.root !== root || scope.on !== place.on)) scope = this.scope = UNCOMMITTED;
        if (!place.worktree) place.home = root;
        if (root === null) {
          Object.assign(place, { root: null, files: [], error: "Not a git repository" });
          this.tree.setFiles([]);
          return;
        }
        place.root = root;
        const started = Date.now();
        let files;
        if (scope.kind === "uncommitted") files = await this.uncommitted(root, git);
        else if (scope.kind === "commit") files = await this.commitFiles(scope.commit.sha, root, git);
        else {
          const base = await this.resolveBase(place, root, git);
          if (!current()) return;
          place.base = base;
          files = await this.branch(base, root, git);
        }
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

  async commitFiles(sha, root, git) {
    const r = await git(commitFilesArgs(sha), root);
    if (r.code !== 0) throw new Error(r.stderr.trim() || "git show failed");
    return parseNameStatus(r.stdout, "");
  }

  // Shows `scope`, listed at once.
  setScope(scope, cx) {
    this.cancelPreview();
    this.scope = scope;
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

  // Enter and double-click: the file in the sidebar's nvim, which takes the keyboard. A file
  // deleted from the working tree has nothing to open; in the commit scope the status is the
  // commit's, not the working tree's, so nvim opens whatever is there now.
  open(file) {
    this.cancelPreview();
    if (file.status === "D" && this.scope.kind !== "commit") {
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

  // The keyboard goes to the shortcuts menu while it shows, else to the picker's field, with its
  // query as it was, or the tree.
  refocus() {
    (this.body.kind === "picker" && !this.help ? this.query : this.handle).focus();
  }

  toggleHelp() {
    this.help = this.help ? null : { row: 0 };
    if (this.help) this.helpScroll.scroll_to_item(0);
    this.refocus();
  }

  // Closes the picker and the menu, and drops a waiting diff, keeping the tree as it is.
  drop() {
    this.cancelPreview();
    this.closePicker(false);
    this.help = null;
  }

  // Gives the keyboard back to where Herdr has its focus: the tab's pane, or the sidebar.
  leave() {
    this.drop();
    const f = focused();
    if (f?.pane) run("pane.focus", { pane: f.pane });
    else if (f?.terminal) run("pane.focus", { terminal: f.terminal });
  }

  act(action, cx) {
    if (action.kind === "preview") this.previewSoon(action.file, cx);
    else if (action.kind === "open") this.open(action.file);
  }

  // Every key reaches here, from the tree, the menu or the picker's field; the top layer takes it.
  keyDown(e, cx) {
    let action;
    if (this.help) action = helpKey(e, this.body.kind);
    else if (this.body.kind === "picker") {
      const k = pickerKey(e);
      if (!k) return;
      if (k.kind === "close") this.closePicker();
      else {
        this.body.list.move(k.delta);
        this.pickerScroll.scroll_to_item(this.body.list.selected);
      }
      cx.stop_propagation();
      cx.notify();
      return;
    } else if (this.handle.is_focused()) action = panelKey(e);
    if (!action) return;
    // A picker still listing would open over what this key shows: it is cancelled.
    if (action.kind === "uncommitted" || action.kind === "pick" || action.kind === "leave") this.closePicker(false);
    if (action.kind === "leave") this.leave();
    else if (action.kind === "close") this.toggleHelp();
    else if (action.kind === "scroll") {
      this.help = { row: helpRow(this.help.row, action.delta) };
      // The menu's first child is its title: row 0 scrolls back to it.
      this.helpScroll.scroll_to_item(this.help.row === 0 ? 0 : this.help.row + 1);
    }
    else if (action.kind === "uncommitted") {
      this.help = null;
      this.setScope(UNCOMMITTED, cx);
    } else if (action.kind === "pick") {
      this.help = null;
      this.openPicker(action.what, cx);
    } else if (action.kind === "tree") {
      this.cancelPreview();
      this.note = null;
      this.act(this.tree.key(action.key), cx);
      const at = this.tree.rows().findIndex((r) => r.path === this.tree.selected);
      if (at >= 0) this.scroll.scroll_to_item(at);
    }
    cx.stop_propagation();
    cx.notify();
  }

  clickRow(row, count, cx) {
    this.cancelPreview();
    this.help = null;
    this.handle.focus();
    this.note = null;
    this.tree.selected = row.path;
    if (row.dir) {
      if (count === 1) this.tree.toggle(row.path);
    } else if (count === 1) this.preview(row.file);
    else this.open(row.file);
    cx.notify();
  }

  // `b` (what "base"): lists the local branches; `g` (what "commit"): the latest commits on
  // HEAD; `w` (what "worktree"): the repository's worktrees. All on the repository's machine,
  // then the picker opens on what the panel shows now. `w` lists from the pane's own worktree,
  // which every worktree of the repository lists the same: a picked one may be gone.
  openPicker(what, cx) {
    const place = this.place, cwd = what === "worktree" ? place?.home : place?.root;
    if (!cwd || this.pickerLoading) return;
    const turn = ++this.pickerTurn;
    this.pickerLoading = true;
    const git = (args) => exec("git", args, { cwd, on: place.on });
    cx.spawn(async (cx) => {
      let r;
      try {
        r = await git(what === "base" ? BRANCHES_ARGS : what === "commit" ? LOG_ARGS : WORKTREES_ARGS);
        // git log fails on a repository with no commits; say so rather than git's words.
        if (r.code !== 0 && what === "commit" && (await git(["rev-parse", "--verify", "--quiet", "HEAD"])).code !== 0) {
          r = { code: 1, stderr: "No commits yet" };
        }
      } catch (e) {
        r = { code: -1, stderr: String(e?.message ?? e) };
      }
      // Esc, leaving the panel or another folder since the key cancelled it.
      if (this.place !== place || this.pickerTurn !== turn) return;
      this.pickerLoading = false;
      if (r.code !== 0) {
        this.note = r.stderr.trim() || `The ${what === "base" ? "branches" : what === "commit" ? "commits" : "worktrees"} could not be listed`;
      } else {
        const rows = what === "base" ? branchRows(r.stdout.split("\n").filter(Boolean), this.baseOf(place))
          : what === "commit" ? commitRows(parseLog(r.stdout), this.scope)
          : worktreeRows(parseWorktrees(r.stdout), place.root, place.home);
        // Emptied first: the field's change, with a picker open, selects the first row.
        this.query.set_value("");
        this.body = { kind: "picker", what, list: new Picker(rows) };
        this.note = null;
        // The field takes the keyboard only if the panel still has it: a move away while the
        // list loaded keeps the keyboard where it went.
        if (this.focusedHere()) this.refocus();
        this.pickerScroll.scroll_to_item(this.body.list.selected);
      }
      cx.notify();
    });
  }

  // `focus`: the tree takes the keyboard back (Esc), else it stays where it went.
  closePicker(focus = true) {
    this.pickerTurn++;
    this.pickerLoading = false;
    if (this.body.kind !== "picker") return;
    this.body = { kind: "tree" };
    if (focus) this.handle.focus();
  }

  // Enter in a picker. A base: the worktree compares with it from now on (Automatic forgets the
  // choice), and the panel shows the branch scope. A commit: the panel shows its changes. A
  // worktree: the panel reviews it in the same scope, the pane's own forgetting the pick.
  choose(cx) {
    if (this.body.kind !== "picker") return;
    const { what, list } = this.body, row = list.current(), place = this.place;
    if (!row) return;
    if (what === "worktree") {
      this.closePicker();
      this.visit(location(), cx, reviewed(row.value, place.home), place.home);
      return;
    }
    if (!place?.root) return;
    if (what === "base") {
      place.base = undefined; // the header says "vs …" until refresh resolves the new one
      const all = { ...(shared(BASES) ?? {}) }, key = worktreeKey(place.on, place.root);
      if (!sameBase(row.value, this.baseOf(place))) {
        if (row.value.kind === "chosen") all[key] = row.value.ref;
        else delete all[key];
        setShared(BASES, all);
      }
    }
    this.closePicker();
    this.setScope(what === "base" ? { kind: "branch" } : { kind: "commit", on: place.on, root: place.root, commit: row.value }, cx);
  }

  // The scope, the worktree picked with `w` when it is not the pane's own, and the file count.
  header(t) {
    const place = this.place;
    return h_flex().h(32).flex_none().px(8).gap(6).items_center().border_b(1).border_color(t.border)
      .child(div().flex_1().min_w(0).truncate().text_size(12).font_semibold().child(scopeLabel(this.scope, place?.base)))
      .when(Boolean(place?.worktree), (el) => el.child(div().flex_none().max_w(120).truncate().text_size(11).text_color(t.accent)
        .child(`⎇ ${worktreeName(place.worktree.path)}`)))
      .child(div().flex_none().text_size(11).text_color(t.dim).child(`${place?.files.length ?? 0} files`));
  }

  pickerView(t) {
    const { what, list } = this.body;
    return v_flex().size_full()
      .child(h_flex().h(32).flex_none().mx(6).mt(6).px(8).items_center().rounded(7).border_1().border_color(t.accent).bg(t.background)
        .child(Input.new(this.query).flex_1().h_full().text_size(12.5).text_color(t.foreground)))
      .child(v_flex().id("gc-picker").flex_1().min_h(0).overflow_y_scrollbar().track_scroll(this.pickerScroll).p(6).children(list.rows().map((row, i) =>
        h_flex().id(`gc-pick-${i}`).h(26).flex_none().px(8).items_center().rounded(6).cursor_pointer()
          .when(i === list.selected, (el) => el.bg(t.selected))
          .when(row.current, (el) => el.font_semibold())
          .hover((s) => s.bg(t.hover))
          .on_click((_e, cx) => { list.selected = i; this.choose(cx); cx.notify(); })
          .child(div().flex_1().min_w(0).truncate().child(row.label)))))
      .child(div().flex_none().px(12).py(6).text_size(11).text_color(t.dim)
        .child(what === "base" ? "Enter compares with it · Esc cancels" : what === "commit" ? "Enter shows its changes · Esc cancels"
          : "Enter reviews it · Esc cancels"));
  }

  helpView(t) {
    return v_flex().id("gc-help").size_full().overflow_y_scrollbar().track_scroll(this.helpScroll).p(8).gap(4)
      .child(div().pb(4).text_size(11).text_color(t.dim).child("Shortcuts · ? or Esc closes"))
      .children(SHORTCUTS.map(({ keys, what }, i) => h_flex().px(4).py(1).gap(8).items_start().rounded(5)
        .when(i === this.help.row, (el) => el.bg(t.selected))
        .child(div().w(72).flex_none().text_size(11.5).font_semibold().child(keys))
        .child(div().flex_1().min_w(0).text_size(11.5).text_color(t.dim).child(what))));
  }

  // The bottom bar: the last action's note, and the `?` that opens the shortcuts menu.
  footer(t) {
    const help = Boolean(this.help);
    return h_flex().h(24).flex_none().px(8).gap(6).items_center().border_t(1).border_color(t.border)
      .child(div().flex_1().min_w(0).truncate().text_size(11).text_color(t.blocked).child(this.note ?? ""))
      .child(div().id("gc-help-toggle").flex_none().px(6).rounded(5).border_1().text_size(11).cursor_pointer()
        .border_color(help ? t.accent : t.border).text_color(help ? t.foreground : t.dim).hover((s) => s.bg(t.hover))
        .on_click((_e, cx) => { this.toggleHelp(); cx.notify(); })
        .child("?"));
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
    const empty = place?.error || (place?.loading ? "Loading changes…" : !place?.cwd ? "No folder"
      : this.scope.kind === "branch" ? "No changes on this branch" : this.scope.kind === "commit" ? "No changes in this commit" : "No uncommitted changes");
    const picking = this.body.kind === "picker", help = Boolean(this.help);
    // The tree stays laid out under a picker and the menu, and the picker under the menu, so
    // each is as it was when what is over it closes; hidden, they take no clicks. A scroll area
    // wraps itself for its scrollbar, so the absolute box around one is a plain div.
    const over = (content) => div().absolute().inset_0().bg(t.background).child(content);
    const tree = v_flex().id("gc-rows").size_full().overflow_y_scrollbar().track_scroll(this.scroll).p(6)
      .when(picking || help, (el) => el.invisible())
      .children(rows.map((r) => this.treeRow(r, t, focusedHere)))
      .when(!rows.length, (el) => el.child(this.message(empty, t, place?.error ? t.blocked : null)));
    const body = div().relative().flex_1().min_h(0)
      .child(tree)
      .when(picking, (el) => el.child(over(this.pickerView(t)).when(help, (el) => el.invisible())))
      .when(help, (el) => el.child(over(this.helpView(t))));
    return v_flex().id("git-changes").track_focus(this.handle).size_full().min_h(0).overflow_hidden().rounded(6).border_1()
      .border_color(focusedHere ? t.accent : t.border).text_color(t.foreground).text_size(13)
      .on_key_down((e, cx) => this.keyDown(e, cx))
      .child(this.header(t))
      .child(body)
      .child(this.footer(t));
  }
}
