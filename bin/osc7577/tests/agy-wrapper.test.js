import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { EventEmitter } from "node:events";
import { spawn, spawnSync } from "node:child_process";
import { runAgy } from "../plugins/agy/wrapper.js";
import { temporary, TestProcess, decode } from "./fixtures.js";

function wrapperDir() { return path.join(import.meta.dirname, "../plugins/agy/bin"); }

function shellFixture(t) {
  const directory = temporary(t);
  fs.writeFileSync(path.join(directory, "agy"), `#!/bin/sh
printf '%s\\n' "\${OSC7577_TOKEN-unset}" "\${AGY_OSC7577_STATE-unset}" "$@"
`, { mode: 0o755 });
  fs.writeFileSync(path.join(directory, "node"), '#!/bin/sh\nprintf "%s\\n" "NODE" "$@"\nexit 73\n', { mode: 0o755 });
  return directory;
}

function shellRun(t, args, env = {}, folders) {
  const real = shellFixture(t);
  return spawnSync("agy", args, {
    env: { PATH: [...(folders ?? [wrapperDir()]), real, "/usr/bin", "/bin"].join(":"), ...env },
    encoding: "utf8",
  });
}

test("no-token, headless, help/version and standalone launches exec without Node", (t) => {
  const without = shellRun(t, ["--settings", "temporary"], { AGY_OSC7577_STATE: "/inherited" });
  assert.equal(without.status, 0);
  assert.equal(without.stdout, "unset\nunset\n--settings\ntemporary\n");
  for (const args of [
    ["-p", "text"], ["--p", "text"], ["-p=text"], ["--print", "text"], ["--print=text"], ["--prompt", "text"], ["--prompt=text"],
    ["-print", "text"], ["-print=text"], ["-prompt", "text"], ["-prompt=text"],
    ["--help"], ["-h"], ["--version"], ["-v"],
    ...["models", "usage", "acp", "mcp", "plugin", "plugins", "conversations", "update", "help",
      "agents", "agent", "changelog", "install", "mic-serve", "remote-control"].map((name) => [name]),
  ]) {
    const result = shellRun(t, args, { OSC7577_TOKEN: "k".repeat(32) });
    assert.equal(result.status, 0, args.join(" "));
    assert.equal(result.stdout, `unset\nunset\n${args.join("\n")}\n`);
  }
});

test("settings and option values that look like headless commands still enter Node", (t) => {
  for (const args of [
    ["--settings", "temporary"], ["--settings", "models"], ["--settings", "--print"],
    ["--model", "models"], ["-i", "--prompt"], ["--", "models"], ["--settings=temporary", "--sandbox"],
    ["-settings", "models"], ["-model", "--print"], ["-prompt-interactive", "models"],
    ["-project=example"], ["-sandbox"], ["-ptext"],
  ]) {
    const result = shellRun(t, args, { OSC7577_TOKEN: "k".repeat(32) });
    assert.equal(result.status, 73, args.join(" "));
    const [marker, script, real, ...forwarded] = result.stdout.trimEnd().split("\n");
    assert.equal(marker, "NODE");
    assert.equal(fs.realpathSync(script), path.resolve(wrapperDir(), "../wrapper.js"));
    assert.equal(path.basename(real), "agy");
    assert.deepEqual(forwarded, args);
  }
});

test("real lookup skips wrapper symlinks and fails 127 when none exists", (t) => {
  const directory = temporary(t);
  fs.symlinkSync(path.join(wrapperDir(), "agy"), path.join(directory, "agy"));
  const result = shellRun(t, ["models"], {}, [wrapperDir(), directory]);
  assert.equal(result.status, 0);
  const missing = spawnSync("agy", [], { env: { PATH: wrapperDir() }, encoding: "utf8" });
  assert.equal(missing.status, 127);
});

test("interactive launches resolve the Node entry point through installed symlink chains", (t) => {
  const directory = temporary(t);
  fs.symlinkSync(path.join(wrapperDir(), "agy"), path.join(directory, "intermediate"));
  fs.symlinkSync("intermediate", path.join(directory, "agy"));
  const result = shellRun(t, ["--settings", "temporary"], { OSC7577_TOKEN: "k".repeat(32) }, [directory, wrapperDir()]);
  assert.equal(result.status, 73);
  const [, script] = result.stdout.trimEnd().split("\n");
  assert.equal(fs.realpathSync(script), path.resolve(wrapperDir(), "../wrapper.js"));
});

function runningFixture(t, options = {}) {
  const directory = temporary(t);
  const owner = new TestProcess();
  const child = new EventEmitter();
  child.signals = [];
  child.kill = (signal) => { child.signals.push(signal); };
  const reports = [];
  let stateFile;
  let watcherRead;
  let closed = 0;
  const env = { OSC7577_TOKEN: "k".repeat(32), PATH: "/usr/bin:/bin", AGY_OSC7577_STATE: "/inherited" };
  const completed = runAgy({
    real: "/real/agy", args: options.args ?? ["--settings", "/temporary", "--model", "x"],
    cwd: directory, env, owner, temporaryDirectory: directory,
    openTTY: options.openTTY ?? (() => ({
      write: (report) => {
        reports.push(decode(report, "k".repeat(32)));
        watcherRead?.();
      },
      close: () => { closed++; },
    })),
    spawnChild: (real, args, settings) => {
      assert.equal(real, "/real/agy");
      assert.equal(settings.stdio, "inherit");
      assert.equal(settings.detached, undefined);
      assert.equal(settings.env.OSC7577_TOKEN, undefined);
      assert.equal(settings.cwd, directory);
      assert.deepEqual(args, options.args ?? ["--settings", "/temporary", "--model", "x"]);
      stateFile = settings.env.AGY_OSC7577_STATE;
      assert.equal(fs.statSync(stateFile).mode & 0o777, 0o600);
      assert.equal(fs.statSync(path.dirname(stateFile)).mode & 0o777, 0o700);
      options.onSpawn?.(settings);
      return child;
    },
  });
  t.after(() => child.emit("exit", 1, null));
  return {
    owner, child, reports, completed, env,
    get stateFile() { return stateFile; },
    get closed() { return closed; },
    update(value) {
      const temporaryFile = `${stateFile}.next`;
      fs.writeFileSync(temporaryFile, value, { mode: 0o600 });
      fs.renameSync(temporaryFile, stateFile);
    },
    reported() {
      return new Promise((resolve) => { watcherRead = resolve; });
    },
  };
}

test("private per-process state and token isolation extend to an agent-like grandchild", async (t) => {
  let grandchild;
  const fixture = runningFixture(t, {
    onSpawn: (settings) => {
      grandchild = spawnSync(process.execPath, ["-e", "console.log(process.env.OSC7577_TOKEN ?? 'unset')"],
        { env: settings.env, encoding: "utf8" });
    },
  });
  const second = runningFixture(t);
  assert.notEqual(fixture.stateFile, second.stateFile);
  assert.equal(fixture.env.OSC7577_TOKEN, undefined);
  assert.equal(fixture.env.AGY_OSC7577_STATE, undefined);
  assert.equal(grandchild.stdout, "unset\n");
  assert.equal(fs.readFileSync(fixture.stateFile, "utf8"), "");
  fixture.child.emit("exit", 1, null);
  second.child.emit("exit", 1, null);
  await Promise.all([fixture.completed, second.completed]);
  assert.equal(fs.existsSync(path.dirname(fixture.stateFile)), false);
});

test("atomic renames report conversation switches/cwd, deduplicate and clear home", async (t) => {
  const fixture = runningFixture(t);
  let reported = fixture.reported();
  fixture.update(JSON.stringify({ conversation_id: "first", cwd: "/w" }));
  await reported;
  assert.deepEqual(fixture.reports[0].argv, ["agy", "--model", "x", "--conversation", "first"]);
  fixture.update(JSON.stringify({ conversation_id: "first", cwd: "/w" }));
  // SIGCONT reads synchronously and forces refresh, without relying on a timer.
  fixture.owner.emit("SIGCONT");
  assert.equal(fixture.reports.length, 2);
  reported = fixture.reported();
  fixture.update(JSON.stringify({ conversation_id: "second", cwd: "/other" }));
  await reported;
  assert.equal(fixture.reports.at(-1).cwd, "/other");
  assert.equal(fixture.reports.at(-1).argv.at(-1), "second");
  reported = fixture.reported();
  fixture.update(JSON.stringify({ conversation_id: "", cwd: "/other" }));
  await reported;
  assert.equal(fixture.reports.at(-1).clear, "1");
  fixture.child.emit("exit", 0, null);
  await fixture.completed;
  assert.equal(fixture.closed, 1);
  assert.equal(fs.existsSync(fixture.stateFile), false);
});

test("malformed updates preserve prior commands; SIGCONT rereads the latest state", async (t) => {
  const fixture = runningFixture(t);
  fixture.update(JSON.stringify({ conversation_id: "c", cwd: "/w" }));
  fixture.owner.emit("SIGCONT");
  const count = fixture.reports.length;
  fixture.update("bad json");
  fixture.owner.emit("SIGCONT");
  assert.equal(fixture.reports.length, count + 1);
  assert.equal(fixture.reports.at(-1).argv.at(-1), "c");
  fixture.child.emit("exit", 1, null);
  await fixture.completed;
  assert.equal(fixture.reports.some((report) => report.clear), false);
});

test("clean completion clears and non-zero or signal completion preserves", async (t) => {
  for (const outcome of [{ code: 0, signal: null }, { code: 7, signal: null }, { code: null, signal: "SIGKILL" }]) {
    const fixture = runningFixture(t);
    fixture.update(JSON.stringify({ conversation_id: "c", cwd: "/w" }));
    fixture.owner.emit("SIGCONT");
    fixture.child.emit("exit", outcome.code, outcome.signal);
    assert.deepEqual(await fixture.completed, outcome);
    assert.equal(fixture.reports.at(-1).clear === "1", outcome.code === 0);
    assert.equal(fixture.closed, 1);
    assert.equal(fixture.owner.listenerCount("SIGTERM"), 0);
  }
});

test("HUP/TERM forward to child and preserve even if it then exits zero; Ctrl-C is not forwarded twice", async (t) => {
  for (const signal of ["SIGHUP", "SIGTERM"]) {
    const fixture = runningFixture(t);
    fixture.update(JSON.stringify({ conversation_id: "c", cwd: "/w" }));
    fixture.owner.emit("SIGCONT");
    fixture.owner.emit("SIGINT");
    assert.deepEqual(fixture.child.signals, []);
    fixture.owner.emit(signal);
    assert.deepEqual(fixture.child.signals, [signal]);
    assert.deepEqual(fixture.owner.killed, []);
    fixture.child.emit("exit", 0, null);
    await fixture.completed;
    assert.equal(fixture.reports.some((report) => report.clear), false);
  }
});

test("setup and spawn failures release transient state, tty and process handlers", async (t) => {
  const directory = temporary(t);
  await assert.rejects(runAgy({
    real: "/real/agy", args: [], cwd: directory, env: { OSC7577_TOKEN: "k".repeat(32) },
    owner: new TestProcess(), temporaryDirectory: directory,
    openTTY: () => { throw new Error("tty gone"); },
  }), /tty gone/);
  assert.deepEqual(fs.readdirSync(directory), []);
  let closed = 0;
  await assert.rejects(runAgy({
    real: "/real/agy", args: [], cwd: directory, env: { OSC7577_TOKEN: "k".repeat(32) },
    owner: new TestProcess(), temporaryDirectory: directory,
    openTTY: () => ({ write: () => {}, close: () => { closed++; } }),
    spawnChild: () => { throw new Error("spawn threw"); },
  }), /spawn threw/);
  assert.equal(closed, 1);
  assert.deepEqual(fs.readdirSync(directory), []);
  const fixture = runningFixture(t);
  fixture.child.emit("error", new Error("spawn failed"));
  await assert.rejects(fixture.completed, /spawn failed/);
  assert.equal(fixture.closed, 1);
  assert.equal(fs.existsSync(fixture.stateFile), false);
});

test("an actual child receives original argv and publishes a final state on nonzero completion", async (t) => {
  const directory = temporary(t);
  const script = path.join(directory, "child.cjs");
  fs.writeFileSync(script, `
const fs = require("node:fs");
const assert = require("node:assert/strict");
assert.equal(process.env.OSC7577_TOKEN, undefined);
assert.deepEqual(process.argv.slice(2), ["--settings", "temporary", "--sandbox"]);
fs.writeFileSync(process.env.AGY_OSC7577_STATE, JSON.stringify({conversation_id:"actual",cwd:process.cwd()}));
process.exitCode = 7;
`);
  const reports = [];
  const outcome = await runAgy({
    real: process.execPath, args: [script, "--settings", "temporary", "--sandbox"], cwd: directory,
    env: { OSC7577_TOKEN: "k".repeat(32) }, owner: new TestProcess(), temporaryDirectory: directory,
    openTTY: () => ({ write: (report) => reports.push(decode(report, "k".repeat(32))), close: () => {} }),
    spawnChild: spawn,
  });
  assert.equal(outcome.code, 7);
  assert.equal(reports.at(-1).argv.at(-1), "actual");
  assert.equal(reports.at(-1).clear, undefined);
  assert.deepEqual(fs.readdirSync(directory), ["child.cjs"]);
});
