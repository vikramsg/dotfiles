import { test } from "node:test";
import assert from "node:assert/strict";
import { registerHooks } from "node:module";
import { pathToFileURL } from "node:url";

const { world, reset } = await import(pathToFileURL(process.env.GITVIEW_STUB));

// Only the native host boundary is recorded; the patched view and scroller run unchanged.
registerHooks({
  resolve(spec, ctx, next) {
    if (spec !== "gpui-kit" && spec !== "gpui-base") return next(spec, ctx);
    const source = `
      const element = () => {
        const data = { kids: [], attrs: {}, events: {} };
        const node = new Proxy(data, { get(target, key) {
          if (key in target) return target[key];
          if (key === "when") return (yes, change) => yes ? change(node) : node;
          if (key === "child") return child => { data.kids.push(child); return node; };
          if (key === "children") return children => { data.kids.push(...children); return node; };
          if (key.startsWith("on_")) return (...args) => { data.events[key] = args.at(-1); return node; };
          return (...args) => { data.attrs[key] = args[0] ?? true; return node; };
        }});
        return node;
      };
      const state = options => {
        let text = options?.value ?? "";
        return { value: () => text, set_value: value => { text = value; }, on() {}, focus() {}, release() {} };
      };
      export const div = element, svg = element, image = element, h_flex = element, v_flex = element;
      export const Textarea = { new: element }, Input = { new: element }, TextView = { new: element };
      export const TextareaState = { new: state }, InputState = { new: state };
      export class View {}
    `;
    return { url: `data:text/javascript,${encodeURIComponent(source)}`, shortCircuit: true };
  },
});

const patched = await import(pathToFileURL(`${process.env.GITVIEW_DIFF}/diffview.js`));
const baseline = await import(pathToFileURL(`${process.env.GITVIEW_BASELINE}/diffview.js`));
const { default: GitDiff } = await import(pathToFileURL(`${process.env.GITVIEW_DIFF}/main.js`));
const { default: Unwrapped } = await import(pathToFileURL(`${process.env.GITVIEW_BASELINE}/main.js`));

function within(node) {
  return node == null || typeof node === "string" ? [] : [node, ...node.kids.flatMap(within)];
}

function ink(node, inherited = {}) {
  if (node == null) return [];
  if (typeof node === "string") return [...node.replaceAll("\u00a0", " ")].map(ch => [ch, inherited.text_color, inherited.bg]);
  const style = { ...inherited, ...node.attrs };
  return node.kids.flatMap(child => ink(child, style));
}

function fixture(kind, text, n = 3) {
  const bg = kind === "add" ? "@ins" : kind === "del" ? "@del" : null;
  const number = `${n}`.padStart(4) + " ";
  const gutter = kind === "ctx" ? [[" " + number, "@gutter", null]]
    : [["▌", kind === "add" ? "green" : "red", bg], [number, "@gutter", null]];
  const split = Math.floor(text.length / 2);
  return {
    k: kind, o: kind === "add" ? null : n, n: kind === "del" ? null : n, bg,
    m: `${kind === "add" ? "+" : kind === "del" ? "-" : " "}${text}`,
    s: [...gutter,
      [text.slice(0, split), "#98c379", bg], [text.slice(split), "#c678dd", bg ? `${bg}_emph` : null]],
  };
}

function context() {
  const cx = {
    notifications: 0, tasks: [],
    notify() { this.notifications++; },
    focus_handle: () => ({ focus() {}, is_focused: () => true }),
    timer: { every() {} },
    sleep: () => new Promise(() => {}),
    spawn(work) { const task = work(cx); cx.tasks.push(task); return task; },
    stop_propagation() {},
  };
  return cx;
}

// `vim`: the diff pane's vim motions, stored as the person left them (shared.js "gitview.vim").
async function boot(Type, rows, { width = 280, height = 108, view = {}, vim = false } = {}) {
  reset({
    props: { tab: "tab" },
    spaces: [{ id: "space", active: true, tabs: [{ id: "tab" }] }],
    panes: [{ pane: "pane", mod: "gitview-diff", tab: "tab" }],
    focused: { pane: "pane", tab: "tab" },
  });
  world.shared["gitview.trace"] = false;
  world.shared["gitview.vim"] = vim;
  world.shared["gitview.views"] = { tab: {
    root: "/repo", path: "example.js", kind: "modified", section: "changes", rev: "1",
    seq: 1, showing: 1, ...view,
  } };
  world.readTextFile = async () => JSON.stringify({ bin: "fixture-engine" });
  const execs = [];
  world.exec = async (_bin, args) => {
    execs.push(args);
    const op = args[args.indexOf("json") + 1];
    const out = op === "diff" ? { rows, first_change: 3 }
      : op === "editor" ? { editor: { name: "nvim", kind: "nvim", argv: ["nvim"] } }
      : op === "nvim" ? { terminal: "editor-terminal" } : {};
    return { code: 0, stdout: JSON.stringify(out) };
  };
  const cx = context();
  const v = new Type();
  v.init({}, cx);
  await v.loads.idle(cx);
  assert.deepEqual(v.diff.rows, rows, v.flash.text ?? v.diff.error);
  let tree = v.render(cx);
  const unmeasuredTree = tree;
  within(tree).find(node => node.attrs.id === "gitview-diff").events.on_size_change({ width }, cx);
  within(tree).find(node => node.attrs.id === "gitview-diff-rows").events.on_size_change({ width, height }, cx);
  v.setColumn(7, cx);
  tree = v.render(cx);
  return { v, cx, tree, unmeasuredTree, execs };
}

const theme = {
  background: "#161b22", foreground: "#ffffff", dim: "#999999", accent: "#00aaff",
  selection: "#304060", ansi1: "#ff6666", ansi2: "#66ff66", raised: "#222222",
};

for (const kind of ["ctx", "add", "del"]) {
  test(`${kind}: actual rendering retains every character and highlight across narrow/wide boundaries`, () => {
    const text = "    indent  " + "aVeryLongUnbrokenToken".repeat(20) + "  trailing  ";
    const row = fixture(kind, text);
    const original = structuredClone(row);
    const ctx = { t: theme, cursor: -1, selection: null, focused: false, col: 7, onDown() {}, onMove() {} };
    const expected = ink(baseline.renderRow({ row, index: 0 }, ctx));
    for (const columns of [12, 37, 1000, 12]) {
      assert.equal(baseline.rowSize(baseline.displayRows({ rows: [row] }, [], null, columns)[0]), baseline.ROW);
      const [item] = patched.displayRows({ rows: [row] }, [], null, columns);
      assert.equal(item.row, row);
      assert.equal(item.index, 0);
      assert.deepEqual(ink(patched.renderRow(item, ctx)), expected);
      assert.equal(patched.rowSize(item), item.lines.length * patched.ROW);
      item.lines.forEach((line, i) => {
        assert.ok(line.reduce((n, span) => n + patched.displayColumns(span[0]), i ? item.gutter : 0) <= columns);
      });
    }
    assert.deepEqual(row, original);
  });
}

test("empty, whitespace-only, exact-boundary and expanded-tab rows have no dropped whitespace or phantom lines", () => {
  for (const text of ["", " ".repeat(32), "abcdef", "    tab    stops  \t", "line  "]) {
    const row = fixture("ctx", text.replaceAll("\t", "    "));
    for (const columns of [12, 24, 100]) {
      const [item] = patched.displayRows({ rows: [row] }, [], null, columns);
      assert.equal(item.lines.flat().map(span => span[0]).join(""), row.s.map(span => span[0]).join(""));
      assert.equal(item.lines.length, Math.max(1, Math.ceil((patched.widestColumns([row]) - item.gutter) / (columns - item.gutter))));
    }
  }
});

test("surrogate pairs and wide glyphs remain whole at a styled-span/wrap boundary", () => {
  const row = fixture("add", "abc😀世界𠀀ＡＢ".repeat(20));
  // The fixture's syntax seam must not introduce malformed input.
  row.s = row.s.slice(0, 2).concat([[row.m.slice(1), "#98c379", "@ins"]]);
  const ctx = { t: theme, cursor: -1, selection: null, col: 7, onDown() {}, onMove() {} };
  for (const columns of [8, 9, 17, 80]) {
    const [item] = patched.displayRows({ rows: [row] }, [], null, columns);
    assert.deepEqual(ink(patched.renderRow(item, ctx)), ink(baseline.renderRow({ row, index: 0 }, ctx)));
    for (const [i, line] of item.lines.entries()) {
      assert.ok(line.every(span => span[0].isWellFormed()));
      assert.ok(line.reduce((n, span) => n + patched.displayColumns(span[0]), i ? item.gutter : 0) <= columns);
    }
  }
});

test("grapheme clusters survive wrap boundaries and syntax seams", () => {
  const oracle = new Intl.Segmenter("en", { granularity: "grapheme" });
  const samples = ["aaaaae\u0301", "aaaaa👩🏽‍💻", "aaaaa🇮🇳", "aaaaa1️⃣", "aaaaa가", "aaaaaक्‍ष"];
  for (const text of samples) {
    const row = fixture("add", text.repeat(3));
    // Put the syntax seam inside the first cluster, not just between clusters.
    const seam = 5 + [...text.slice(5)][0].length;
    row.s = row.s.slice(0, 2).concat([
      [text.slice(0, seam), "#98c379", "@ins"], [text.slice(seam) + text.repeat(2), "#c678dd", "@ins_emph"],
    ]);
    assert.ok(row.s.every(s => s[0].isWellFormed()));
    const full = row.s.map(s => s[0]).join("");
    const boundaries = new Set([...oracle.segment(full)].map(s => s.index + s.segment.length));
    const ctx = { t: theme, cursor: -1, selection: null, col: 7, onDown() {}, onMove() {} };
    for (const columns of [12, 8, 37, 1000, 12]) {
      const [item] = patched.displayRows({ rows: [row] }, [], null, columns);
      assert.deepEqual(ink(patched.renderRow(item, ctx)), ink(baseline.renderRow({ row, index: 0 }, ctx)));
      let end = 0;
      for (const [i, line] of item.lines.entries()) {
        const text = line.map(s => s[0]).join("");
        end += text.length;
        assert.ok(boundaries.has(end), `detached cluster at ${end} in ${JSON.stringify(full)}`);
        assert.ok(patched.displayColumns(text) + (i ? item.gutter : 0) <= columns);
      }
    }
  }
  for (const [text, width] of [["e\u0301", 1], ["👩🏽‍💻", 2], ["🇮🇳", 2], ["1️⃣", 2], ["가", 2]]) {
    assert.equal(patched.displayColumns(text), width, text);
  }
});

test("PageDown uses measured offsets rather than skipping eight viewports of wrapped rows", async () => {
  const rows = Array.from({ length: 20 }, (_, i) => fixture("add", "x".repeat(120), i + 1));
  const { v, cx } = await boot(GitDiff, rows, { width: 140, height: 180 });
  assert.equal(v.scroll.top, 0);
  v.command("key:pagedown", cx);
  v.render(cx);
  assert.equal(v.scroll.top, 180);
  assert.equal(v.cursor, v.display[v.scroll.indexAt(0)].index);
  assert.ok(v.cursor < 8);
  v.command("key:pageup", cx);
  v.render(cx);
  assert.equal(v.scroll.top, 0);
  v.command("key:space", cx);
  v.render(cx);
  assert.equal(v.scroll.top, 180);
});

test("paging preserves the cursor's viewport position and never reverses direction at a clamped boundary", async () => {
  const rows = Array.from({ length: 20 }, (_, i) => fixture("add", "short", i + 1));
  const { v, cx } = await boot(GitDiff, rows, { width: 140, height: 90, vim: true });
  for (const [edge, key, cursor] of [["end", "pagedown", 19], ["home", "pageup", 0]]) {
    v.command(`key:${edge}`, cx);
    v.render(cx);
    v.anchor = v.cursor;
    const top = v.scroll.top;
    v.command(`key:${key}`, cx);
    v.render(cx);
    assert.equal(v.scroll.top, top);
    assert.equal(v.cursor, cursor);
    assert.deepEqual(v.selection(), [cursor, cursor]);
    const tree = v.render(cx);
    within(tree).find(n => n.attrs.id === "gitview-diff").events.on_key_down({
      key: key === "pagedown" ? "d" : "u", modifiers: { control: true },
    }, cx);
    v.render(cx);
    assert.equal(v.scroll.top, top);
    assert.equal(v.cursor, cursor);
  }
  v.line(-Infinity);
  v.line(2);
  v.render(cx);
  const offset = v.rowOffset(v.cursor);
  assert.equal(offset, 36);
  v.command("key:pagedown", cx);
  v.render(cx);
  assert.equal(v.cursor, 7);
  assert.equal(v.rowOffset(v.cursor), offset);
  v.command("key:pageup", cx);
  v.render(cx);
  assert.equal(v.cursor, 2);
  assert.equal(v.rowOffset(v.cursor), offset);
});

test("a million-character source row builds only viewport continuations on initial layout and redraw", async () => {
  const rows = [fixture("add", "x".repeat(1_040_000), 1)];
  const { v, cx, unmeasuredTree } = await boot(GitDiff, rows, { width: 280, height: 90 });
  const visualRows = tree => within(tree).filter(n => /^d0-\d+$/.test(n.attrs.id));
  const layout = v.display;
  const item = layout[0];
  assert.ok(item.lines.length > 30_000);
  assert.equal(visualRows(v.render(cx)).length, Math.ceil(v.scroll.height / patched.ROW));
  assert.equal(visualRows(unmeasuredTree).length, 0);
  for (const top of [0, 1234 * patched.ROW + 5, v.scroll.total() - v.scroll.height, 0]) {
    const before = v.render(cx);
    within(before).find(n => n.attrs.id === "gitview-diff-rows").events.on_scroll_wheel({
      delta: { x: 0, y: v.scroll.top - top },
    }, cx);
    const tree = v.render(cx);
    const nodes = visualRows(tree);
    const start = Math.floor(v.scroll.top / patched.ROW);
    const end = Math.min(item.lines.length, Math.ceil((v.scroll.top + v.scroll.height) / patched.ROW));
    assert.equal(nodes.length, end - start);
    assert.ok(nodes.length <= Math.ceil(v.scroll.height / patched.ROW) + 1);
    assert.deepEqual(nodes.map(n => n.attrs.id), Array.from({ length: end - start }, (_, i) => `d0-${start + i}`));
    assert.equal(v.display, layout);
    assert.equal(v.scroll.total(), item.lines.length * patched.ROW);
    nodes.at(-1).events.on_mouse_down({ click_count: 1, modifiers: {} }, cx);
    v.up(cx);
    assert.equal(v.cursor, 0);
    assert.equal(v.lineAt(v.cursor), 1);
  }
});

test("full and vim half pages traverse an oversized row in both directions without changing its source selection or snippet", async () => {
  const rows = [fixture("add", "giantToken".repeat(80), 3), fixture("ctx", "next source line", 4)];
  const { v, cx } = await boot(GitDiff, rows, { width: 140, height: 90, vim: true });
  v.anchor = 0;
  const seen = new Set();
  function visible() {
    const start = Math.floor(v.scroll.top / patched.ROW);
    const end = Math.min(v.display[0].lines.length, Math.ceil((v.scroll.top + v.scroll.height) / patched.ROW));
    for (let i = start; i < end; i++) seen.add(i);
  }
  visible();
  for (const key of ["d", "u"]) {
    const tree = v.render(cx);
    within(tree).find(n => n.attrs.id === "gitview-diff").events.on_key_down({ key, modifiers: { control: true } }, cx);
    v.render(cx);
    assert.equal(v.scroll.top, key === "d" ? 45 : 0);
    assert.equal(v.cursor, 0);
  }
  for (;;) {
    const before = v.scroll.top;
    v.command("key:pagedown", cx);
    v.render(cx);
    visible();
    assert.equal(v.scroll.top, Math.min(before + v.scroll.height, v.scroll.total() - v.scroll.height));
    assert.equal(v.cursor, 0);
    assert.deepEqual(v.selection(), [0, 0]);
    if (v.scroll.top === before) break;
  }
  assert.equal(seen.size, v.display[0].lines.length);
  for (;;) {
    const before = v.scroll.top;
    v.command("key:pageup", cx);
    v.render(cx);
    assert.equal(v.scroll.top, Math.max(0, before - v.scroll.height));
    assert.equal(v.cursor, 0);
    if (v.scroll.top === 0) break;
  }
  v.annotate();
  assert.equal(v.pendingNote.snippet, `${rows[0].m}\n`);
  assert.deepEqual([v.pendingNote.start, v.pendingNote.end], [3, 3]);
});

test("paging accounts for review-card heights without inventing source rows", async () => {
  const rows = [fixture("add", "short", 1), fixture("add", "next", 2)];
  const { v, cx } = await boot(GitDiff, rows, { width: 140, height: 90 });
  v.command("note:" + Array(20).fill("review").join("\n"), cx);
  v.render(cx);
  v.scroll.top = 0;
  v.pendingReveal = v.scroll.pending = null;
  v.anchor = 0;
  v.command("key:pagedown", cx);
  v.render(cx);
  assert.equal(v.scroll.top, 90);
  assert.ok(v.display[v.scroll.indexAt(0)].note);
  assert.equal(v.cursor, 1);
  assert.deepEqual(v.selection(), [0, 1]);
  v.annotate();
  assert.equal(v.pendingNote.snippet, rows.map(r => `${r.m}\n`).join(""));
});

test("paging upward across a review card returns the cursor to the visible source row", async () => {
  const rows = [fixture("add", "short", 1), fixture("add", "next", 2)];
  const { v, cx } = await boot(GitDiff, rows, { width: 140, height: 90 });
  v.command("note:" + Array(20).fill("review").join("\n"), cx);
  v.command("key:home", cx);
  v.render(cx);
  v.anchor = 0;
  v.command("key:pagedown", cx);
  v.render(cx);
  assert.equal(v.scroll.top, 90);
  assert.equal(v.cursor, 1);
  v.command("key:pageup", cx);
  v.render(cx);
  assert.equal(v.scroll.top, 0);
  assert.equal(v.cursor, 0);
  assert.ok(v.rowOffset(v.cursor) >= 0 && v.rowOffset(v.cursor) < v.scroll.height);
  assert.deepEqual(v.selection(), [0, 0]);
  v.command("key:pageup", cx);
  v.render(cx);
  assert.equal(v.cursor, 0);
  v.annotate();
  assert.equal(v.pendingNote.snippet, `${rows[0].m}\n`);
});

test("the actual pane reflows on width and font metrics while retaining its logical cursor, anchor and scroll position", async () => {
  const rows = [fixture("ctx", "context ".repeat(80), 1), fixture("add", "new ".repeat(80), 2), fixture("ctx", "end ".repeat(40), 3)];
  const { v, cx } = await boot(GitDiff, rows);
  v.down(0, { click_count: 1, modifiers: {} }, cx);
  v.over(1, cx);
  v.up(cx);
  v.render(cx);
  const heights = [...v.scroll.sizes];
  v.scroll.top = v.scroll.offsets[1] - 20;
  const offset = v.rowOffset(v.cursor);
  let tree = v.render(cx);
  within(tree).find(node => node.attrs.id === "gitview-diff").events.on_size_change({ width: 560 }, cx);
  v.render(cx);
  assert.ok(v.scroll.total() < heights.reduce((a, b) => a + b));
  assert.deepEqual(v.selection(), [0, 1]);
  assert.equal(v.lineAt(v.cursor), 2);
  assert.equal(v.rowOffset(v.cursor), offset);
  tree = v.render(cx);
  within(tree).find(node => node.attrs.id === "gitview-diff").events.on_size_change({ width: 280 }, cx);
  v.render(cx);
  assert.deepEqual(v.scroll.sizes, heights);
  const before = cx.notifications;
  v.setColumn(14, cx);
  assert.ok(cx.notifications > before);
  v.render(cx);
  assert.ok(v.scroll.total() > heights.reduce((a, b) => a + b));
  assert.equal(v.scroll.left, 0);
});

test("every continuation is vertically reachable in a row taller than the viewport and hits its original source row", async () => {
  const rows = [fixture("add", "giantToken".repeat(2000)), fixture("ctx", "next source line", 4)];
  const { v, cx } = await boot(GitDiff, rows, { width: 140, height: 90 });
  assert.ok(v.scroll.sizes[0] > v.scroll.height);
  const seen = new Set();
  for (;;) {
    const tree = v.render(cx);
    const scroller = within(tree).find(node => node.attrs.id === "gitview-diff-rows");
    const item = v.display[0];
    const start = Math.max(0, Math.floor(v.scroll.top / patched.ROW));
    const end = Math.min(item.lines.length, Math.ceil((v.scroll.top + v.scroll.height) / patched.ROW));
    for (let i = start; i < end; i++) {
      const y = i * patched.ROW + 1 - v.scroll.top;
      if (y < 0 || y >= v.scroll.height) continue;
      assert.equal(v.display[v.scroll.indexAt(y)].index, 0);
      const node = within(tree).find(n => n.attrs.id === `d0-${i}`);
      assert.ok(node);
      node.events.on_mouse_down({ click_count: 1, modifiers: {} }, cx);
      assert.equal(v.cursor, 0);
      seen.add(i);
    }
    const before = v.scroll.top;
    scroller.events.on_scroll_wheel({ delta: { x: 0, y: -v.scroll.height } }, cx);
    if (v.scroll.top === before) break;
  }
  assert.equal(seen.size, v.display[0].lines.length);
  assert.equal([...seen].sort((a, b) => a - b).map(i => v.display[0].lines[i].map(span => span[0]).join("")).join(""), rows[0].s.map(span => span[0]).join(""));
  v.line(-Infinity);
  v.render(cx);
  assert.equal(v.scroll.top, 0);
  assert.equal(v.display.length, rows.length);
});

test("continuation handlers select logical ranges; notes match the unwrapped baseline and cards follow the entire row", async () => {
  const rows = [fixture("ctx", "context ".repeat(30), 1), fixture("del", "old ".repeat(60), 2),
    fixture("add", "replacement ".repeat(60), 2), { k: "fold", s: [["  unchanged lines", "@fold_fg", null]], m: "" },
    fixture("ctx", "last ".repeat(20), 4)];
  for (const [a, b] of [[2, 2], [0, 2], [2, 0], [1, 1], [0, 4]]) {
    let expected;
    for (const Type of [Unwrapped, GitDiff]) {
      const { v, cx } = await boot(Type, rows, { width: 280, height: 10000 });
      const tree = v.render(cx);
      const down = within(tree).filter(n => n.events.on_mouse_down && String(n.attrs.id).startsWith(`d${a}`)).at(-1);
      const over = within(tree).filter(n => n.events.on_mouse_move && String(n.attrs.id).startsWith(`d${b}`)).at(-1);
      down.events.on_mouse_down({ click_count: 1, modifiers: {} }, cx);
      over.events.on_mouse_move({}, cx);
      v.up(cx);
      assert.deepEqual(v.selection() ?? [v.cursor, v.cursor], [Math.min(a, b), Math.max(a, b)]);
      v.annotate();
      assert.ok(v.pendingNote);
      const range = { ...v.pendingNote };
      if (Type === Unwrapped) expected = range;
      else assert.deepEqual(range, expected);
      assert.equal(range.snippet, rows.slice(Math.min(a, b), Math.max(a, b) + 1).filter(r => r.k !== "fold").map(r => `${r.m}\n`).join(""));
      v.saveNote("review", cx);
      const [note] = world.shared["gitview.notes"][":/repo"];
      assert.equal(note.snippet, range.snippet);
      v.render(cx);
      const at = v.display.findIndex(item => item.note);
      const original = baseline.displayRows({ rows }, [note], null).findIndex(item => item.note);
      assert.equal(at, original);
      if (at >= 0) assert.equal(v.scroll.offsets[at], v.scroll.sizes.slice(0, at).reduce((n, size) => n + size, 0));
    }
  }
});

test("folds and Enter keep source positions on working, cached, commit and base views", async () => {
  const rows = [fixture("ctx", "context ".repeat(30), 1), fixture("del", "removed ".repeat(30), 2),
    fixture("add", "added ".repeat(30), 2), { k: "fold", s: [["  unchanged lines", "@fold_fg", null]], m: "" }];
  for (const view of [{}, { cached: true, section: "staged" }, { section: "commit", commit: "abc" }, { section: "branch", base: { label: "base", merge_base: "abc" } }]) {
    const { v, cx, execs } = await boot(GitDiff, rows, { view });
    assert.ok(v.display[2].lines.length > 1);
    v.down(1, { click_count: 1, modifiers: {} }, cx);
    v.up(cx);
    assert.equal(v.lineAt(v.cursor), 2);
    v.enterKey(cx);
    await new Promise(setImmediate);
    const editor = execs.find(args => args.includes("nvim"));
    assert.equal(editor[editor.indexOf("--line") + 1], "2");
    v.line(Infinity);
    v.enterKey(cx);
    await v.loads.idle(cx);
    assert.equal(v.unfold, true);
    assert.ok(execs.some(args => args.includes("--unfold")));
  }
});

test("relative gutters are drawn for the current logical cursor, not cached at a wrap point", async () => {
  const rows = [fixture("ctx", "one ".repeat(30), 10), fixture("add", "two ".repeat(30), 11)];
  const { v, cx } = await boot(GitDiff, rows, { height: 10000, vim: true });
  const text = tree => ink(within(tree).find(node => node.attrs.id === "d0-0")).map(c => c[0]).join("");
  v.line(-Infinity);
  const first = text(v.render(cx));
  const layout = v.display;
  v.line(1);
  const next = text(v.render(cx));
  assert.equal(v.display, layout);
  assert.ok(first.startsWith("   10 "));
  assert.ok(next.startsWith("    1 "));
  const { yankText } = await import(pathToFileURL(`${process.env.GITVIEW_DIFF}/vim.js`));
  assert.equal(yankText(v.diff.rows, 0, 1), rows.map(row => row.m.slice(1) + "\n").join(""));
});
