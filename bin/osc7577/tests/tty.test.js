import { test } from "node:test";
import assert from "node:assert/strict";
import { Reporter } from "../core/tty.js";
import { ProgramResume, ResumeCommand } from "../core/protocol.js";
import { TestProcess, decode } from "./fixtures.js";

function fixture() {
  const reports = [];
  let seconds = 1;
  const reporter = new Reporter(new ProgramResume("k".repeat(32), 4242),
    (report) => reports.push(decode(report, "k".repeat(32))), () => seconds++);
  return { reporter, reports };
}

test("deduplicates keys but replaces changed argv/cwd and clears", () => {
  const { reporter, reports } = fixture();
  reporter.show(new ResumeCommand(["agy"], "/w"));
  reporter.show(new ResumeCommand(["agy"], "/w"));
  reporter.show(new ResumeCommand(["agy"], "/other"));
  reporter.show(new ResumeCommand(["agy", "--model", "x"], "/other"));
  reporter.show(null);
  reporter.show(null);
  assert.equal(reports.length, 4);
  assert.equal(reports.at(-1).clear, "1");
});

test("SIGCONT refreshes command or clear with a fresh timestamp", () => {
  const { reporter, reports } = fixture();
  const owner = new TestProcess();
  const disarm = reporter.arm(owner);
  reporter.show(new ResumeCommand(["agy"], "/w"));
  owner.emit("SIGCONT");
  reporter.show(null);
  owner.emit("SIGCONT");
  assert.deepEqual(reports.map((report) => report.time), ["1", "2", "3", "4"]);
  disarm();
  assert.equal(owner.listenerCount("SIGCONT"), 0);
});

test("exit 0 clears a reported command synchronously", () => {
  const { reporter, reports } = fixture();
  const owner = new TestProcess();
  reporter.arm(owner);
  reporter.show(new ResumeCommand(["agy"], "/w"));
  owner.emit("exit", 0);
  assert.equal(reports.at(-1).clear, "1");
  reporter.show(new ResumeCommand(["agy"], "/other"));
  assert.equal(reports.length, 2);
});

test("termination and crashes preserve records", () => {
  for (const event of ["SIGHUP", "SIGTERM", "exit"]) {
    const { reporter, reports } = fixture();
    const owner = new TestProcess();
    owner.on("SIGHUP", () => {});
    owner.on("SIGTERM", () => {});
    reporter.arm(owner);
    reporter.show(new ResumeCommand(["agy"], "/w"));
    owner.emit(event, 1);
    owner.emit("exit", 0);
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

test("write failures do not advance sent state and can refresh later", () => {
  const reports = [];
  let failing = true;
  const reporter = new Reporter(new ProgramResume("k".repeat(32), 4242), (report) => {
    if (failing) throw new Error("tty gone");
    reports.push(report);
  }, () => 1);
  reporter.show(new ResumeCommand(["agy"], "/w"));
  assert.equal(reports.length, 0);
  assert.equal(reporter.sent, undefined);
  reporter.refresh();
  assert.equal(reporter.sent, undefined);
  failing = false;
  reporter.refresh();
  assert.equal(reports.length, 1);
});
