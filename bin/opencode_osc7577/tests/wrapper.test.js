// opencode-osc7577 starts `opencode` without the token and hands it over on a descriptor.

import { test } from "node:test";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

const wrapper = path.join(import.meta.dirname, "..", "opencode-osc7577");

// Runs the wrapper with a stand-in `opencode` that prints its pid, token, handoff, arguments and
// what descriptor 3 holds.
function run(env) {
  const bin = fs.mkdtempSync(path.join(os.tmpdir(), "osc7577-bin-"));
  fs.writeFileSync(
    path.join(bin, "opencode"),
    `#!/bin/sh
printf '%s\\n' "$$" "\${OSC7577_TOKEN-unset}" "\${OPENCODE_OSC7577_FD-unset}" "$*"
cat <&3 2>/dev/null || echo closed
`,
    { mode: 0o755 },
  );
  const result = spawnSync("/bin/sh", [wrapper, "--session", "ses_1"], {
    env: { PATH: `${bin}:/usr/bin:/bin`, ...env },
    encoding: "utf8",
  });
  const [pid, token, handoff, args, descriptor] = result.stdout.split("\n");
  return { pid, token, handoff, args, descriptor };
}

test("opencode starts without the token, which waits on descriptor 3 for its pid", () => {
  const started = run({ OSC7577_TOKEN: "k".repeat(32) });
  assert.equal(started.token, "unset");
  assert.equal(started.handoff, `3:${started.pid}`);
  assert.equal(started.args, "--session ses_1");
  assert.equal(started.descriptor, "k".repeat(32));
});

test("without a token opencode gets no handoff, even an inherited one", () => {
  const started = run({ OPENCODE_OSC7577_FD: "3:1" });
  assert.equal(started.token, "unset");
  assert.equal(started.handoff, "unset");
  assert.equal(started.descriptor, "closed");
});
