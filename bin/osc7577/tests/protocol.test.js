import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { ProgramResume, ResumeCommand, takeHandedToken } from "../core/protocol.js";
import { temporary, decode } from "./fixtures.js";

// The spec's examples sign with this token; their mac values are the spec's own.
function resume() { return new ProgramResume("dummy-token-replace-me", 74877); }
function body(report) { return report.slice("\x1b]7577;".length, -"\x1b\\".length); }

test("a report matches the spec's lazygit example byte for byte", () => {
  const report = resume().set(new ResumeCommand(["lazygit"], "/home/user/src/project"), 1795543200);
  assert.equal(
    body(report),
    "pid=74877:time=1795543200:argv=bGF6eWdpdA==:cwd=L2hvbWUvdXNlci9zcmMvcHJvamVjdA==:mac=35cb909805c380336efd3689a125acc774a9dec8422a1d21492ebec06ca758e1",
  );
});

test("a clear matches the spec's example", () => {
  assert.equal(
    body(resume().clear(1795543200)),
    "pid=74877:time=1795543200:clear=1:mac=c30603369f98fef581a4098be889175b0c74f0641e49f8b25f4326cb38f97c93",
  );
});

test("a command the protocol can't carry is reported as a clear", () => {
  const clear = resume().clear(1);
  for (const command of [
    new ResumeCommand(["opencode", "--session", "a\nb"], "/home/user"),
    new ResumeCommand(["./run.sh"], "/home/user"),
    new ResumeCommand(["-x"], "/home/user"),
    new ResumeCommand([], "/home/user"),
    new ResumeCommand([""], "/home/user"),
    new ResumeCommand(["a\\b"], "/home/user"),
    new ResumeCommand(["a:b"], "/home/user"),
    new ResumeCommand(["opencode", "\ud800"], "/home/user"),
    new ResumeCommand(["opencode"], "relative"),
    new ResumeCommand(["opencode", "x".repeat(2000)], "/home/user"),
    new ResumeCommand(Array(65).fill("a"), "/home/user"),
  ]) {
    assert.equal(resume().set(command, 1), clear, command.argv.join(" ").slice(0, 40));
  }
});

test("a malformed token is refused", () => {
  assert.throws(() => new ProgramResume("short", 1), TypeError);
});

// A descriptor holding the token followed by a newline, as the wrapper's here-document leaves it.
function descriptor(t) {
  const file = path.join(temporary(t), "token");
  fs.writeFileSync(file, `${"t".repeat(32)}\n`);
  return fs.openSync(file, "r");
}

test("the handed-over token is read once and its descriptor closed", (t) => {
  const fd = descriptor(t);
  assert.equal(takeHandedToken(`${fd}:4242`, 4242), "t".repeat(32));
  assert.throws(() => fs.fstatSync(fd), { code: "EBADF" });
});

test("a handoff addressed to another process leaves the descriptor alone", (t) => {
  const fd = descriptor(t);
  assert.equal(takeHandedToken(`${fd}:4242`, 4243), null);
  assert.equal(fs.readFileSync(fd, "utf8"), `${"t".repeat(32)}\n`);
  fs.closeSync(fd);
  assert.equal(takeHandedToken(undefined, 4242), null);
});

test("malformed and standard-stream handoffs leave descriptors untouched", (t) => {
  const fd = descriptor(t);
  for (const handoff of ["bad", `${fd}:wrong`, `${fd}:4242:extra`, "1:4242"]) {
    assert.equal(takeHandedToken(handoff, 4242), null);
  }
  assert.equal(fs.fstatSync(fd).isFile(), true);
  fs.closeSync(fd);
  assert.equal(takeHandedToken(`${fd}:4242`, 4242), null);
});

test("Unicode and empty later arguments round-trip as argv, not shell source", () => {
  const command = new ResumeCommand(["/usr/bin/agy", "", "é,$(touch nope); 🐈"], "/work/日本");
  const decoded = decode(resume().set(command, 1), "dummy-token-replace-me");
  assert.deepEqual(decoded.argv, command.argv);
  assert.equal(decoded.cwd, command.cwd);
});

test("argument and byte limits accept the boundary and clear above it", () => {
  assert.ok(decode(resume().set(new ResumeCommand(Array(64).fill("a"), "/w"), 1), "dummy-token-replace-me").argv);
  let largest;
  for (let length = 1; length < 1600; length++) {
    const report = resume().set(new ResumeCommand(["agy", "a".repeat(length)], "/w"), 100);
    if (report.includes(":clear=1")) break;
    largest = { length, report };
  }
  assert.equal(Buffer.byteLength(largest.report), ProgramResume.maxBytes);
  const command = new ResumeCommand(["agy", "a".repeat(largest.length)], "/w");
  assert.equal(resume().set(command, 1000), resume().clear(1000));
  assert.equal(resume().set(new ResumeCommand(["agy", "a".repeat(largest.length + 1)], "/w"), 100), resume().clear(100));
});

test("keys include cwd and argv, and command inputs cannot mutate them", () => {
  const argv = ["agy"];
  const command = new ResumeCommand(argv, "/w");
  argv.push("--model");
  assert.deepEqual(command.argv, ["agy"]);
  assert.throws(() => command.argv.push("x"), TypeError);
  assert.equal(command.key(), new ResumeCommand(["agy"], "/w").key());
  assert.notEqual(command.key(), new ResumeCommand(["agy"], "/else").key());
  assert.notEqual(command.key(), new ResumeCommand(["agy", "x"], "/w").key());
});

test("token boundaries and owner pid are validated without exposing credentials", () => {
  for (const token of ["a".repeat(22), "_".repeat(64)]) assert.ok(new ProgramResume(token, 1));
  for (const token of ["a".repeat(21), "a".repeat(65), "!".repeat(32)]) {
    assert.throws(() => new ProgramResume(token, 1), (error) => !error.message.includes(token));
  }
  assert.throws(() => new ProgramResume("a".repeat(32), 0), TypeError);
});
