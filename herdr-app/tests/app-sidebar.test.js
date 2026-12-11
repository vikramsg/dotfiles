// app-sidebar's commands, its per-tab decisions and widths (state.js), and the leaf command
// it runs (apps.js).

import { test } from "node:test";
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { chmodSync, mkdirSync, mkdtempSync, rmSync, unlinkSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { commitDiffCommand, diffCommand, previewCommand } from "../mods/app-sidebar/apps.js";
import { SidebarState, TabState, afterStart, parseCommand, planShow, recordOutcome } from "../mods/app-sidebar/state.js";

test("open takes a path alone, or after a line, or after a line and column", () => {
  assert.deepEqual(parseCommand("open:/a/b.js"), { verb: "open", target: { path: "/a/b.js", line: null, column: null } });
  assert.deepEqual(parseCommand("open:12:/a/b.js"), { verb: "open", target: { path: "/a/b.js", line: 12, column: null } });
  assert.deepEqual(parseCommand("open:12:7:/a/b.js"), { verb: "open", target: { path: "/a/b.js", line: 12, column: 7 } });
});

test("a path keeps its colons and leading digits after the first slash", () => {
  assert.deepEqual(parseCommand("open:3:/x/12:34/c:d.md").target, { path: "/x/12:34/c:d.md", line: 3, column: null });
  assert.deepEqual(parseCommand("preview:/x/1:2"), { verb: "preview", path: "/x/1:2" });
});

test("diff takes a path alone, or after a base branch; a path alone keeps its colons", () => {
  assert.deepEqual(parseCommand("diff:/r/a.js"), { verb: "diff", path: "/r/a.js", base: null });
  assert.deepEqual(parseCommand("diff:/r/x:y/a.js"), { verb: "diff", path: "/r/x:y/a.js", base: null });
  assert.deepEqual(parseCommand("diff:origin/main:/r/x:y/a.js"), { verb: "diff", path: "/r/x:y/a.js", base: "origin/main" });
});

test("commit takes a SHA-1 or SHA-256 hash, full or abbreviated, then a path that keeps its colons", () => {
  const sha256 = "Ab".repeat(32);
  assert.deepEqual(parseCommand("commit:0123abc:/r/x:y/a.js"), { verb: "commit", path: "/r/x:y/a.js", sha: "0123abc" });
  assert.deepEqual(parseCommand(`commit:${sha256}:/r/a.js`), { verb: "commit", path: "/r/a.js", sha: sha256 });
});

test("relative paths, unknown apps and verbs are refused", () => {
  for (const raw of ["commit:0123ab:/a", "commit:main:/a", "commit:0123abc:a.js", "commit:/a", `commit:${"a".repeat(65)}:/a`, "open:a/b.js", "open:12:a.js", "preview:a.md", "diff:a.js", "diff:main:a.js", "diff:", "diff::/a", "toggle:leaf", "toggle:", "go:left", "hide:nvim", "hide:", "close:/a"]) {
    assert.throws(() => parseCommand(raw), Error, raw);
  }
});

test("the other commands parse into their parts", () => {
  assert.deepEqual(parseCommand("toggle:reviewr"), { verb: "toggle", app: "reviewr" });
  assert.deepEqual(parseCommand("hide:preview"), { verb: "hide", what: "preview" });
  assert.deepEqual(parseCommand("hide"), { verb: "hide", what: "any" });
});

const tabShowing = (shown) => Object.assign(new TabState(), { shown });

test("Cmd+E on a preview on screen opens the previewed file in nvim", () => {
  const tab = tabShowing({ kind: "preview", path: "/r/a.md" });
  assert.deepEqual(tab.toggle("nvim", true), { kind: "handoff", target: { path: "/r/a.md", line: null, column: null } });
});

test("a preview not on screen, or another app's key, shows the app", () => {
  const tab = tabShowing({ kind: "preview", path: "/r/a.md" });
  assert.deepEqual(tab.toggle("nvim", false), { kind: "show", app: "nvim" });
  assert.deepEqual(tab.toggle("reviewr", true), { kind: "show", app: "reviewr" });
});

test("an app's key hides the app only while it is on screen", () => {
  const tab = tabShowing({ kind: "app", app: "nvim" });
  assert.deepEqual(tab.toggle("nvim", true), { kind: "hide" });
  assert.deepEqual(tab.toggle("nvim", false), { kind: "show", app: "nvim" });
  assert.deepEqual(tab.toggle("reviewr", true), { kind: "show", app: "reviewr" });
  assert.deepEqual(new TabState().toggle("nvim", false), { kind: "show", app: "nvim" });
});

const request = { id: "r1", tab: "t1", app: "reviewr", cwd: "/w", deadline: 1000 };

test("show takes a request with an id, a tab, an app, an absolute cwd and a deadline", () => {
  assert.deepEqual(parseCommand(`show:${JSON.stringify(request)}`), { verb: "show", request });
  for (const bad of [{ ...request, id: "" }, { ...request, tab: undefined }, { ...request, app: "leaf" }, { ...request, cwd: "w" }, { ...request, cwd: null }, { ...request, deadline: "soon" }]) {
    assert.throws(() => parseCommand(`show:${JSON.stringify(bad)}`), Error, JSON.stringify(bad));
  }
  assert.throws(() => parseCommand("show:{"), Error);
});

test("a show request for the focused tab starts the app unless its live terminal is already on screen", () => {
  assert.deepEqual(planShow(request, { current: "t1", shownApp: null, now: 0 }), { kind: "start" });
  assert.deepEqual(planShow(request, { current: "t1", shownApp: "nvim", now: 0 }), { kind: "start" });
  assert.deepEqual(planShow(request, { current: "t1", shownApp: "reviewr", now: 0 }), { kind: "shown" });
});

test("a show request for a tab that is not focused, or delivered after its deadline, does nothing", () => {
  assert.deepEqual(planShow(request, { current: "t2", shownApp: null, now: 0 }), { kind: "superseded" });
  assert.deepEqual(planShow(request, { current: null, shownApp: null, now: 0 }), { kind: "superseded" });
  assert.deepEqual(planShow(request, { current: "t1", shownApp: "reviewr", now: 1001 }), { kind: "superseded" });
});

test("after the start, a tab change or the deadline supersedes the request, even when the app was never listed", () => {
  assert.deepEqual(afterStart(request, { current: "t1", now: 1000, listed: true }), { kind: "display" });
  assert.deepEqual(afterStart(request, { current: "t1", now: 0, listed: false }), { kind: "unlisted" });
  assert.deepEqual(afterStart(request, { current: "t2", now: 0, listed: true }), { kind: "superseded" });
  assert.deepEqual(afterStart(request, { current: "t2", now: 0, listed: false }), { kind: "superseded" });
  assert.deepEqual(afterStart(request, { current: "t1", now: 1001, listed: false }), { kind: "superseded" });
});

test("recording an answer drops earlier answers whose deadline has passed, and keeps its own", () => {
  const old = { kind: "shown", deadline: 500 }, live = { kind: "superseded", deadline: 2000 };
  const results = recordOutcome({ old, live, junk: "x" }, request, { kind: "shown" }, 1500);
  assert.deepEqual(results, { live, r1: { kind: "shown", deadline: 1000 } });
  assert.deepEqual(recordOutcome(null, request, { kind: "failed", reason: "no" }, 0), { r1: { kind: "failed", reason: "no", deadline: 1000 } });
});

test("each tab keeps its own width, a new one the default, until the tab closes", () => {
  const state = new SidebarState();
  state.tab("a").ratio = 1.5;
  state.tab("b").ratio = 0.25;
  assert.equal(state.tab("a").ratio, 1.5);
  assert.equal(state.tab("c").ratio, SidebarState.DEFAULT_RATIO);
  state.prune(new Set(["b"]));
  assert.equal(state.tab("b").ratio, 0.25);
  assert.equal(state.tab("a").ratio, SidebarState.DEFAULT_RATIO);
});

test("leaf gets the path as one argument, quotes and spaces included, with KONSOLE_VERSION=1", () => {
  const bin = mkdtempSync(join(tmpdir(), "app-sidebar-"));
  try {
    writeFileSync(join(bin, "leaf"), '#!/bin/sh\nprintf "%s|%s|%s" "$#" "$KONSOLE_VERSION" "$1"\n');
    chmodSync(join(bin, "leaf"), 0o755);
    const path = "/r/it's a $file `x`.md";
    const out = execFileSync("zsh", ["-fc", previewCommand(path)], { env: { PATH: `${bin}:/usr/bin:/bin` }, encoding: "utf8" });
    assert.equal(out, `1|1|${path}`);
  } finally {
    rmSync(bin, { recursive: true });
  }
});

// A leaf that prints its arguments, and the patch file it was given, if any.
function fakeLeaf(bin) {
  writeFileSync(join(bin, "leaf"), '#!/bin/sh\nprintf "%s|" "$KONSOLE_VERSION" "$@"\n[ "$2" = --patch ] && cat "$3"\nexit 0\n');
  chmodSync(join(bin, "leaf"), 0o755);
}

test("leaf diff gets an existing path as one argument, after --base when there is a base", () => {
  const bin = mkdtempSync(join(tmpdir(), "app-sidebar-"));
  try {
    fakeLeaf(bin);
    const path = join(bin, "it's a $file.md");
    writeFileSync(path, "x");
    const run = (base) => execFileSync("zsh", ["-fc", diffCommand(path, base)], { env: { PATH: `${bin}:/usr/bin:/bin` }, encoding: "utf8" });
    assert.equal(run(null), `1|diff|--|${path}|`);
    assert.equal(run("feat/x"), `1|diff|--base|feat/x|--|${path}|`);
  } finally {
    rmSync(bin, { recursive: true });
  }
});

test("a deleted file's diff is git's patch against HEAD, or against the merge base with the base", () => {
  const dir = mkdtempSync(join(tmpdir(), "app-sidebar-"));
  const git = (...args) => execFileSync("git", ["-c", "user.email=a@b", "-c", "user.name=a", ...args], { cwd: join(dir, "repo"), encoding: "utf8" });
  try {
    mkdirSync(join(dir, "bin"));
    mkdirSync(join(dir, "repo/sub"), { recursive: true });
    fakeLeaf(join(dir, "bin"));
    git("init", "-q", "-b", "main");
    writeFileSync(join(dir, "repo/sub/gone.txt"), "old\n");
    git("add", ".");
    git("commit", "-qm", "one");
    git("checkout", "-qb", "feat");
    unlinkSync(join(dir, "repo/sub/gone.txt"));
    const path = join(dir, "repo/sub/gone.txt");
    const run = (base) => execFileSync("zsh", ["-fc", diffCommand(path, base)], { env: { PATH: `${dir}/bin:/usr/bin:/bin` }, encoding: "utf8" });
    for (const base of [null, "main"]) {
      const out = run(base);
      assert.ok(out.startsWith("1|diff|--patch|"), out);
      assert.match(out, /deleted file mode/);
      assert.match(out, /^-old$/m);
    }
  } finally {
    rmSync(dir, { recursive: true });
  }
});

test("a commit's diff is its own patch: a change, a file it deleted, a root commit's and a merge's first-parent side", () => {
  const dir = mkdtempSync(join(tmpdir(), "app-sidebar-"));
  const git = (...args) => execFileSync("git", ["-c", "user.email=a@b", "-c", "user.name=a", ...args], { cwd: join(dir, "repo"), encoding: "utf8" });
  try {
    mkdirSync(join(dir, "bin"));
    mkdirSync(join(dir, "repo/sub"), { recursive: true });
    fakeLeaf(join(dir, "bin"));
    git("init", "-q", "-b", "main");
    writeFileSync(join(dir, "repo/sub/a.txt"), "one\n");
    writeFileSync(join(dir, "repo/gone.txt"), "old\n");
    git("add", ".");
    git("commit", "-qm", "root");
    git("checkout", "-qb", "feat");
    writeFileSync(join(dir, "repo/b.txt"), "bee\n");
    git("add", ".");
    git("commit", "-qm", "feat");
    git("checkout", "-q", "main");
    writeFileSync(join(dir, "repo/sub/a.txt"), "two\n");
    git("rm", "-q", "gone.txt");
    git("commit", "-qam", "two");
    git("merge", "-q", "--no-edit", "feat");
    writeFileSync(join(dir, "repo/sub/a.txt"), "three\n"); // the working tree is not the commit
    const run = (rev, file) => execFileSync("zsh", ["-fc", commitDiffCommand(join(dir, "repo", file), git("rev-parse", rev).trim())], { env: { PATH: `${dir}/bin:/usr/bin:/bin` }, encoding: "utf8" });
    const changed = run("HEAD~1", "sub/a.txt");
    assert.ok(changed.startsWith("1|diff|--patch|"), changed);
    assert.match(changed, /^-one$/m);
    assert.match(changed, /^\+two$/m);
    assert.doesNotMatch(changed, /three/);
    assert.match(run("HEAD~1", "gone.txt"), /^-old$/m);
    assert.match(run("HEAD~2", "sub/a.txt"), /new file mode[\s\S]*^\+one$/m);
    const merge = run("HEAD", "b.txt");
    assert.match(merge, /^\+bee$/m);
    assert.doesNotMatch(merge, /^\+\+\+ b\/sub/m);
  } finally {
    rmSync(dir, { recursive: true });
  }
});
