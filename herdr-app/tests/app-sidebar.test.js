// app-sidebar's commands, its per-tab decisions and widths (state.js), and the leaf and nvim
// commands it runs (apps.js).

import { test } from "node:test";
import assert from "node:assert/strict";
import { execFileSync, spawn } from "node:child_process";
import { chmodSync, existsSync, mkdirSync, mkdtempSync, realpathSync, rmSync, unlinkSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { setTimeout as sleep } from "node:timers/promises";
import { OPEN_WAITING, commitDiffCommand, diffCommand, openCommand, previewCommand } from "../mods/app-sidebar/apps.js";
import { SidebarState, TabState, parseCommand } from "../mods/app-sidebar/state.js";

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

const nvim = (() => {
  try {
    return execFileSync("zsh", ["-lc", "whence -p nvim"], { encoding: "utf8" }).trim() || null;
  } catch {
    return null;
  }
})();

const FILE = "it's a $file.txt";

// A disposable nvim listening on a socket under a short /tmp path (macOS caps socket paths at
// 104 bytes), with a three-line FILE to open. `send(keys)` types into it; `read()` gives its
// mode, current file, cursor and current line.
async function withNvim(body) {
  const dir = realpathSync(mkdtempSync("/tmp/app-sidebar-"));
  const socket = join(dir, "s");
  const server = spawn(nvim, ["--clean", "--headless", "--listen", socket], { stdio: "ignore" });
  const client = (lua, ...args) =>
    execFileSync(nvim, ["--clean", "--headless", "-l", "-", socket, ...args], { input: `local ch = vim.fn.sockconnect("pipe", arg[1], { rpc = true })\n${lua}`, encoding: "utf8", timeout: 5000 });
  try {
    writeFileSync(join(dir, FILE), "one\ntwo\nthree\n");
    for (let i = 0; i < 100 && !existsSync(socket); i++) await sleep(20);
    await body({
      dir,
      socket,
      send: (keys) => client('vim.rpcrequest(ch, "nvim_input", arg[2])', keys),
      read: () =>
        JSON.parse(client('io.write(vim.json.encode({ mode = vim.rpcrequest(ch, "nvim_get_mode").mode, file = vim.rpcrequest(ch, "nvim_buf_get_name", 0), cursor = vim.rpcrequest(ch, "nvim_win_get_cursor", 0), line = vim.rpcrequest(ch, "nvim_get_current_line") }))')),
    });
  } finally {
    server.kill();
    rmSync(dir, { recursive: true });
  }
}

const open = (socket, target) => execFileSync("zsh", ["-fc", openCommand(socket, target)], { env: { PATH: `${dirname(nvim)}:/usr/bin:/bin` }, encoding: "utf8", timeout: 5000 });

test("a file opens, at its clamped line and column, in an nvim waiting on a half-typed command", { skip: !nvim && "nvim is not on PATH" }, async () => {
  for (const keys of ["g", "<C-w>", "3", "di", "vg"]) {
    await withNvim(async ({ dir, socket, send, read }) => {
      send(keys);
      open(socket, { path: join(dir, FILE), line: 9, column: 3 });
      assert.deepEqual(read(), { mode: "n", file: join(dir, FILE), cursor: [3, 2], line: "three" }, keys);
    });
  }
});

test("a file opens in an nvim in insert mode, which stays in insert mode", { skip: !nvim && "nvim is not on PATH" }, async () => {
  await withNvim(async ({ dir, socket, send, read }) => {
    send("i");
    open(socket, { path: join(dir, FILE), line: null, column: null });
    assert.deepEqual(read(), { mode: "i", file: join(dir, FILE), cursor: [1, 0], line: "one" });
  });
});

test("an nvim waiting for a key it would type into the buffer is left alone, and opening fails", { skip: !nvim && "nvim is not on PATH" }, async () => {
  for (const keys of ["i<C-v>", "R<C-v>"]) {
    await withNvim(async ({ dir, socket, send, read }) => {
      send(keys);
      assert.throws(() => open(socket, { path: join(dir, FILE), line: null, column: null }), (e) => e.status === OPEN_WAITING, keys);
      // The key it waited for is the next one typed.
      send("a");
      assert.deepEqual(read(), { mode: keys[0], file: "", cursor: [1, 1], line: "a" }, keys);
    });
  }
});

test("opening fails while no nvim listens on the socket", { skip: !nvim && "nvim is not on PATH" }, () => {
  const dir = mkdtempSync("/tmp/app-sidebar-");
  try {
    assert.throws(() => open(join(dir, "s"), { path: "/a", line: null, column: null }), (e) => e.status !== 0 && e.signal === null);
  } finally {
    rmSync(dir, { recursive: true });
  }
});
