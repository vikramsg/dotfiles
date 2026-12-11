// file-tree's tree and its keys, git's marks (tree.js), the project search (search.js) and the
// icon lookup (icons.js).

import { test } from "node:test";
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdirSync, mkdtempSync, realpathSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { GitStatus, Tree } from "../mods/file-tree/tree.js";
import { FileIndex, parseQuery, resultStep } from "../mods/file-tree/search.js";
import { IconTheme } from "../mods/file-tree/icons.js";

// src/ (open, holding lib/ and main.js), docs/ (closed), README.md.
function sample() {
  const tree = new Tree();
  tree.setEntries("", [{ name: "README.md", dir: false }, { name: "src", dir: true }, { name: "docs", dir: true }]);
  tree.setEntries("src", [{ name: "main.js", dir: false }, { name: "lib", dir: true }]);
  tree.open.add("src");
  return tree;
}

const paths = (tree) => tree.rows().map((r) => `${"  ".repeat(r.depth)}${r.path}`);

test("folders come first, by name, with an open folder's entries under it", () => {
  assert.deepEqual(paths(sample()), ["docs", "src", "  src/lib", "  src/main.js", "README.md"]);
});

test("closing a folder closes the folders under it and forgets their entries", () => {
  const tree = sample();
  tree.setEntries("src/lib", [{ name: "a.js", dir: false }]);
  tree.open.add("src/lib");
  assert.deepEqual(tree.toggle("src"), { kind: "none" });
  assert.deepEqual(paths(tree), ["docs", "src", "README.md"]);
  assert.deepEqual(tree.toggle("src"), { kind: "load", path: "src" });
  assert.equal(tree.open.has("src/lib"), false);
});

test("an open folder gone from its parent's listing closes, with what was open under it", () => {
  const tree = sample();
  tree.setEntries("src/lib", [{ name: "deep", dir: true }]);
  tree.open.add("src/lib");
  tree.open.add("src/lib/deep");
  tree.setEntries("src", [{ name: "main.js", dir: false }, { name: "lib2", dir: true }]);
  assert.deepEqual([...tree.open], ["src"]);
  assert.deepEqual(paths(tree), ["docs", "src", "  src/lib2", "  src/main.js", "README.md"]);
});

test("a folder shows its first 500 entries and says it was cut", () => {
  const tree = new Tree();
  tree.setEntries("", Array.from({ length: 501 }, (_, i) => ({ name: `f${String(i).padStart(3, "0")}`, dir: false })));
  assert.equal(tree.rows().length, 500);
  assert.ok(tree.cut.has(""));
});

test("with nothing selected, a key selects the first row", () => {
  const tree = sample();
  assert.deepEqual(tree.key("down"), { kind: "none" });
  assert.equal(tree.selected, "docs");
});

test("Down and Up preview a file they land on, leave a folder alone and stop at the ends", () => {
  const tree = sample();
  tree.selected = "src/lib";
  assert.deepEqual(tree.key("down"), { kind: "preview", path: "src/main.js" });
  assert.deepEqual(tree.key("down"), { kind: "preview", path: "README.md" });
  assert.deepEqual(tree.key("down"), { kind: "none" });
  assert.equal(tree.selected, "README.md");
  tree.selected = "src/lib";
  assert.deepEqual(tree.key("up"), { kind: "none" });
  assert.equal(tree.selected, "src");
  tree.selected = "docs";
  assert.deepEqual(tree.key("up"), { kind: "none" });
  assert.equal(tree.selected, "docs");
});

test("Right opens a closed folder, then moves to its first entry", () => {
  const tree = sample();
  tree.selected = "docs";
  assert.deepEqual(tree.key("right"), { kind: "load", path: "docs" });
  tree.selected = "src";
  assert.deepEqual(tree.key("right"), { kind: "none" });
  assert.equal(tree.selected, "src/lib");
});

test("Left closes an open folder, else moves to the parent folder", () => {
  const tree = sample();
  tree.selected = "src/main.js";
  assert.deepEqual(tree.key("left"), { kind: "none" });
  assert.equal(tree.selected, "src");
  assert.deepEqual(tree.key("left"), { kind: "none" });
  assert.equal(tree.open.has("src"), false);
});

test("Enter opens a file and toggles a folder", () => {
  const tree = sample();
  tree.selected = "src/main.js";
  assert.deepEqual(tree.key("enter"), { kind: "open", path: "src/main.js" });
  tree.selected = "docs";
  assert.deepEqual(tree.key("enter"), { kind: "load", path: "docs" });
  assert.ok(tree.open.has("docs"));
});

const porcelain = (...entries) => entries.map((e) => `${e}\0`).join("");

test("git's codes become marks, and every folder above a marked file is changed", () => {
  const s = GitStatus.parse(porcelain("?? new.txt", "A  a/added.js", " M a/b/edited.js", " D gone.md", "UU a/both.js", "AA twice.js"), "/r");
  assert.deepEqual([...s.marks], [["/r/new.txt", "A"], ["/r/a/added.js", "A"], ["/r/a/b/edited.js", "M"], ["/r/gone.md", "D"], ["/r/a/both.js", "U"], ["/r/twice.js", "U"]]);
  assert.deepEqual([...s.changed].sort(), ["/r/a", "/r/a/b"]);
});

test("an ignored folder fades everything under it, an ignored file only itself", () => {
  const s = GitStatus.parse(porcelain("!! node_modules/", "!! a/.env"), "/r");
  assert.ok(s.isIgnored("/r/node_modules"));
  assert.ok(s.isIgnored("/r/node_modules/x/y.js"));
  assert.ok(s.isIgnored("/r/a/.env"));
  assert.equal(s.isIgnored("/r/a"), false);
  assert.equal(s.isIgnored("/r/node_modules2"), false);
  assert.equal(s.marks.size, 0);
});

test("the folder listing's NUL-separated kinds and names become entries", () => {
  assert.deepEqual(Tree.parseListing("d\0src\0f\0a b.md\0"), [{ name: "src", dir: true }, { name: "a b.md", dir: false }]);
  assert.deepEqual(Tree.parseListing(""), []);
});

test("a query is its words, with a line and a column at its end", () => {
  assert.deepEqual(parseQuery("Main JS"), { terms: ["main", "js"], line: null, column: null });
  assert.deepEqual(parseQuery("main.js:12"), { terms: ["main.js"], line: 12, column: null });
  assert.deepEqual(parseQuery("main.js:12:5"), { terms: ["main.js"], line: 12, column: 5 });
  assert.deepEqual(parseQuery("./src/main.js:"), { terms: ["src/main.js"], line: null, column: null });
});

const key = (key, held = {}) => ({ key, modifiers: { shift: false, control: false, alt: false, platform: false, function: false, ...held } });

test("plain Up and Down in the search field move the selected result one row", () => {
  assert.equal(resultStep(key("up")), -1);
  assert.equal(resultStep(key("down")), 1);
  assert.equal(resultStep({ ...key("down"), is_held: true }), 1);
});

test("an arrow with a modifier held is not a result move, so zone-nav and the field keep it", () => {
  for (const held of ["shift", "control", "alt", "platform", "function"]) {
    assert.equal(resultStep(key("down", { [held]: true })), null, held);
  }
  assert.equal(resultStep(key("left", { platform: true, alt: true })), null);
});

test("keys other than Up and Down do not move the selected result", () => {
  for (const k of ["left", "right", "enter", "escape", "j", "/", "space"]) assert.equal(resultStep(key(k)), null, k);
});

test("the listing from a subfolder lists the whole repository, without .git or excluded names", () => {
  const home = realpathSync(mkdtempSync(join(tmpdir(), "file-tree-")));
  try {
    const repo = join(home, "repo");
    for (const dir of ["src/deep", "node_modules/x", ".github", "unopened/inner"]) mkdirSync(join(repo, dir), { recursive: true });
    for (const file of ["src/deep/a.js", "node_modules/x/i.js", ".github/ci.yml", "unopened/inner/z.md", "ignored.log"]) writeFileSync(join(repo, file), "");
    writeFileSync(join(repo, ".gitignore"), "*.log\n");
    mkdirSync(join(home, ".config/nvim"), { recursive: true });
    writeFileSync(join(home, ".config/nvim/file-excludes"), "node_modules\n");
    execFileSync("git", ["init", "-q"], { cwd: repo });
    const cwd = join(repo, "src");
    const out = execFileSync("sh", ["-c", FileIndex.SCRIPT, "file-tree", "100"], { cwd, env: { HOME: home, PATH: process.env.PATH }, encoding: "utf8" });
    const index = FileIndex.read(out, cwd);
    assert.equal(index.root, repo);
    assert.deepEqual([...index.paths].sort(), [".github/ci.yml", ".gitignore", "ignored.log", "src/deep/a.js", "unopened/inner/z.md"]);
    assert.equal(index.cut, false);
    assert.equal(FileIndex.read(out, cwd, 2).cut, true);
  } finally {
    rmSync(home, { recursive: true });
  }
});

test("a file's own name beats a word in a folder, which beats letters in order", () => {
  const index = new FileIndex("/r", ["lib/tree/x.js", "src/tree.js", "a/t-r-e-e.md", "zzz.txt"], false);
  assert.deepEqual(index.rank(["tree"]), { rows: ["src/tree.js", "lib/tree/x.js", "a/t-r-e-e.md"], total: 3 });
});

test("every word must match, and the shorter path wins a tie", () => {
  const index = new FileIndex("/r", ["b/main.js", "a/b/main.js", "main.py"], false);
  assert.deepEqual(index.rank(["main", "js"]).rows, ["b/main.js", "a/b/main.js"]);
  assert.deepEqual(index.rank(["nothing"]), { rows: [], total: 0 });
  assert.deepEqual(index.rank([]), { rows: [], total: 0 });
});

const icons = new IconTheme({
  FILE: "file", FOLDER: "folder",
  NAMES: { "package.json": "nodejs", "workflows/ci.yml": "github-actions" },
  EXTS: { "d.ts": "typescript-def", ts: "typescript" },
  FOLDERS: { src: "folder-src", ".github": "folder-github" },
  OPEN: { "folder-github": "folder-github-open-special" },
});

test("a file's whole name wins, then its longest extension, then the default", () => {
  assert.equal(icons.fileIcon("Package.json", null), "mods/file-icons/nodejs.svg");
  assert.equal(icons.fileIcon("ci.yml", "workflows"), "mods/file-icons/github-actions.svg");
  assert.equal(icons.fileIcon("x.d.ts", null), "mods/file-icons/typescript-def.svg");
  assert.equal(icons.fileIcon("x.ts", null), "mods/file-icons/typescript.svg");
  assert.equal(icons.fileIcon("Makefile", null), "mods/file-icons/file.svg");
});

test("an open folder gets its open icon, named or with -open", () => {
  assert.equal(icons.folderIcon("src", null, false), "mods/file-icons/folder-src.svg");
  assert.equal(icons.folderIcon("src", null, true), "mods/file-icons/folder-src-open.svg");
  assert.equal(icons.folderIcon(".github", null, true), "mods/file-icons/folder-github-open-special.svg");
  assert.equal(icons.folderIcon("other", null, true), "mods/file-icons/folder-open.svg");
});
