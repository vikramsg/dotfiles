// app-sidebar's commands, its per-tab decisions and widths (state.js), and the leaf command
// it runs (apps.js).

import { test } from "node:test";
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { chmodSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { previewCommand } from "../mods/app-sidebar/apps.js";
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

test("relative paths, unknown apps, directions and verbs are refused", () => {
  for (const raw of ["open:a/b.js", "open:12:a.js", "preview:a.md", "toggle:leaf", "toggle:", "go:back", "hide:nvim", "close:/a"]) {
    assert.throws(() => parseCommand(raw), Error, raw);
  }
});

test("the other commands parse into their parts", () => {
  assert.deepEqual(parseCommand("toggle:reviewr"), { verb: "toggle", app: "reviewr" });
  assert.deepEqual(parseCommand("go:left"), { verb: "go", direction: "left" });
  assert.deepEqual(parseCommand("hide:preview"), { verb: "hide", what: "preview" });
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
