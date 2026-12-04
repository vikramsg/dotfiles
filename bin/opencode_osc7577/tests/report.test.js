// What the plugin reports to the terminal and how it gets the token the wrapper handed over.

import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { ProgramResume, ResumeCommand, takeHandedToken } from "../plugin/report.js";

// The spec's examples sign with this token; their mac values are the spec's own.
const resume = () => new ProgramResume("dummy-token-replace-me", 74877);
const body = (report) => report.slice("\x1b]7577;".length, -"\x1b\\".length);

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
    new ResumeCommand(["opencode-osc7577", "--session", "a\nb"], "/home/user"),
    new ResumeCommand(["./run.sh"], "/home/user"),
    new ResumeCommand(["-x"], "/home/user"),
    new ResumeCommand(["opencode-osc7577"], "relative"),
    new ResumeCommand(["opencode-osc7577", "x".repeat(2000)], "/home/user"),
    new ResumeCommand(Array(65).fill("a"), "/home/user"),
  ]) {
    assert.equal(resume().set(command, 1), clear, command.argv.join(" ").slice(0, 40));
  }
});

test("a malformed token is refused", () => {
  assert.throws(() => new ProgramResume("short", 1), TypeError);
});

test("the resume command keeps the flags that change how OpenCode connects or approves", () => {
  const command = (args, env = {}) => ResumeCommand.forSession("ses_1", "/work", { args, cwd: "/home" }, env)?.argv;
  assert.deepEqual(command([]), ["opencode-osc7577", "--session", "ses_1"]);
  assert.deepEqual(command(["--yolo", "--session", "ses_old", "--prompt", "--auto", "-c", "/elsewhere"]), [
    "opencode-osc7577",
    "--auto",
    "--session",
    "ses_1",
  ]);
  assert.deepEqual(command(["--server", "http://h:1", "--standalone"]), [
    "opencode-osc7577",
    "--standalone",
    "--server",
    "http://h:1",
    "--session",
    "ses_1",
  ]);
  assert.equal(command(["--server=http://h:1"], { OPENCODE_PASSWORD: "p" }), undefined);
  // After `--`, a folder named `--auto` is a folder, not a flag.
  assert.deepEqual(command(["--", "--auto"]), ["opencode-osc7577", "--session", "ses_1"]);
});

test("with --server the command runs where OpenCode started, since the session's folder is the server's", () => {
  const cwd = (args) => ResumeCommand.forSession("ses_1", "/srv/project", { args, cwd: "/Users/me" }, {}).cwd;
  assert.equal(cwd([]), "/srv/project");
  assert.equal(cwd(["--server", "http://vm:4096"]), "/Users/me");
});

// A descriptor holding the token followed by a newline, as the wrapper's here-document leaves it.
function descriptor() {
  const file = path.join(fs.mkdtempSync(path.join(os.tmpdir(), "osc7577-")), "token");
  fs.writeFileSync(file, `${"t".repeat(32)}\n`);
  return fs.openSync(file, "r");
}

test("the handed-over token is read once and its descriptor closed", () => {
  const fd = descriptor();
  assert.equal(takeHandedToken(`${fd}:4242`, 4242), "t".repeat(32));
  assert.throws(() => fs.fstatSync(fd), { code: "EBADF" });
});

test("a handoff addressed to another process leaves the descriptor alone", () => {
  const fd = descriptor();
  assert.equal(takeHandedToken(`${fd}:4242`, 4243), null);
  assert.equal(fs.readFileSync(fd, "utf8"), `${"t".repeat(32)}\n`);
  fs.closeSync(fd);
  assert.equal(takeHandedToken(undefined, 4242), null);
});
