import { test } from "node:test";
import assert from "node:assert/strict";
import { AgyLaunch, AgyState } from "../plugins/agy/models.js";

function state(id = "current", cwd = "/w") {
  return AgyState.parse(JSON.stringify({ conversation_id: id, cwd }));
}

test("all persistent flags and repeated/equals values stay in launch order", () => {
  const flags = ["--model", "x", "--effort=max", "--mode", "plan", "--agent", "a",
    "--add-dir", "/a", "--add-dir=/b", "--sandbox", "--dangerously-skip-permissions",
    "--project", "p", "--remote-agent=true", "--remote-control=false"];
  const launch = AgyLaunch.parse(flags, "/home", {});
  assert.deepEqual(launch.resume(state()).argv, ["agy", ...flags, "--conversation", "current"]);
  assert.equal(launch.resume(state()).cwd, "/w");
});

test("single-dash long flags preserve permissions, project and launch values", () => {
  const flags = ["-model=example", "-effort", "max", "-mode=plan", "-agent=a", "-add-dir", "/a",
    "-sandbox", "-dangerously-skip-permissions=false", "-project=example", "-remote-agent", "-remote-control"];
  const args = [...flags, "-settings={}", "-prompt-interactive=initial", "-conversation=old"];
  assert.deepEqual(AgyLaunch.parse(args, "/home", {}).resume(state()).argv,
    ["agy", ...flags, "--conversation", "current"]);
});

test("one-shot selectors, prompts and settings never survive resume", () => {
  for (const args of [
    ["-c"], ["--continue"], ["--continue=true"], ["-r", "old"], ["--resume", "old"],
    ["--resume=old"], ["--conversation", "old"], ["--conversation=old"],
    ["-i", "--model"], ["--prompt-interactive", "--effort"], ["--prompt-interactive=text"],
    ["--new-project"], ["--new-project=true"], ["--settings", "--model"], ["--settings=/tmp/settings"],
  ]) {
    assert.deepEqual(AgyLaunch.parse(args, "/home", {}).resume(state()).argv, ["agy", "--conversation", "current"], args.join(" "));
  }
});

test("temporary settings still allow conversation reports with persistent flags", () => {
  const args = ["--settings", "/private/temporary.json", "--model", "x", "-i", "first prompt", "--sandbox"];
  const original = [...args];
  const launch = AgyLaunch.parse(args, "/home", { OSC7577_TOKEN: "secret" });
  assert.deepEqual(launch.resume(state()).argv, ["agy", "--model", "x", "--sandbox", "--conversation", "current"]);
  assert.deepEqual(args, original);
});

test("values resembling flags and arguments after -- are not reinterpreted", () => {
  assert.deepEqual(AgyLaunch.parse(["--model", "--effort", "--settings", "models", "--", "--sandbox"], "/w", {}).flags,
    ["--model", "--effort"]);
  assert.deepEqual(AgyLaunch.parse(["--log-file", "--model", "--unknown"], "/w", {}).flags, []);
});

test("home, active state, cwd changes and malformed input are distinct", () => {
  const launch = AgyLaunch.parse([], "/home", {});
  assert.equal(launch.resume(state("")), null);
  assert.equal(launch.resume(state("c", "/other")).cwd, "/other");
  for (const json of ["not json", "null", "[]", "{}", '{"conversation_id":1,"cwd":"/w"}',
    '{"conversation_id":"c"}', '{"conversation_id":"c","cwd":"relative"}']) {
    assert.equal(AgyState.parse(json), null, json);
  }
});
