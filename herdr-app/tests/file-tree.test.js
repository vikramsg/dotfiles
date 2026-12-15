// file-tree's tree and its keys, git's marks (tree.js), the project search (search.js), the
// icon lookup (icons.js), the file actions (actions.js) and what keys do in each layer (panel.js).

import { test } from "node:test";
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { existsSync, lstatSync, mkdirSync, mkdtempSync, readFileSync, realpathSync, rmSync, symlinkSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { GitStatus, Tree } from "../mods/file-tree/tree.js";
import { FileIndex, parseQuery, resultStep } from "../mods/file-tree/search.js";
import { IconTheme } from "../mods/file-tree/icons.js";
import { CREATE, DELETE, RENAME, ROOT, addFolder, deleteMode, menuItems, parseAdd, parseRename } from "../mods/file-tree/actions.js";
import { confirmKey, focusOf, menuKey, treeKey } from "../mods/file-tree/panel.js";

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

test("the folder listing marks folders and links, a link to a folder opening as one", () => {
  const dir = mkdtempSync(join(tmpdir(), "file-tree-list-"));
  try {
    mkdirSync(join(dir, "src"));
    writeFileSync(join(dir, "a b.md"), "");
    symlinkSync("src", join(dir, "to-src"));
    symlinkSync("a b.md", join(dir, "to-file"));
    const out = execFileSync("sh", ["-c", Tree.LIST, "file-tree", dir], { encoding: "utf8" });
    const sorted = Tree.parseListing(out).sort((a, b) => a.name.localeCompare(b.name));
    assert.deepEqual(sorted, [
      { name: "a b.md", dir: false, link: false }, { name: "src", dir: true, link: false },
      { name: "to-file", dir: false, link: true }, { name: "to-src", dir: true, link: true },
    ]);
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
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

test("l opens a folder and opens a file in nvim", () => {
  const tree = sample();
  tree.selected = "docs";
  assert.deepEqual(tree.key("l"), { kind: "load", path: "docs" });
  tree.selected = "src/main.js";
  assert.deepEqual(tree.key("l"), { kind: "open", path: "src/main.js" });
});

test("revealing a new entry opens the folders above it and selects it", () => {
  const tree = sample();
  tree.reveal("docs/a/b.md");
  assert.deepEqual([...tree.open], ["src", "docs", "docs/a"]);
  assert.equal(tree.selected, "docs/a/b.md");
});

test("a renamed folder keeps what was open and selected under it", () => {
  const tree = sample();
  tree.setEntries("src/lib", [{ name: "a.js", dir: false }]);
  tree.open.add("src/lib");
  tree.selected = "src/lib/a.js";
  tree.rename("src", "app");
  assert.deepEqual([...tree.open], ["app", "app/lib"]);
  assert.equal(tree.selected, "app/lib/a.js");
  assert.ok(tree.entries.has("app/lib"));
});

test("a deleted entry closes what was open under it and moves the selection to the row before", () => {
  const tree = sample();
  tree.setEntries("src/lib", [{ name: "a.js", dir: false }]);
  tree.open.add("src/lib");
  tree.selected = "src/lib/a.js";
  tree.remove("src/lib");
  assert.equal(tree.selected, "src");
  assert.deepEqual([...tree.open], ["src"]);
  tree.selected = "docs";
  tree.remove("docs");
  assert.equal(tree.selected, "src");
});

test("a new entry goes inside a folder, beside a file, or at the top", () => {
  assert.equal(addFolder({ kind: "row", path: "src/lib", dir: true, link: false }), "src/lib");
  assert.equal(addFolder({ kind: "row", path: "src/main.js", dir: false, link: false }), "src");
  assert.equal(addFolder({ kind: "row", path: "README.md", dir: false, link: false }), "");
  assert.equal(addFolder(ROOT), "");
});

test("the add prompt makes a folder with a trailing / or from New Folder, and missing folders on the way", () => {
  assert.deepEqual(parseAdd("src/lib/", false), { ok: true, path: "src/lib", dir: true });
  assert.deepEqual(parseAdd("src/lib/index.ts", false), { ok: true, path: "src/lib/index.ts", dir: false });
  assert.deepEqual(parseAdd("lib", true), { ok: true, path: "lib", dir: true });
  for (const bad of ["", "  ", "/etc/x", "a//b", "../x", "a/./b", "/"]) assert.equal(parseAdd(bad, false).ok, false, bad);
});

test("a rename is a new name in the same folder", () => {
  assert.deepEqual(parseRename("b.ts", "a.ts"), { ok: true, name: "b.ts" });
  for (const bad of ["", "a.ts", "x/b.ts", "..", "."]) assert.equal(parseRename(bad, "a.ts").ok, false, bad);
});

test("the top folder's menu has no Rename or Delete", () => {
  assert.deepEqual(menuItems(ROOT).map((i) => i.id), ["add", "folder", "copy"]);
  assert.deepEqual(menuItems({ kind: "row", path: "a", dir: false, link: false }).map((i) => i.id), ["add", "folder", "rename", "delete", "copy"]);
});

// Runs an actions.js script with real sh; whether it worked.
const run = (script, ...args) => {
  try {
    execFileSync("sh", ["-c", script, "file-tree", ...args], { stdio: "pipe" });
    return true;
  } catch {
    return false;
  }
};

test("the scripts create, rename and delete without replacing anything, a link as itself", () => {
  const dir = mkdtempSync(join(tmpdir(), "file-tree-act-"));
  try {
    assert.ok(run(CREATE, "f", join(dir, "a/b/c.ts")));
    assert.ok(run(CREATE, "d", join(dir, "a/d")));
    writeFileSync(join(dir, "a/b/c.ts"), "kept");
    assert.ok(!run(CREATE, "f", join(dir, "a/b/c.ts")));
    assert.ok(!run(CREATE, "d", join(dir, "a/b/c.ts")));
    assert.equal(readFileSync(join(dir, "a/b/c.ts"), "utf8"), "kept");
    writeFileSync(join(dir, "a/other.ts"), "other");
    assert.ok(!run(RENAME, join(dir, "a/other.ts"), join(dir, "a/b/c.ts")));
    assert.ok(!run(RENAME, join(dir, "a/other.ts"), join(dir, "a/d")));
    assert.equal(readFileSync(join(dir, "a/b/c.ts"), "utf8"), "kept");
    assert.ok(existsSync(join(dir, "a/other.ts")) && !existsSync(join(dir, "a/d/other.ts")));
    assert.ok(run(RENAME, join(dir, "a/other.ts"), join(dir, "a/renamed.ts")));
    assert.equal(readFileSync(join(dir, "a/renamed.ts"), "utf8"), "other");
    symlinkSync("b", join(dir, "a/to-b"));
    assert.ok(run(DELETE, "entry", join(dir, "a/to-b")));
    assert.ok(existsSync(join(dir, "a/b/c.ts")));
    assert.throws(() => lstatSync(join(dir, "a/to-b")));
    assert.ok(run(DELETE, "tree", join(dir, "a/b")));
    assert.ok(!existsSync(join(dir, "a/b")));
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

test("a delete confirmed for a file or link never removes a folder that took its place", () => {
  assert.equal(deleteMode({ kind: "row", path: "l", dir: true, link: true }), "entry");
  assert.equal(deleteMode({ kind: "row", path: "d", dir: true, link: false }), "tree");
  const dir = mkdtempSync(join(tmpdir(), "file-tree-del-"));
  try {
    mkdirSync(join(dir, "was-link"));
    writeFileSync(join(dir, "was-link/kept.ts"), "");
    assert.ok(!run(DELETE, "entry", join(dir, "was-link")));
    assert.ok(existsSync(join(dir, "was-link/kept.ts")));
    writeFileSync(join(dir, "was-folder"), "");
    assert.ok(!run(DELETE, "tree", join(dir, "was-folder")));
    assert.ok(existsSync(join(dir, "was-folder")));
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
});

const press = (k, extra = {}) => ({ key: k, key_char: k.length === 1 ? k : undefined, modifiers: {}, ...extra });

test("tree keys: vim letters move, letters pick actions, Shift+F10 opens the menu", () => {
  assert.deepEqual(treeKey(press("j")), { kind: "tree", key: "down" });
  assert.deepEqual(treeKey(press("h")), { kind: "tree", key: "left" });
  assert.deepEqual(treeKey(press("l")), { kind: "tree", key: "l" });
  assert.deepEqual(treeKey(press("d")), { kind: "act", action: "delete" });
  assert.deepEqual(treeKey(press("f10", { modifiers: { shift: true, function: true } })), { kind: "menu" });
  assert.equal(treeKey(press("left", { modifiers: { platform: true, alt: true } })), null);
});

test("the menu's letters act on its own target, and Enter on the highlighted item", () => {
  const menu = { kind: "menu", target: ROOT, at: 1 };
  assert.deepEqual(menuKey(press("enter"), menu), { kind: "run", item: "folder" });
  assert.deepEqual(menuKey(press("y"), menu), { kind: "run", item: "copy" });
  assert.deepEqual(menuKey(press("d"), menu), { kind: "none" }); // the top folder has no Delete
  assert.deepEqual(menuKey(press("escape"), menu), { kind: "close" });
});

test("only y confirms a delete; Enter does nothing", () => {
  assert.deepEqual(confirmKey(press("y")), { kind: "delete" });
  assert.deepEqual(confirmKey(press("enter")), { kind: "none" });
  assert.deepEqual(confirmKey(press("escape")), { kind: "close" });
});

test("closing a layer gives the keyboard back to what is under it", () => {
  const prompt = { kind: "prompt" };
  assert.equal(focusOf({ mode: "search", layer: null, help: { row: 0 } }), "root");
  assert.equal(focusOf({ mode: "search", layer: null, help: null }), "search");
  assert.equal(focusOf({ mode: "tree", layer: prompt, help: null }), "name");
  assert.equal(focusOf({ mode: "tree", layer: { kind: "menu" }, help: null }), "root");
});
