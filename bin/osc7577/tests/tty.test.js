import { test } from "node:test";
import assert from "node:assert/strict";
import { Reporter } from "../core/tty.js";
import { ProgramResume, ResumeCommand } from "../core/protocol.js";
import { TestProcess, decode } from "./fixtures.js";

function fixture(beforeWrite) {
  const reports = [];
  let seconds = 1;
  const reporter = new Reporter(new ProgramResume("k".repeat(32), 4242),
    (report) => reports.push(decode(report, "k".repeat(32))), () => seconds++, beforeWrite);
  return { reporter, reports };
}

test("deduplicates keys but replaces changed argv/cwd and clears home", async () => {
  const { reporter, reports } = fixture();
  await reporter.show(new ResumeCommand(["agy"], "/w"));
  await reporter.show(new ResumeCommand(["agy"], "/w"));
  await reporter.show(new ResumeCommand(["agy"], "/other"));
  await reporter.show(new ResumeCommand(["agy", "--model", "x"], "/other"));
  await reporter.show(null);
  await reporter.show(null);
  assert.equal(reports.length, 4);
  assert.equal(reports.at(-1).clear, "1");
});

test("deferred frame writes only the newest command, including superseded detach", async () => {
  let ready;
  let calls = 0;
  const { reporter, reports } = fixture(() => {
    calls++;
    return new Promise((resolve) => { ready = resolve; });
  });
  const pending = reporter.show(new ResumeCommand(["opencode", "--session", "a"], "/w"));
  reporter.show(new ResumeCommand(["opencode", "--session", "b"], "/w"));
  reporter.detach();
  reporter.show(new ResumeCommand(["opencode", "--session", "c"], "/w"));
  assert.equal(reports.length, 0);
  ready();
  await pending;
  assert.equal(calls, 1);
  assert.equal(reports.length, 1);
  assert.equal(reports[0].argv.at(-1), "c");
});

test("a command or clear queued while a successful flush settles is drained", async () => {
  for (const next of [new ResumeCommand(["opencode", "--session", "b"], "/w"), null]) {
    const { reporter, reports } = fixture(() => Promise.resolve());
    const pending = reporter.show(new ResumeCommand(["opencode", "--session", "a"], "/w"));
    queueMicrotask(() => reporter.show(next));
    await pending;
    if (next) assert.equal(reports.at(-1).argv.at(-1), "b");
    else assert.equal(reports.at(-1).clear, "1");
    assert.equal(reporter.pending, null);
  }
});

test("SIGCONT refreshes command or clear with a fresh timestamp", async () => {
  const { reporter, reports } = fixture();
  const owner = new TestProcess();
  const disarm = reporter.arm(owner);
  await reporter.show(new ResumeCommand(["agy"], "/w"));
  owner.emit("SIGCONT");
  await reporter.show(null);
  owner.emit("SIGCONT");
  assert.deepEqual(reports.map((report) => report.time), ["1", "2", "3", "4"]);
  disarm();
  assert.equal(owner.listenerCount("SIGCONT"), 0);
});

test("exit 0 clears synchronously even while an idle hook is pending", async () => {
  let ready;
  const { reporter, reports } = fixture(() => new Promise((resolve) => { ready = resolve; }));
  const owner = new TestProcess();
  reporter.arm(owner);
  const pending = reporter.show(new ResumeCommand(["opencode"], "/w"));
  owner.emit("exit", 0);
  assert.equal(reports[0].clear, "1");
  ready();
  await pending;
  assert.equal(reports.length, 1);
});

test("plugin disable clears a previously reported command", async () => {
  const { reporter, reports } = fixture();
  await reporter.show(new ResumeCommand(["opencode"], "/w"));
  await reporter.detach();
  assert.equal(reports.at(-1).clear, "1");
});

test("termination and crashes preserve records, including pending clears", async () => {
  for (const event of ["SIGHUP", "SIGTERM", "exit"]) {
    let ready;
    const { reporter, reports } = fixture();
    const owner = new TestProcess();
    owner.on("SIGHUP", () => {});
    owner.on("SIGTERM", () => {});
    reporter.arm(owner);
    await reporter.show(new ResumeCommand(["opencode"], "/w"));
    reporter.beforeWrite = () => new Promise((resolve) => { ready = resolve; });
    const pending = reporter.detach();
    owner.emit(event, 1);
    owner.emit("exit", 0);
    ready();
    await pending;
    assert.equal(reports.length, 1, event);
  }
});

test("lone signal listeners restore default termination, external owners remain in charge", () => {
  const { reporter } = fixture();
  const owner = new TestProcess();
  reporter.arm(owner);
  owner.emit("SIGTERM");
  assert.deepEqual(owner.killed, [[4242, "SIGTERM"]]);
  const second = new TestProcess();
  second.on("SIGHUP", () => {});
  fixture().reporter.arm(second);
  second.emit("SIGHUP");
  assert.deepEqual(second.killed, []);
});

test("write and idle failures do not advance sent state and can refresh later", async () => {
  const reports = [];
  let failing = true;
  const reporter = new Reporter(new ProgramResume("k".repeat(32), 4242), (report) => {
    if (failing) throw new Error("tty gone");
    reports.push(report);
  }, () => 1, () => Promise.reject(new Error("renderer gone")));
  await reporter.show(new ResumeCommand(["agy"], "/w"));
  assert.equal(reports.length, 0);
  assert.equal(reporter.sent, undefined);
  reporter.beforeWrite = undefined;
  await reporter.refresh();
  assert.equal(reporter.sent, undefined);
  failing = false;
  await reporter.refresh();
  assert.equal(reports.length, 1);
});
