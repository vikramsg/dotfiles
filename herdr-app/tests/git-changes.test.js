// git-changes: what git's output says changed and what each scope compares with (changes.js),
// the tree and its keys (tree.js), the picker (picker.js), and the panel's keys (keys.js).

import { test } from "node:test";
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdtempSync, rmSync, unlinkSync, writeFileSync, mkdirSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import {
  BRANCHES_ARGS, LOG_ARGS, STATUS_ARGS, UNTRACKED_ARGS, WORKTREES_ARGS, automaticBase, baseRef, branchRows, commitFilesArgs,
  commitRows, followsWorkingTree, nameStatusArgs, parseLog, parseNameStatus, parseStatus, parseWorktrees, reviewed, sidebarDiff,
  worktreeName, worktreeRows,
} from "../mods/git-changes/changes.js";
import { ChangeTree } from "../mods/git-changes/tree.js";
import { Picker, pickerKey } from "../mods/git-changes/picker.js";
import { SHORTCUTS, helpKey, helpRow, panelKey } from "../mods/git-changes/keys.js";

test("git status marks: added, untracked, modified, deleted and conflicts", () => {
  const out = ["A  new.txt", "?? sp ace.txt", " M a/b.js", "MM c.js", "D  gone.txt", " D a/old.js", "UU x", "AA y", ""].join("\0");
  assert.deepEqual(parseStatus(out).map((f) => `${f.status} ${f.path}`), ["A new.txt", "A sp ace.txt", "M a/b.js", "M c.js", "D gone.txt", "D a/old.js", "U x", "U y"]);
});

test("git diff --name-status and the untracked files list as one, untracked last", () => {
  const diff = ["M", "a.js", "D", "b/c.js", "A", "d e.js", ""].join("\0");
  assert.deepEqual(parseNameStatus(diff, "u.txt\0w/v.txt\0").map((f) => `${f.status} ${f.path}`), ["M a.js", "D b/c.js", "A d e.js", "A u.txt", "A w/v.txt"]);
  assert.deepEqual(parseNameStatus("", ""), []);
});

test("Automatic is origin/HEAD's branch, else the first fallback that exists, as leaf diff --branch", () => {
  assert.equal(automaticBase("origin/develop", () => true), "origin/develop");
  assert.equal(automaticBase(null, (n) => n === "main" || n === "master"), "main");
  assert.equal(automaticBase(null, (n) => n === "origin/master" || n === "main"), "origin/master");
  assert.equal(automaticBase(null, () => false), null);
  assert.equal(baseRef({ kind: "chosen", ref: "dev" }, "main"), "dev");
  assert.equal(baseRef({ kind: "automatic" }, "main"), "main");
});

const commit = { sha: "0123456789abcdef0123456789abcdef01234567", short: "0123456", subject: "fix: a | b: ç" };
const commitScope = { kind: "commit", on: null, root: "/r", commit };

test("a file's diff goes to the sidebar against HEAD, after the base in the branch scope, or as the commit's", () => {
  const file = { path: "a/b:c.js", status: "M" };
  assert.equal(sidebarDiff("/r", file, { kind: "uncommitted" }, "main"), "app-sidebar.diff:/r/a/b:c.js");
  assert.equal(sidebarDiff("/r/", file, { kind: "branch" }, "origin/main"), "app-sidebar.diff:origin/main:/r/a/b:c.js");
  assert.equal(sidebarDiff("/r", file, commitScope, "main"), `app-sidebar.commit:${commit.sha}:/r/a/b:c.js`);
});

test("only a commit's scope stops following the working tree", () => {
  assert.ok(followsWorkingTree({ kind: "uncommitted" }));
  assert.ok(followsWorkingTree({ kind: "branch" }));
  assert.ok(!followsWorkingTree(commitScope));
});

test("git log lines split into hash, short hash and subject", () => {
  const out = `${commit.sha}\x1f${commit.short}\x1f${commit.subject}\nfff\x1ff\x1f\n`;
  assert.deepEqual(parseLog(out), [commit, { sha: "fff", short: "f", subject: "" }]);
});

const files = (...paths) => paths.map((path) => ({ path, status: "M" }));
const shown = (tree) => tree.rows().map((r) => `${"  ".repeat(r.depth)}${r.dir ? (r.open ? "v " : "> ") : ""}${r.name}`);

test("folders come first, each by name, open until closed", () => {
  const tree = new ChangeTree();
  tree.setFiles(files("z.txt", "a/y.js", "a/b/x.js", "c/w.js"));
  assert.deepEqual(shown(tree), ["v a", "  v b", "    x.js", "  y.js", "v c", "  w.js", "z.txt"]);
  tree.toggle("a");
  assert.deepEqual(shown(tree), ["> a", "v c", "  w.js", "z.txt"]);
});

test("arrows move and land on files, Enter opens a file, Left and Right close and open folders", () => {
  const tree = new ChangeTree();
  tree.setFiles(files("a/x.js", "a/y.js", "z.txt"));
  assert.deepEqual(tree.key("down"), { kind: "none" }); // nothing selected: the first row
  assert.equal(tree.selected, "a");
  assert.deepEqual(tree.key("down"), { kind: "preview", file: tree.files[0] });
  assert.deepEqual(tree.key("enter"), { kind: "open", file: tree.files[0] });
  assert.deepEqual(tree.key("left"), { kind: "none" });
  assert.equal(tree.selected, "a");
  tree.key("left");
  assert.deepEqual(shown(tree), ["> a", "z.txt"]);
  tree.key("right");
  assert.deepEqual(shown(tree)[0], "v a");
  assert.deepEqual(tree.key("right"), { kind: "preview", file: tree.files[0] });
  for (let i = 0; i < 5; i++) tree.key("down");
  assert.equal(tree.selected, "z.txt");
  assert.deepEqual(tree.key("down"), { kind: "none" });
});

test("a refresh keeps closed folders and the selection that still hold changes", () => {
  const tree = new ChangeTree();
  tree.setFiles(files("a/x.js", "b/y.js"));
  tree.toggle("a");
  tree.selected = "b/y.js";
  tree.setFiles(files("a/x.js", "b/y.js", "c.js"));
  assert.ok(tree.closed.has("a"));
  assert.equal(tree.selected, "b/y.js");
  tree.setFiles(files("c.js"));
  assert.equal(tree.closed.size, 0);
  assert.equal(tree.selected, null);
});

test("the base picker starts on the worktree's choice, filters ignoring case and keeps Automatic first", () => {
  const picker = new Picker(branchRows(["main", "feat/Login", "dev"], { kind: "chosen", ref: "dev" }));
  assert.equal(picker.current().label, "dev");
  picker.filter("LOG");
  assert.deepEqual(picker.rows().map((r) => r.label), ["feat/Login"]);
  picker.filter("");
  assert.equal(picker.current().label, "Automatic");
  picker.move(-1);
  assert.equal(picker.selected, 0);
  picker.move(10);
  assert.equal(picker.current().label, "dev");
  assert.deepEqual(new Picker(branchRows([], { kind: "chosen", ref: "gone" })).current().value, { kind: "automatic" });
  picker.filter("nothing");
  assert.equal(picker.current(), null);
});

test("the commit picker starts on the commit shown, else the newest, and filters by hash or subject", () => {
  const older = { sha: "a".repeat(40), short: "aaaaaaa", subject: "Add Login" };
  assert.equal(new Picker(commitRows([commit, older], { kind: "uncommitted" })).current().value, commit);
  const picker = new Picker(commitRows([commit, older], { ...commitScope, commit: older }));
  assert.equal(picker.current().value, older);
  picker.filter("login");
  assert.deepEqual(picker.rows().map((r) => r.value), [older]);
  picker.filter("0123");
  assert.deepEqual(picker.rows().map((r) => r.value), [commit]);
});

test("git worktree list keeps worktrees with a branch or detached, and skips bare and prunable ones", () => {
  const out = [
    ["worktree /r/bare.git", "bare"],
    ["worktree /r/main", "HEAD aaa", "branch refs/heads/main"],
    ["worktree /r/wt/feat\nx", "HEAD bbb", "branch refs/heads/feat/x", "locked"],
    ["worktree /r/wt/gone", "HEAD ccc", "branch refs/heads/gone", "prunable gitdir file points to non-existent location"],
    ["worktree /r/wt/old", "HEAD ddd", "detached", "prunable"],
    ["worktree /r/wt/look", "HEAD eee", "detached"],
  ].map((block) => `${block.join("\0")}\0`).join("\0");
  assert.deepEqual(parseWorktrees(out), [
    { path: "/r/main", branch: "main" },
    { path: "/r/wt/feat\nx", branch: "feat/x" },
    { path: "/r/wt/look", branch: null },
  ]);
  assert.equal(worktreeName("/r/wt/feat-x/"), "feat-x");
});

test("the worktree picker starts on the worktree shown and filters by name or branch; the pane's own drops the pick", () => {
  const worktrees = [{ path: "/r/main", branch: "main" }, { path: "/r/wt/feat-x", branch: "feat/x" }, { path: "/r/wt/look", branch: null }];
  const picker = new Picker(worktreeRows(worktrees, "/r/wt/feat-x", "/r/main"));
  assert.equal(picker.current().value, worktrees[1]);
  assert.equal(reviewed(worktrees[1], "/r/main"), worktrees[1]);
  assert.equal(reviewed(worktrees[0], "/r/main"), null);
  picker.filter("DETACHED");
  assert.deepEqual(picker.rows().map((r) => r.value), [worktrees[2]]);
  picker.filter("feat/");
  assert.deepEqual(picker.rows().map((r) => r.value), [worktrees[1]]);
});

const key = (k, extra = {}) => ({ key: k, key_char: k.length === 1 ? k : null, modifiers: {}, ...extra });

test("in the tree, u, b, g and w pick a scope or a picker, Esc leaves and arrows move", () => {
  assert.deepEqual(panelKey(key("u")), { kind: "uncommitted" });
  assert.deepEqual(panelKey(key("b")), { kind: "pick", what: "base" });
  assert.deepEqual(panelKey(key("g")), { kind: "pick", what: "commit" });
  assert.deepEqual(panelKey(key("w")), { kind: "pick", what: "worktree" });
  assert.deepEqual(panelKey(key("escape")), { kind: "leave" });
  assert.deepEqual(panelKey(key("down")), { kind: "tree", key: "down" });
  assert.equal(panelKey(key("x")), null);
  assert.equal(panelKey(key("left", { modifiers: { platform: true, alt: true } })), null);
});

test("in the menu, Esc closes it and arrows scroll it; over the tree u, b, g and w still act", () => {
  assert.deepEqual(helpKey(key("escape"), "picker"), { kind: "close" });
  assert.deepEqual(helpKey(key("down"), "picker"), { kind: "scroll", delta: 1 });
  assert.deepEqual(helpKey(key("enter"), "tree"), { kind: "none" });
  assert.deepEqual(helpKey(key("g"), "tree"), { kind: "pick", what: "commit" });
  assert.deepEqual(helpKey(key("g"), "picker"), { kind: "none" });
  assert.equal(helpRow(0, -1), 0);
  assert.equal(helpRow(SHORTCUTS.length - 1, 1), SHORTCUTS.length - 1);
});

test("the picker's field leaves Up, Down, Ctrl+P, Ctrl+N and Esc to the panel", () => {
  assert.deepEqual(pickerKey(key("down")), { kind: "move", delta: 1 });
  assert.deepEqual(pickerKey(key("p", { modifiers: { control: true } })), { kind: "move", delta: -1 });
  assert.deepEqual(pickerKey(key("n", { modifiers: { control: true } })), { kind: "move", delta: 1 });
  assert.deepEqual(pickerKey(key("escape")), { kind: "close" });
  assert.equal(pickerKey(key("x")), null);
  assert.equal(pickerKey(key("down", { modifiers: { platform: true, alt: true } })), null);
});

test("on a real repository, each scope's git commands list what changed", () => {
  const dir = mkdtempSync(join(tmpdir(), "git-changes-"));
  const git = (...args) => execFileSync("git", ["-c", "user.email=a@b", "-c", "user.name=a", ...args], { cwd: dir, encoding: "utf8" });
  try {
    git("init", "-q", "-b", "main");
    mkdirSync(join(dir, "d"));
    for (const f of ["a.txt", "d/b.txt", "gone.txt", "staged.txt"]) writeFileSync(join(dir, f), "1\n");
    git("add", ".");
    git("commit", "-qm", "one");
    git("checkout", "-qb", "feat");
    writeFileSync(join(dir, "d/b.txt"), "2\n");
    git("commit", "-qam", "two");
    writeFileSync(join(dir, "a.txt"), "2\n");
    writeFileSync(join(dir, "staged.txt"), "2\n");
    git("add", "staged.txt");
    unlinkSync(join(dir, "gone.txt"));
    writeFileSync(join(dir, "new.txt"), "n\n");
    const sorted = (list) => list.map((f) => `${f.status} ${f.path}`).sort();
    assert.deepEqual(sorted(parseStatus(git(...STATUS_ARGS))), ["A new.txt", "D gone.txt", "M a.txt", "M staged.txt"]);
    const mb = git("merge-base", "main", "HEAD").trim();
    assert.deepEqual(sorted(parseNameStatus(git(...nameStatusArgs(mb)), git(...UNTRACKED_ARGS))), ["A new.txt", "D gone.txt", "M a.txt", "M d/b.txt", "M staged.txt"]);
    assert.deepEqual(git(...BRANCHES_ARGS).split("\n").filter(Boolean), ["feat", "main"]);
    assert.deepEqual(parseLog(git(...LOG_ARGS)).map((c) => c.subject), ["two", "one"]);
  } finally {
    rmSync(dir, { recursive: true });
  }
});

test("on a real repository, a commit lists its own files: a root's all, a merge's against its first parent", () => {
  const dir = mkdtempSync(join(tmpdir(), "git-changes-"));
  const git = (...args) => execFileSync("git", ["-c", "user.email=a@b", "-c", "user.name=a", ...args], { cwd: dir, encoding: "utf8" });
  const files = (rev) => parseNameStatus(git(...commitFilesArgs(git("rev-parse", rev).trim())), "").map((f) => `${f.status} ${f.path}`);
  try {
    git("init", "-q", "-b", "main");
    writeFileSync(join(dir, "a.txt"), "1\n");
    writeFileSync(join(dir, "gone.txt"), "1\n");
    git("add", ".");
    git("commit", "-qm", "root");
    git("checkout", "-qb", "feat");
    writeFileSync(join(dir, "b.txt"), "1\n");
    git("add", ".");
    git("commit", "-qm", "feat");
    git("checkout", "-q", "main");
    writeFileSync(join(dir, "a.txt"), "2\n");
    git("rm", "-q", "gone.txt");
    git("commit", "-qam", "two");
    git("merge", "-q", "--no-edit", "feat");
    assert.deepEqual(files("HEAD~1"), ["M a.txt", "D gone.txt"]);
    assert.deepEqual(files("HEAD"), ["A b.txt"]);
    assert.deepEqual(files("HEAD~2"), ["A a.txt", "A gone.txt"]);
  } finally {
    rmSync(dir, { recursive: true });
  }
});

test("on a real repository, the worktree list holds the main and live worktrees, not a removed one's", () => {
  const top = mkdtempSync(join(tmpdir(), "git-changes-"));
  const dir = join(top, "main");
  mkdirSync(dir);
  const git = (...args) => execFileSync("git", ["-c", "user.email=a@b", "-c", "user.name=a", ...args], { cwd: dir, encoding: "utf8" });
  try {
    git("init", "-q", "-b", "main");
    writeFileSync(join(dir, "a.txt"), "1\n");
    git("add", ".");
    git("commit", "-qm", "one");
    git("worktree", "add", "-q", join(top, "feat"), "-b", "feat");
    git("worktree", "add", "-q", "--detach", join(top, "gone"));
    rmSync(join(top, "gone"), { recursive: true });
    const root = git("rev-parse", "--show-toplevel").trim();
    const listed = parseWorktrees(git(...WORKTREES_ARGS));
    assert.deepEqual(listed.map((w) => [worktreeName(w.path), w.branch]), [["main", "main"], ["feat", "feat"]]);
    assert.equal(listed[0].path, root); // as rev-parse names it, so rows can match the panel's root
  } finally {
    rmSync(top, { recursive: true });
  }
});
