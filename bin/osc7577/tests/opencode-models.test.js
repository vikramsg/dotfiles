import { test } from "node:test";
import assert from "node:assert/strict";
import { OpenCodeLaunch } from "../plugins/opencode/models.js";

function resumeFor(args, env = {}, sessionDirectory = "/work") {
  const launch = OpenCodeLaunch.parse(args, "/home", env);
  return launch && launch.resume("ses_1", sessionDirectory);
}

test("resume keeps connection and approval flags, not launch session/prompt", () => {
  const command = (args, env) => resumeFor(args, env)?.argv ?? null;
  assert.deepEqual(command([]), ["opencode", "--session", "ses_1"]);
  assert.deepEqual(command(["--yolo", "--session", "ses_old", "--prompt", "--auto", "-c", "/elsewhere"]), [
    "opencode", "--auto", "--session", "ses_1",
  ]);
  assert.deepEqual(command(["--server", "http://h:1", "--standalone"]), [
    "opencode", "--standalone", "--server", "http://h:1", "--session", "ses_1",
  ]);
  assert.equal(command(["--server=http://h:1"], { OPENCODE_PASSWORD: "p" }), null);
  assert.equal(command(["--server=http://h:1"], { OPENCODE_SERVER_PASSWORD: "p" }), null);
  assert.deepEqual(command(["--", "--auto"]), ["opencode", "--session", "ses_1"]);
  assert.deepEqual(command(["-s", "--auto", "--log-level", "--yolo"]), ["opencode", "--session", "ses_1"]);
});

test("boolean flag forms use the last occurrence of each approval alias", () => {
  const auto = (args) => resumeFor(args).argv.includes("--auto");
  assert.equal(auto(["--auto=yes"]), true);
  assert.equal(auto(["--yolo=TRUE"]), true);
  assert.equal(auto(["--auto=off"]), false);
  assert.equal(auto(["--auto", "--no-auto"]), false);
  assert.equal(auto(["--auto=0", "--dangerously-skip-permissions=1"]), true);
  assert.deepEqual(resumeFor(["--standalone=true"]).argv, ["opencode", "--standalone", "--session", "ses_1"]);
});

test("explicit servers use launch cwd, local sessions use session cwd", () => {
  assert.equal(resumeFor([], {}, "/srv/project").cwd, "/srv/project");
  assert.equal(resumeFor(["--server", "http://vm:4096"], {}, "/srv/project").cwd, "/home");
});
