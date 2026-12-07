import { test } from "node:test";
import assert from "node:assert/strict";
import { AgyLaunch, AgyState } from "../plugins/agy/models.js";

function state(id = "current", cwd = "/w") {
  return AgyState.parse(JSON.stringify({ conversation_id: id, cwd }));
}

test("persistent values and booleans canonicalize without changing original child argv", () => {
  const flags = ["--model", "x", "--effort=max", "--mode", "plan", "--agent", "a",
    "--add-dir", "/a", "--add-dir=/b", "--sandbox", "--dangerously-skip-permissions",
    "--project", "p", "--remote-agent=true", "--remote-control=false"];
  const launch = AgyLaunch.parse(flags);
  const canonical = ["--model", "x", "--effort", "max", "--mode", "plan", "--agent", "a",
    "--add-dir", "/a", "--add-dir", "/b", "--sandbox=true", "--dangerously-skip-permissions=true",
    "--project", "p", "--remote-agent=true", "--remote-control=false"];
  assert.deepEqual(launch.originalArgs, flags);
  assert.deepEqual(launch.argv, canonical);
  assert.deepEqual(launch.resume(state()).argv, ["agy", "--conversation", "current", ...canonical]);
  assert.equal(launch.resume(state()).cwd, "/w");
});

test("single-dash long flags preserve permissions, project and launch values", () => {
  const flags = ["-model=example", "-effort", "max", "-mode=plan", "-agent=a", "-add-dir", "/a",
    "-sandbox", "-dangerously-skip-permissions=false", "-project=example", "-remote-agent", "-remote-control"];
  const args = [...flags, "-settings={}", "-prompt-interactive=initial", "-conversation=old"];
  assert.deepEqual(AgyLaunch.parse(args).resume(state()).argv,
    ["agy", "--conversation", "current", "--model", "example", "--effort", "max", "--mode", "plan",
      "--agent", "a", "--add-dir", "/a", "--sandbox=true", "--dangerously-skip-permissions=false",
      "--project", "example", "--remote-agent=true", "--remote-control=true"]);
});

test("one-shot selectors, prompts and settings never survive resume", () => {
  for (const args of [
    ["-c"], ["--continue"], ["--continue=true"], ["-r", "old"], ["--resume", "old"],
    ["--resume=old"], ["--conversation", "old"], ["--conversation=old"],
    ["-i", "--model"], ["--prompt-interactive", "--effort"], ["--prompt-interactive=text"],
    ["--new-project"], ["--new-project=true"], ["--settings", "--model"], ["--settings=/tmp/settings"],
  ]) {
    assert.deepEqual(AgyLaunch.parse(args).resume(state()).argv, ["agy", "--conversation", "current"], args.join(" "));
  }
});

test("temporary settings still allow conversation reports with persistent flags", () => {
  const args = ["--settings", "/private/temporary.json", "--model", "x", "-i", "first prompt", "--sandbox"];
  const original = [...args];
  const launch = AgyLaunch.parse(args);
  assert.deepEqual(launch.resume(state()).argv, ["agy", "--conversation", "current", "--model", "x", "--sandbox=true"]);
  assert.deepEqual(args, original);
});

test("Go bare booleans never consume a separate positional false", () => {
  const launch = AgyLaunch.parse(["--sandbox", "false", "--model", "positional"]);
  assert.deepEqual(launch.argv, ["--sandbox=true", "--", "false", "--model", "positional"]);
  assert.deepEqual(launch.originalArgs, ["--sandbox", "false", "--model", "positional"]);
  assert.deepEqual(launch.resume(state()).argv, ["agy", "--conversation", "current", "--sandbox=true"]);
});

test("positional framing appears only for a real tail and preserves explicit separators", () => {
  for (const [args, expected] of [
    [[], []],
    [["--model", "x"], ["--model", "x"]],
    [["--model", "--"], ["--model", "--"]],
    [["--"], ["--"]],
    [["--", "false", "--model", "data"], ["--", "false", "--model", "data"]],
    [["false", "--model", "data"], ["--", "false", "--model", "data"]],
    [[""], ["--", ""]],
    [["-"], ["--", "-"]],
    [["--unlisted", "data"], ["--unlisted", "--", "data"]],
  ]) {
    const launch = AgyLaunch.parse(args);
    assert.deepEqual(launch.argv, expected);
    assert.deepEqual(launch.originalArgs, args);
    assert.deepEqual(AgyLaunch.parse(launch.argv).argv, expected, "canonical framing must be idempotent");
    assert.deepEqual(AgyLaunch.fromProcess(expected, launch.handoff(42), 42).originalArgs, args);
  }
});

test("Go boolean spellings preserve false and invalid booleans are unreportable", () => {
  for (const value of ["0", "f", "F", "FALSE", "false", "False"]) {
    assert.deepEqual(AgyLaunch.parse([`-sandbox=${value}`]).argv, ["--sandbox=false"]);
  }
  for (const value of ["1", "t", "T", "TRUE", "true", "True"]) {
    assert.deepEqual(AgyLaunch.parse([`-sandbox=${value}`]).argv, ["--sandbox=true"]);
  }
  for (const args of [["--sandbox=no"], ["--sandbox="], ["--model"]]) {
    const launch = AgyLaunch.parse(args);
    assert.deepEqual(launch.argv, args);
    assert.equal(launch.resume(state()), null);
  }
});

test("private original-argv handoff validates its owner and canonical process argv", () => {
  const launch = AgyLaunch.parse(["-model=x", "-sandbox=false", "-i", "initial\nprompt"]);
  const restored = AgyLaunch.fromProcess(launch.argv, launch.handoff(42), 42);
  assert.deepEqual(restored.originalArgs, launch.originalArgs);
  assert.deepEqual(restored.argv, launch.argv);
  for (const [args, text] of [
    [launch.argv, "not JSON"],
    [launch.argv, launch.handoff(43)],
    [launch.argv, JSON.stringify({ pid: 42, args: [null] })],
    [["--model", "other"], launch.handoff(42)],
  ]) assert.throws(() => AgyLaunch.fromProcess(args, text, 42), /handoff|arguments/);
});

test("values resembling flags and arguments after -- are not reinterpreted", () => {
  assert.deepEqual(AgyLaunch.parse(["--model", "--effort", "--settings", "models", "--", "--sandbox"]).resume(state()).argv,
    ["agy", "--conversation", "current", "--model", "--effort"]);
  assert.deepEqual(AgyLaunch.parse(["--log-file", "--model", "--unknown"]).resume(state()).argv,
    ["agy", "--conversation", "current"]);
});

test("home, active state, cwd changes and malformed input are distinct", () => {
  const launch = AgyLaunch.parse([]);
  assert.equal(launch.resume(state("")), null);
  assert.equal(launch.resume(state("c", "/other")).cwd, "/other");
  for (const json of ["not json", "null", "[]", "{}", '{"conversation_id":1,"cwd":"/w"}',
    '{"conversation_id":"c"}', '{"conversation_id":"c","cwd":"relative"}']) {
    assert.equal(AgyState.parse(json), null, json);
  }
});
