import { test } from "node:test";
import assert from "node:assert/strict";
import path from "node:path";
import { spawnSync } from "node:child_process";

test("migration reuses the consumed-token reporter and tracks subsequent route switches", () => {
  const plugin = path.resolve(import.meta.dirname, "../plugins/opencode/tui.js");
  const env = { ...process.env };
  delete env.OSC7577_TOKEN;
  delete env.AGY_OSC7577_STATE;
  const result = spawnSync(process.execPath, ["--experimental-vm-modules", "--input-type=module", "-e", String.raw`
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { pathToFileURL } from "node:url";
import { EventEmitter } from "node:events";
const file = process.argv[1];
const { Reporter } = await import(pathToFileURL(path.resolve(path.dirname(file), "../../core/tty.js")));
const { ProgramResume } = await import(pathToFileURL(path.resolve(path.dirname(file), "../../core/protocol.js")));
const reports = [];
const token = "k".repeat(32);
const reporter = new Reporter(new ProgramResume(token, 4242), (report) => reports.push(report), () => 1,
  () => Promise.resolve());
await reporter.show({ argv: ["opencode", "--session", "before"], cwd: "/before", key: () => "before" });
const state = { reporter, reminding: true };
const owner = new EventEmitter();
Object.assign(owner, { env: {}, pid: 4242, argv: ["node", "opencode"], cwd: () => "/launch" });
const context = vm.createContext({ process: owner });
context[Symbol.for("dotfiles.opencode-osc7577")] = state;
let effect;
let disposed = 0;
const module = new vm.SourceTextModule(fs.readFileSync(file, "utf8"), {
  context,
  initializeImportMeta(meta) { meta.url = pathToFileURL(file).href; },
});
await module.link(async (specifier) => {
  let exports;
  if (specifier === "solid-js") {
    exports = {
      createRoot: (callback) => callback(() => { disposed++; }),
      createEffect: (callback) => { effect = callback; callback(); },
    };
  } else if (specifier === "node:fs") {
    exports = { default: {
      ...fs,
      openSync: () => { throw new Error("Fixture must never open a live tty"); },
      writeSync: () => { throw new Error("Fixture must never write to a live tty"); },
    } };
  } else {
    exports = await import(specifier.startsWith(".")
      ? pathToFileURL(path.resolve(path.dirname(file), specifier)).href : specifier);
  }
  return new vm.SyntheticModule(Object.keys(exports), function () {
    for (const [name, value] of Object.entries(exports)) this.setExport(name, value);
  }, { context });
});
await module.evaluate();
let route = { type: "session", sessionID: "after" };
const tui = {
  renderer: { idle: () => Promise.resolve() },
  ui: { router: { current: () => route } },
  data: { session: { get: (id) => ({ location: { directory: "/" + id } }) } },
};
// The old plugin's cleanup queues a clear before the renamed package attaches.
reporter.detach();
const cleanup = module.namespace.default.setup(tui);
assert.equal(typeof cleanup, "function");
assert.equal(context[Symbol.for("dotfiles.opencode-osc7577")], state);
assert.equal(state.reporter, reporter);
await reporter.pending;
const latest = () => {
  const argv = /:argv=([^:]+):/.exec(reports.at(-1));
  return argv && argv[1].split(",").map((word) => Buffer.from(word, "base64").toString());
};
assert.deepEqual(latest(), ["opencode", "--session", "after"]);
route = { type: "session", sessionID: "switched" };
effect();
await reporter.pending;
assert.deepEqual(latest(), ["opencode", "--session", "switched"]);
route = { type: "home" };
effect();
await reporter.pending;
assert.ok(reports.at(-1).includes(":clear=1:"));
assert.deepEqual(owner.env, {});
cleanup();
await reporter.pending;
assert.equal(disposed, 1);
`, plugin], { env, encoding: "utf8" });
  assert.equal(result.status, 0, result.stderr);
});
