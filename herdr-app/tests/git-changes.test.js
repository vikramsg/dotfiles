// git-changes: what git's output says changed and what each scope compares with (changes.js),
// the tree and its keys (tree.js), and the base picker (bases.js).

import { test } from "node:test";
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdtempSync, rmSync, unlinkSync, writeFileSync, mkdirSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import {
  BRANCHES_ARGS, STATUS_ARGS, UNTRACKED_ARGS, automaticBase, baseRef, nameStatusArgs, parseNameStatus, parseStatus, sidebarDiff,
} from "../mods/git-changes/changes.js";
import { ChangeTree } from "../mods/git-changes/tree.js";
import { BasePicker } from "../mods/git-changes/bases.js";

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

test("a file's diff goes to the sidebar against HEAD, or after the base in the branch scope", () => {
  const file = { path: "a/b:c.js", status: "M" };
  assert.equal(sidebarDiff("/r", file, { kind: "uncommitted" }, "main"), "app-sidebar.diff:/r/a/b:c.js");
  assert.equal(sidebarDiff("/r/", file, { kind: "branch" }, "origin/main"), "app-sidebar.diff:origin/main:/r/a/b:c.js");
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

test("the picker starts on the worktree's choice, filters ignoring case and keeps Automatic first", () => {
  const picker = new BasePicker(["main", "feat/Login", "dev"], { kind: "chosen", ref: "dev" });
  assert.equal(picker.current().label, "dev");
  picker.filter("LOG");
  assert.deepEqual(picker.rows().map((r) => r.label), ["feat/Login"]);
  picker.filter("");
  assert.equal(picker.current().label, "Automatic");
  picker.move(-1);
  assert.equal(picker.selected, 0);
  picker.move(10);
  assert.equal(picker.current().label, "dev");
  assert.equal(new BasePicker([], { kind: "chosen", ref: "gone" }).current().label, "Automatic");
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
  } finally {
    rmSync(dir, { recursive: true });
  }
});
