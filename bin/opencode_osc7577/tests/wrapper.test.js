// The wrapper, first on PATH as `opencode`, starts the real `opencode` without the token and
// hands the token over on a descriptor.

import { test } from "node:test";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

const wrapperDir = path.join(import.meta.dirname, "..", "bin");
const wrapper = path.join(wrapperDir, "opencode");

// A folder with a stand-in for the real `opencode` that prints its pid, token, handoff,
// arguments and what descriptor 3 holds.
function realOpencode() {
  const bin = fs.mkdtempSync(path.join(os.tmpdir(), "osc7577-bin-"));
  fs.writeFileSync(
    path.join(bin, "opencode"),
    `#!/bin/sh
printf '%s\\n' "$$" "\${OSC7577_TOKEN-unset}" "\${OPENCODE_OSC7577_FD-unset}" "$*"
cat <&3 2>/dev/null || echo closed
`,
    { mode: 0o755 },
  );
  return bin;
}

// Runs the wrapper the way a launcher does: by name, with the wrapper's folder first on PATH.
function run(env, folders = [wrapperDir, realOpencode()]) {
  const result = spawnSync("opencode", ["--session", "ses_1"], {
    env: { PATH: [...folders, "/usr/bin", "/bin"].join(":"), ...env },
    encoding: "utf8",
  });
  const [pid, token, handoff, args, descriptor] = result.stdout.split("\n");
  return { pid, token, handoff, args, descriptor, status: result.status, stderr: result.stderr };
}

test("the real opencode starts without the token, which waits on descriptor 3 for its pid", () => {
  const started = run({ OSC7577_TOKEN: "k".repeat(32) });
  assert.equal(started.token, "unset");
  assert.equal(started.handoff, `3:${started.pid}`);
  assert.equal(started.args, "--session ses_1");
  assert.equal(started.descriptor, "k".repeat(32));
});

test("without a token the real opencode gets no handoff, even an inherited one", () => {
  const started = run({ OPENCODE_OSC7577_FD: "3:1" });
  assert.equal(started.token, "unset");
  assert.equal(started.handoff, "unset");
  assert.equal(started.descriptor, "closed");
});

test("a link to the wrapper further down PATH is not taken for the real opencode", () => {
  const link = fs.mkdtempSync(path.join(os.tmpdir(), "osc7577-link-"));
  fs.symlinkSync(wrapper, path.join(link, "opencode"));
  const started = run({}, [wrapperDir, link, realOpencode()]);
  assert.equal(started.args, "--session ses_1");
});

test("run as opencode-osc7577, the first version's command in old resume records, it still starts the real opencode", () => {
  const old = fs.mkdtempSync(path.join(os.tmpdir(), "osc7577-old-"));
  fs.symlinkSync(wrapper, path.join(old, "opencode-osc7577"));
  const result = spawnSync("opencode-osc7577", ["--session", "ses_1"], {
    env: { PATH: [old, wrapperDir, realOpencode(), "/usr/bin", "/bin"].join(":"), OSC7577_TOKEN: "k".repeat(32) },
    encoding: "utf8",
  });
  const [pid, token, handoff, args, descriptor] = result.stdout.split("\n");
  assert.deepEqual([token, handoff, args, descriptor], ["unset", `3:${pid}`, "--session ses_1", "k".repeat(32)]);
});

test("with no other opencode on PATH the wrapper fails instead of running itself", () => {
  const started = run({}, [wrapperDir]);
  assert.equal(started.status, 127);
  assert.match(started.stderr, /no OpenCode on PATH/);
});
