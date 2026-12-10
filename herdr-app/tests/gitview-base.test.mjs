// gitview's base-branch picker, as patches/gitview-base.patch adds it, on disposable git repos:
// the engine's `branches` and `status --base-ref`, and the file list driven by its keys and its
// search field on upstream's stub host. `just --justfile herdr-app/justfile test-gitview` sets
// GITVIEW, the patched source checkout with the engine built in target/release. Every git command
// and engine op runs for real; only the app (panes, shared state, drawing, the text field) is
// the stub's.

import { test } from "node:test";
import assert from "node:assert/strict";
import { execFile, execFileSync } from "node:child_process";
import { mkdtempSync, mkdirSync, rmSync, writeFileSync } from "node:fs";
import { registerHooks } from "node:module";
import { tmpdir } from "node:os";
import { join } from "node:path";

const src = process.env.GITVIEW;
const { world, reset } = await import(`${src}/herdr-app/test/stub.mjs`);

// The stub's builders, with an InputState that holds its text and runs its handlers, in place of
// the stub's inert one: `edit(text, cx)` is the person typing, erasing or pasting (the host's
// `change`), `emit("submit" | "focus" | "blur", cx)` the rest. Registered after the stub's
// hooks, so it is the one that answers.
const FIELD = `
const el = () => new Proxy({}, { get: (t, k) => (k === "when" ? (c, f) => (c ? f(el()) : el()) : () => el()) });
const factory = () => el();
class Field {
  constructor(o = {}) { this.text = o.value ?? ""; this.handlers = {}; }
  value() { return this.text; }
  set_value(text) { this.text = text; }
  on(event, f) { (this.handlers[event] ??= []).push(f); return true; }
  emit(event, cx) { for (const f of this.handlers[event] ?? []) f({}, cx); }
  edit(text, cx) { this.text = text; this.emit("change", cx); }
  focus() { this.focused = (this.focused ?? 0) + 1; }
  blur() {}
}
export const div = factory, svg = factory, image = factory, h_flex = factory, v_flex = factory;
export const Input = { new: factory }, Textarea = { new: factory }, TextView = { new: factory };
export const InputState = { new: (o) => new Field(o) }, TextareaState = { new: factory };
export class View {}
`;
registerHooks({
  resolve(spec, ctx, next) {
    if (spec === "gpui-kit" || spec === "gpui-base") return { url: `data:text/javascript,${encodeURIComponent(FIELD)}`, shortCircuit: true };
    return next(spec, ctx);
  },
});
const { default: GitList } = await import(`${src}/herdr-app/mods/gitview/main.js`);
const { MODES } = await import(`${src}/herdr-app/mods/gitview/modes.js`);
const { runCommand } = await import(`${src}/herdr-app/mods/gitview/keys.js`);

const bin = `${src}/target/release/herdr-gitview`;
const scratch = mkdtempSync(join(tmpdir(), "gitview-base-"));
// An empty config folder: the engine's defaults, not this machine's gitview.toml.
const configDir = join(scratch, "config");
mkdirSync(configDir);
process.on("exit", () => rmSync(scratch, { recursive: true, force: true }));

const git = (cwd, ...args) => execFileSync("git", args, { cwd, encoding: "utf8" }).trim();

function engine(...args) {
  const out = execFileSync(bin, ["json", ...args], { encoding: "utf8", env: { ...process.env, GITVIEW_CONFIG_DIR: configDir } });
  return JSON.parse(out);
}

// Every ref and HEAD, to check a step changed none of them.
const refState = (cwd) => git(cwd, "for-each-ref", "--format=%(refname) %(objectname)") + "\n" + git(cwd, "rev-parse", "HEAD");

// A clone of an upstream with main (two commits) and `release` cut from its first, then in the
// clone: a local branch named `origin/main` at main's first commit (the collision), and
// `feature` cut from main with one commit. `feature` is checked out in `repo` and in a second
// worktree, `other`, on branch `other`.
function fixture() {
  const dir = mkdtempSync(join(scratch, "repo-"));
  const up = join(dir, "up");
  mkdirSync(up);
  git(up, "init", "-q", "-b", "main");
  git(up, "config", "user.email", "t@t");
  git(up, "config", "user.name", "t");
  writeFileSync(join(up, "base.txt"), "one\n");
  git(up, "add", ".");
  git(up, "commit", "-qm", "one");
  git(up, "branch", "release");
  writeFileSync(join(up, "main.txt"), "main\n");
  git(up, "add", ".");
  git(up, "commit", "-qm", "two");
  const repo = join(dir, "repo");
  git(dir, "clone", "-q", up, repo);
  git(repo, "config", "user.email", "t@t");
  git(repo, "config", "user.name", "t");
  git(repo, "branch", "origin/main", "main~1");
  git(repo, "checkout", "-qb", "feature");
  mkdirSync(join(repo, "sub"));
  writeFileSync(join(repo, "sub", "feature.txt"), "feature line\n");
  git(repo, "add", ".");
  git(repo, "commit", "-qm", "feature");
  const other = join(dir, "other");
  git(repo, "worktree", "add", "-q", "-b", "other", other, "feature");
  return { up, repo, other, root: git(repo, "rev-parse", "--show-toplevel"), otherRoot: git(other, "rev-parse", "--show-toplevel") };
}

const files = (status) => status.sections.flatMap((s) => s.files.map((f) => f.path)).sort();

test("branches lists every branch by its full ref, a collision as two, without origin/HEAD, and changes no ref", () => {
  const { repo } = fixture();
  const before = refState(repo);
  const { branches } = engine("branches", "--repo", repo);
  assert.deepEqual(branches.map((b) => [b.ref, b.kind]), [
    ["refs/heads/feature", "local"],
    ["refs/heads/main", "local"],
    ["refs/heads/origin/main", "local"],
    ["refs/heads/other", "local"],
    ["refs/remotes/origin/main", "remote"],
    ["refs/remotes/origin/release", "remote"],
  ]);
  const labels = branches.map((b) => b.label);
  assert.equal(new Set(labels).size, labels.length, "every label tells its branch apart");
  assert.equal(refState(repo), before);
});

test("status --base-ref compares with that exact branch: the local origin/main is not the remote one", () => {
  const { repo } = fixture();
  const local = engine("status", "--repo", repo, "--scope", "branch", "--base-ref", "refs/heads/origin/main");
  assert.equal(local.base.merge_base, git(repo, "merge-base", "HEAD", "refs/heads/origin/main"));
  assert.deepEqual(files(local), ["main.txt", "sub/feature.txt"]);
  const remote = engine("status", "--repo", repo, "--scope", "branch", "--base-ref", "refs/remotes/origin/main");
  assert.equal(remote.base.merge_base, git(repo, "merge-base", "HEAD", "refs/remotes/origin/main"));
  assert.deepEqual(files(remote), ["sub/feature.txt"]);
  assert.notEqual(local.base.label, remote.base.label);
  assert.throws(() => engine("status", "--repo", repo, "--scope", "branch", "--base-ref", "main"));
});

test("a chosen base that moves while HEAD stays is resolved again, a passed-back base notwithstanding", () => {
  const { repo } = fixture();
  const first = engine("status", "--repo", repo, "--scope", "branch", "--base-ref", "refs/heads/origin/main");
  git(repo, "branch", "-f", "origin/main", "main");
  const again = engine("status", "--repo", repo, "--scope", "branch", "--base-ref", "refs/heads/origin/main",
    "--base", first.base.label, "--merge-base", first.base.merge_base, "--head", first.head);
  assert.equal(again.head, first.head);
  assert.equal(again.base.merge_base, git(repo, "rev-parse", "main"));
  assert.deepEqual(files(again), ["sub/feature.txt"]);
});

test("the diff from the chosen base's merge-base shows the branch's own lines", () => {
  const { repo } = fixture();
  const st = engine("status", "--repo", repo, "--scope", "branch", "--base-ref", "refs/heads/origin/main");
  const text = (path) => engine("diff", "--repo", st.root, "--root", "--path", path, "--kind", "added",
    "--merge-base", st.base.merge_base, "--base", st.base.label).rows.map((r) => r.m).join("\n");
  assert.match(text("main.txt"), /main/);
  assert.match(text("sub/feature.txt"), /feature line/);
});

// ---- the file list ----------------------------------------------------------------

// The Changes panel's list on the stub host, shown and open in tab t1 at `cwd`. `held`: ops whose
// replies wait until the test releases them; `statuses`: the status ops it ran.
function panel(cwd) {
  reset({
    spaces: [{ id: "s1", active: true, folder: cwd, machine: null, tabs: [{ id: "t1", active: true }] }],
    panes: [{ pane: "p1", tab: "t1", terminal: "t5", cwd }],
    focused: { space: "s1", tab: "t1", pane: "p1", terminal: "t5", cwd },
    layout: { id: "root", children: [{ id: "panel", children: [{ id: "changes", content: { mod: "gitview" } }] }] },
  });
  world.shared["gitview.tabs"] = { t1: { cwd, on: null, space: "s1" } };
  const io = { held: new Set(), waiting: [], statuses: [] };
  world.readTextFile = async () => JSON.stringify({ bin });
  world.exec = (program, args) => new Promise((resolve) => {
    // `json [--trace <file>] <op> …` (engine.js gv).
    const rest = args.slice(args.indexOf("json") + 1);
    const op = rest[0] === "--trace" ? rest[2] : rest[0];
    if (op === "status") io.statuses.push(args);
    const go = () => execFile(program, args, { env: { ...process.env, GITVIEW_CONFIG_DIR: configDir } }, (err, stdout, stderr) =>
      resolve({ code: err ? err.code ?? 1 : 0, stdout, stderr }));
    if (io.held.has(op)) io.waiting.push(go);
    else go();
  });
  const cx = {
    focus_handle: () => ({ focus() {}, is_focused: () => true }),
    timer: { every() {} },
    spawn: (f) => Promise.resolve().then(() => f(cx)),
    sleep: () => new Promise((r) => setTimeout(r, 1)),
    notify() {},
    stop_propagation() {},
    bind_keys: (keys) => keys.length,
  };
  const list = new GitList();
  list.init({}, cx);
  list.notice(cx); // the panel's first look: its gitview in t1 shows (the app's timer)
  const key = (k, modifiers = {}, keyChar) => list.key({ key: k, modifiers, key_char: keyChar }, cx);
  // What the person leaves in the shown tab's base picker's search field.
  const type = (text) => list.baseQuery.edit(text, cx);
  // The person switches to `tab`, where the panel's gitview was opened at `dir` (a new tab the
  // first time).
  const showTab = (tab, dir) => {
    const s = world.spaces[0];
    if (!s.tabs.some((t) => t.id === tab)) s.tabs.push({ id: tab });
    for (const t of s.tabs) t.active = t.id === tab;
    world.focused = { ...world.focused, tab };
    world.shared["gitview.tabs"] = { ...world.shared["gitview.tabs"], [tab]: world.shared["gitview.tabs"][tab] ?? { cwd: dir, on: null, space: "s1" } };
    list.notice(cx);
  };
  return { list, cx, io, key, type, showTab, settle: () => settled(list) };
}

// Until no load runs, and nothing is left for notice() to act on.
async function settled(list) {
  for (let i = 0; i < 500; i++) {
    await new Promise((r) => setTimeout(r, 5));
    if (!list.loads.busy() && list.ctx?.key === list.context().key && list.loadedKey === list.ctx.key) return;
  }
  assert.fail(`the list did not settle: ${list.ctx?.key} / ${list.context().key} / ${list.loadedKey}`);
}

const chosen = () => world.shared["gitview.base"] ?? {};

const refs = (picker) => picker.rows().map((r) => r.ref);

test("b lists Automatic and the local branches, filtered as the search field changes; its Enter compares with the full ref, for its worktree only", async () => {
  const { repo, root, otherRoot } = fixture();
  const before = refState(repo);
  const p = panel(repo);
  await p.settle();
  assert.equal(p.list.scope, "worktree");
  p.key("b");
  await p.settle();
  assert.equal(p.list.mode, "bases");
  const picker = p.list.bases;
  assert.deepEqual(refs(picker), [null, "refs/heads/feature", "refs/heads/main", "refs/heads/origin/main", "refs/heads/other"], "no remote-tracking branch");
  // origin/release exists only as a remote-tracking branch.
  p.type("release");
  assert.deepEqual(refs(picker), []);
  p.type("origin/mj");
  assert.deepEqual(refs(picker), []);
  p.type("origin/m");
  assert.deepEqual(refs(picker), ["refs/heads/origin/main"], "the local origin/main, not the remote one");
  p.type("");
  assert.equal(refs(picker).length, 5);
  // A paste is one change; the match ignores case.
  p.type("HEADS/Origin");
  assert.deepEqual(refs(picker), ["refs/heads/origin/main"]);
  p.type("e");
  assert.deepEqual(refs(picker), ["refs/heads/feature", "refs/heads/origin/main", "refs/heads/other"]);
  // Up and Down in the field: only while it has the keys.
  runCommand(p.list, "bases:down", p.cx);
  assert.equal(picker.selected, 0);
  p.list.baseQuery.emit("focus", p.cx);
  assert.equal(p.list.typing, true);
  runCommand(p.list, "bases:down", p.cx);
  runCommand(p.list, "bases:down", p.cx);
  assert.equal(picker.current().ref, "refs/heads/other");
  runCommand(p.list, "bases:up", p.cx);
  assert.equal(picker.current().ref, "refs/heads/origin/main");
  p.type("ot");
  assert.equal(picker.current().ref, "refs/heads/other", "a change starts on the first match");
  p.list.baseQuery.emit("submit", p.cx);
  await p.settle();
  assert.equal(p.list.mode, "files");
  assert.equal(p.list.scope, "branch");
  assert.deepEqual(chosen(), { [`:${root}`]: "refs/heads/other" });
  assert.equal(p.list.work.where.base.merge_base, git(repo, "merge-base", "HEAD", "refs/heads/other"));
  assert.deepEqual(files(p.list.work.status), []);
  assert.equal(refState(repo), before, "choosing a base changes no ref");

  // The other worktree of the same repo, in another tab, keeps Automatic.
  p.showTab("t2", otherRoot);
  await p.settle();
  p.key("w");
  await p.settle();
  assert.equal(p.list.scope, "branch");
  assert.equal(p.list.ctx.base, null);
  assert.equal(p.list.work.where.root, otherRoot);
  assert.deepEqual(files(p.list.work.status), ["sub/feature.txt"]);
  assert.deepEqual(p.list.work.where.base, engine("status", "--repo", otherRoot, "--scope", "branch").base);
});

test("Enter with no match and Esc both leave the scope and the choice as they were", async () => {
  const { repo, root } = fixture();
  const p = panel(repo);
  await p.settle();
  p.key("b");
  await p.settle();
  p.type("zzz");
  assert.equal(p.list.bases.current(), null);
  p.list.baseQuery.emit("submit", p.cx);
  await p.settle();
  assert.equal(p.list.mode, "files");
  assert.equal(p.list.scope, "worktree");
  assert.equal(chosen()[`:${root}`], undefined);
  p.key("b");
  await p.settle();
  assert.equal(p.list.baseQuery.value(), "", "the search starts empty");
  p.type("main");
  p.key("escape");
  await p.settle();
  assert.equal(p.list.mode, "files");
  assert.equal(p.list.scope, "worktree");
  assert.equal(chosen()[`:${root}`], undefined);
});

test("the search field stops taking the keys once the picker closes", async () => {
  const { repo } = fixture();
  const p = panel(repo);
  await p.settle();
  p.list.viaApp = true; // the app's focus is on the list
  p.key("b");
  await p.settle();
  assert.ok(p.list.baseQuery.focused >= 1, "opening gives the field the keys");
  p.key("escape");
  const asked = p.list.baseQuery.focused;
  await new Promise((r) => setTimeout(r, 300));
  assert.equal(p.list.mode, "files");
  assert.equal(p.list.baseQuery.focused, asked, "no retry focuses the closed picker's field");
});

test("a worktree that chose a remote-tracking branch keeps comparing with it; the picker starts on Automatic", async () => {
  const { repo, root } = fixture();
  const p = panel(repo);
  world.shared["gitview.base"] = { [`:${root}`]: "refs/remotes/origin/main" };
  await p.settle();
  p.key("w");
  await p.settle();
  assert.equal(p.list.work.where.base.merge_base, git(repo, "merge-base", "HEAD", "refs/remotes/origin/main"));
  assert.equal(p.list.work.where.base.label, "remotes/origin/main");
  p.key("b");
  await p.settle();
  assert.equal(p.list.bases.current().ref, null);
  assert.ok(refs(p.list.bases).every((r) => !r?.startsWith("refs/remotes/")));
});

test("a tab on a subfolder of the worktree compares with the worktree's choice", async () => {
  const { repo, root } = fixture();
  world.shared = {};
  const p = panel(repo);
  await p.settle();
  p.key("b");
  await p.settle();
  p.type("heads/origin");
  p.key("enter");
  await p.settle();
  assert.equal(chosen()[`:${root}`], "refs/heads/origin/main");
  p.showTab("t2", join(repo, "sub"));
  await p.settle();
  p.key("w");
  await p.settle();
  assert.equal(p.list.work.where.root, root);
  assert.equal(p.list.work.where.base.label, "heads/origin/main");
  assert.deepEqual(files(p.list.work.status), ["main.txt", "sub/feature.txt"]);
  // Settled: another look asks nothing more.
  const asked = p.io.statuses.length;
  p.list.notice(p.cx);
  await p.settle();
  assert.equal(p.io.statuses.length, asked);
});

test("w goes back to the chosen base; Automatic forgets the choice", async () => {
  const { repo, root } = fixture();
  const p = panel(repo);
  await p.settle();
  p.key("b");
  await p.settle();
  p.type("main");
  p.key("enter");
  await p.settle();
  assert.equal(chosen()[`:${root}`], "refs/heads/main");
  assert.equal(p.list.work.where.base.label, "main");
  p.key("w");
  await p.settle();
  assert.equal(p.list.scope, "worktree");
  p.key("w");
  await p.settle();
  assert.equal(p.list.work.where.base.label, "main", "w goes back to the chosen base");

  p.key("b");
  await p.settle();
  assert.equal(p.list.bases.current().ref, "refs/heads/main", "the picker starts on the choice");
  p.type("auto");
  p.key("enter");
  await p.settle();
  assert.equal(chosen()[`:${root}`], undefined);
  assert.equal(p.list.scope, "branch");
  assert.deepEqual(p.list.work.where.base, engine("status", "--repo", root, "--scope", "branch").base);
});

test("reopened, the picker scrolls to the worktree's choice below the first rows", async () => {
  const { repo } = fixture();
  for (let i = 10; i < 30; i++) git(repo, "branch", `zz-${i}`, "main");
  const p = panel(repo);
  await p.settle();
  p.key("b");
  await p.settle();
  p.type("zz-29");
  p.key("enter");
  await p.settle();
  p.key("b");
  await p.settle();
  const picker = p.list.bases;
  assert.equal(picker.current().ref, "refs/heads/zz-29");
  // A viewport of four rows, then one draw of the picker's body.
  p.list.scroll.height = 112;
  MODES.bases.body(p.list, {}, true);
  const { top, height, offsets } = p.list.scroll;
  const row = picker.selected + 1; // after the 6 px pad
  assert.ok(offsets[row] >= top && offsets[row + 1] <= top + height, `row ${row} at ${offsets[row]}, viewport ${top}..${top + height}`);
});

test("a chosen base that moves under an unchanged HEAD is followed on the next poll", async () => {
  const { repo } = fixture();
  const p = panel(repo);
  await p.settle();
  p.key("b");
  await p.settle();
  p.type("heads/origin");
  p.key("enter");
  await p.settle();
  assert.deepEqual(files(p.list.work.status), ["main.txt", "sub/feature.txt"]);
  git(repo, "branch", "-f", "origin/main", "main");
  p.list.refresh(p.cx, { poll: true });
  await p.settle();
  assert.equal(p.list.work.where.base.merge_base, git(repo, "rev-parse", "main"));
  assert.deepEqual(files(p.list.work.status), ["sub/feature.txt"]);
});

test("a late branches reply fills only its own picker; the shown one lists its own", async () => {
  const { repo } = fixture();
  const p = panel(repo);
  await p.settle();
  p.io.held.add("branches");
  p.key("b");
  const first = p.list.bases;
  p.key("escape");
  p.key("b");
  const second = p.list.bases;
  assert.notEqual(first, second);
  for (let i = 0; i < 200 && p.io.waiting.length < 2; i++) await new Promise((r) => setTimeout(r, 5));
  assert.equal(p.io.waiting.length, 2, `branches asked ${p.io.waiting.length} times`);
  p.io.held.clear();
  const [late, own] = p.io.waiting.splice(0);
  own();
  for (let i = 0; i < 400 && second.loading; i++) await new Promise((r) => setTimeout(r, 5));
  assert.equal(second.loading, false);
  const shown = second.rows();
  p.type("zz"); // the person typed meanwhile
  late();
  await p.settle();
  assert.equal(p.list.bases, second);
  assert.equal(p.list.baseQuery.value(), "zz");
  p.type("");
  assert.deepEqual(second.rows(), shown);
  p.key("enter");
  await p.settle();
  assert.equal(p.list.mode, "files");
});

test("each tab has its own picker and search; a base chosen in one leaves another worktree's tab on Automatic", async () => {
  const { repo, root, otherRoot } = fixture();
  const p = panel(repo);
  await p.settle();
  p.key("b");
  await p.settle();
  const first = p.list.bases;
  p.type("main");
  p.showTab("t2", otherRoot);
  await p.settle();
  assert.equal(p.list.mode, "files", "t2 opens on its files, not t1's picker");
  assert.equal(p.list.bases, null);
  p.key("w");
  await p.settle();
  p.key("b");
  await p.settle();
  assert.equal(p.list.baseQuery.value(), "", "t2's search is its own");
  p.key("escape");
  await p.settle();

  p.showTab("t1");
  await p.settle();
  assert.equal(p.list.mode, "bases", "t1 kept its picker");
  assert.equal(p.list.bases, first);
  assert.equal(p.list.baseQuery.value(), "main");
  p.key("enter");
  await p.settle();
  assert.deepEqual(chosen(), { [`:${root}`]: "refs/heads/main" });

  p.showTab("t2");
  const asked = p.io.statuses.length;
  p.list.refresh(p.cx);
  await p.settle();
  assert.equal(p.list.work.where.root, otherRoot);
  const t2Asks = p.io.statuses.slice(asked);
  assert.ok(t2Asks.length > 0 && t2Asks.every((args) => !args.includes("--base-ref")), "t2 asks without t1's base");
  assert.deepEqual(p.list.work.where.base, engine("status", "--repo", otherRoot, "--scope", "branch").base);
});

test("in the picker, chords with Cmd or Alt are left to the app and ? still shows the keys", async () => {
  const { repo } = fixture();
  const p = panel(repo);
  await p.settle();
  p.key("b");
  await p.settle();
  assert.equal(p.key("c", { platform: true }), false);
  assert.equal(p.key("x", { alt: true }), false);
  p.key("/", { shift: true }, "?");
  assert.equal(p.list.baseQuery.value(), "");
  assert.equal(world.shared["gitview.base"], undefined);
});
