import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { spawn, spawnSync } from "node:child_process";
import { once } from "node:events";
import { setTimeout as delay } from "node:timers/promises";
import { pathToFileURL } from "node:url";
import { Installation } from "../install.js";
import { AgyLaunch } from "../plugins/agy/models.js";

class RexFixture {
  constructor() {
    const temporaryRoot = fs.existsSync("/private/tmp/opencode") ? "/private/tmp/opencode" : os.tmpdir();
    this.root = fs.mkdtempSync(path.join(temporaryRoot, "agy-rex-"));
    this.endpoint = `unix://${this.root}/socket`;
    this.sessions = [];
    this.env = { ...process.env, HOME: this.root, XDG_CONFIG_HOME: `${this.root}/config`,
      XDG_DATA_HOME: `${this.root}/data`, XDG_STATE_HOME: `${this.root}/state`, TMPDIR: this.root };
    for (const name of Object.keys(this.env)) {
      if (name.startsWith("REX_") || name.startsWith("AGY_OSC7577_") || name === "OSC7577_TOKEN") delete this.env[name];
    }
    fs.mkdirSync(`${this.root}/bin`);
    this.env.PATH = `${this.root}/bin:${path.dirname(process.execPath)}:${process.env.PATH}`;
  }

  call(args) {
    const result = spawnSync("rex", ["--autostart=false", "-S", this.endpoint, ...args],
      { env: this.env, encoding: "utf8", timeout: 5000 });
    if (result.status !== 0) throw new Error(`rex ${args[0]} failed: ${result.stderr || result.error?.message}`);
    return result.stdout.trim() ? JSON.parse(result.stdout) : null;
  }

  async wait(read, description) {
    const deadline = Date.now() + 15000;
    let last;
    while (Date.now() < deadline) {
      try {
        const result = read();
        if (result) return result;
      } catch (error) { last = error; }
      await delay(40);
    }
    throw new Error(`${description} timed out${last ? `: ${last.message}` : ""}`);
  }

  async start(config) {
    this.config = config;
    const log = fs.openSync(`${this.root}/server.log`, "a");
    try {
      this.server = spawn("rex", ["server", "run", "--listen", this.endpoint,
        "--state-dir", `${this.root}/server-state`, "--config", config],
      { env: this.env, stdio: ["ignore", log, log] });
      this.exited = once(this.server, "exit");
    } finally { fs.closeSync(log); }
    await this.wait(() => {
      if (this.server.exitCode !== null) throw new Error("owned server exited before readiness");
      return this.call(["whoami", "--json"]);
    }, "owned server readiness");
  }

  async stop() {
    if (this.server?.exitCode === null && this.server.signalCode === null) {
      this.server.kill("SIGTERM");
      try {
        await Promise.race([this.exited, delay(15000, undefined, { ref: false }).then(() => { throw new Error("owned server shutdown timed out"); })]);
      } catch (error) {
        this.server.kill("SIGKILL");
        await this.exited;
        throw error;
      }
    }
  }

  async create(args) {
    const created = this.call(["new", "agy-fixture", "--shell=none", "--keep-open", "-c", this.root, "--json", "--", ...args]);
    this.sessions.push(created.session_id);
    return created.initial_windows[0].block_ids[0];
  }

  launches() {
    const file = `${this.root}/launches.jsonl`;
    return fs.existsSync(file) ? fs.readFileSync(file, "utf8").trim().split("\n").filter(Boolean).map(JSON.parse) : [];
  }

  publish(stateFile, conversation, cwd = this.root) {
    assert.ok(stateFile.startsWith(`${this.root}/`), "state file must belong to this fixture");
    fs.writeFileSync(`${stateFile}.next`, JSON.stringify({ conversation_id: conversation, cwd }), { mode: 0o600 });
    fs.renameSync(`${stateFile}.next`, stateFile);
  }

  prepareWrapper(uuid) {
    const packageRoot = path.resolve(import.meta.dirname, "..");
    const realBin = `${this.root}/real`;
    fs.mkdirSync(realBin);
    this.env.PATH = `${this.root}/.local/share/osc7577/bin:${realBin}:${this.env.PATH}`;
    new Installation(packageRoot, this.env, { execve: true }).install("agy", () => {});
    fs.writeFileSync(`${this.root}/observer.mjs`, `
import fs from "node:fs";
fs.appendFileSync(${JSON.stringify(`${this.root}/observations.jsonl`)}, JSON.stringify({
  pid:process.pid,script:process.argv[1],args:process.argv.slice(2),
  private:Object.fromEntries(["OSC7577_TOKEN","AGY_OSC7577_REAL","AGY_OSC7577_ORIGINAL_ARGV"].map(k=>[k,process.env[k]!==undefined]))
})+"\\n");
`);
    this.env.NODE_OPTIONS = `--import=${this.root}/observer.mjs`;
    fs.writeFileSync(`${realBin}/agy`, `#!/usr/bin/env node
const fs = require("node:fs");
const { spawnSync } = require("node:child_process");
const state = process.env.AGY_OSC7577_STATE;
fs.appendFileSync(${JSON.stringify(`${this.root}/launches.jsonl`)}, JSON.stringify({
  pid:process.pid,parent:process.ppid,args:process.argv.slice(2),state
})+"\\n");
spawnSync(process.execPath, ["-e",""], {stdio:"ignore"});
fs.writeFileSync(state+".next", JSON.stringify({conversation_id:${JSON.stringify(uuid)},cwd:process.cwd()}));
fs.renameSync(state+".next",state);
process.stdin.resume();
process.stdin.on("data",data=>{if(data.toString().trim()==="quit")process.exit(0);});
process.on("SIGHUP",()=>process.exit(0));
`, { mode: 0o755 });
    return `${this.root}/.local/share/osc7577/bin/agy`;
  }

  observations() {
    return fs.readFileSync(`${this.root}/observations.jsonl`, "utf8").trim().split("\n").filter(Boolean).map(JSON.parse);
  }

  records(block) {
    return this.call(["block", "call", "-b", block, "program_resume_records"]).records;
  }

  async close() {
    try {
      if (this.server?.exitCode === null && this.server.signalCode === null) {
        for (const session of this.sessions) this.call(["kill", session]);
      }
    } finally {
      try { await this.stop(); }
      finally {
        assert.ok(!this.server || this.server.exitCode !== null || this.server.signalCode !== null,
          "must confirm the owned server exited before removing its fixtures");
        fs.rmSync(this.root, { recursive: true, force: true });
      }
    }
    assert.equal(fs.existsSync(this.root), false);
  }
}

test("runtime gate: Rex trusts and restores inline false without splitting a Go boolean", async (t) => {
  const fixture = new RexFixture();
  t.after(() => fixture.close());
  const uuid = "a33a13dd-6540-4619-9c2f-883e9d34d54a";
  const config = `${fixture.root}/init.lua`;
  fs.writeFileSync(config, `rex.set("resume.trust.agy", {
  command = { "agy", "--conversation", rex.match.uuid },
  flags = { ["--sandbox"] = { "keep", values = 1 } },
})\n`);
  const protocol = pathToFileURL(path.resolve(import.meta.dirname, "../core/protocol.js")).href;
  fs.writeFileSync(`${fixture.root}/bin/agy`, `#!/usr/bin/env node
const fs = require("node:fs");
(async () => {
  const { ProgramResume, ResumeCommand } = await import(${JSON.stringify(protocol)});
  fs.appendFileSync(${JSON.stringify(`${fixture.root}/launches.jsonl`)}, JSON.stringify({pid:process.pid,args:process.argv.slice(2)})+"\\n");
  const resume = new ProgramResume(process.env.OSC7577_TOKEN, process.pid);
  delete process.env.OSC7577_TOKEN;
  fs.writeSync(1, resume.set(new ResumeCommand(["agy","--conversation",${JSON.stringify(uuid)},"--sandbox=false"], process.cwd()), Math.floor(Date.now()/1000)));
  process.stdin.resume();
  process.on("SIGHUP", () => process.exit(0));
})();
`, { mode: 0o755 });
  await fixture.start(config);
  const block = await fixture.create([`${fixture.root}/bin/agy`, "--sandbox=false"]);
  const record = await fixture.wait(() => fixture.records(block).find((value) => value.chosen), "gate record");
  assert.equal(record.untrusted_reason, undefined, "Rex inline-false trust gate failed");
  assert.deepEqual(record.command, ["agy", "--conversation", uuid, "--sandbox=false"],
    "Rex split inline false into a positional argument");
  await fixture.stop();
  await fixture.start(config);
  const launches = await fixture.wait(() => {
    const entries = fs.readFileSync(`${fixture.root}/launches.jsonl`, "utf8").trim().split("\n").map(JSON.parse);
    return entries.length >= 2 ? entries : null;
  }, "gate restored process");
  assert.deepEqual(launches[1].args, ["--conversation", uuid, "--sandbox=false"],
    "Rex restored a split Go boolean");
  console.log("Rex inline-false gate: trusted command and restored argv retain --sandbox=false as one token");
});

test("actual wrapper: approved Go forms are trusted, preserve child argv and restore safely", async (t) => {
  const uuid = "a33a13dd-6540-4619-9c2f-883e9d34d54a";
  const config = path.resolve(import.meta.dirname, "../../../rex/init.lua");
  const cases = [
    [],
    ["--"],
    ["--", "false", "--model", "positional"],
    ["--sandbox=false"],
    ["--sandbox", "false"],
    ["--sandbox", "false", "--model", "positional"],
    ["-model=x", "--continue=true"],
    ["-model", "x", "-effort=max", "--mode", "plan", "-agent=worker", "-add-dir=/a", "--add-dir", "/b",
      "-project=p", "-sandbox", "--dangerously-skip-permissions=false", "-remote-agent=true", "--remote-control=false",
      "-settings={}", "-i", "initial\nprompt", "-r", "old", "--new-project=true"],
    ["--model", "--effort", "--settings", "models", "--", "--sandbox=false"],
  ];
  for (const args of cases) {
    const fixture = new RexFixture();
    try {
      const executable = fixture.prepareWrapper(uuid);
      await fixture.start(config);
      const block = await fixture.create([executable, ...args]);
      const record = await fixture.wait(() => fixture.records(block).find((value) => value.chosen), "actual wrapper record");
      assert.equal(record.untrusted_reason, undefined, `runtime trust gate failed for ${JSON.stringify(args)}`);
      assert.equal(fixture.records(block).length, 1, "only the token-owning wrapper should report");
      const expected = AgyLaunch.parse(args).resume({ kind: "conversation", conversationID: uuid, cwd: fixture.root }).argv;
      assert.deepEqual(record.command, expected, "Rex must retain canonical inline booleans");
      const first = fixture.launches()[0];
      assert.deepEqual(first.args, args, "initial child argv must be exact");
      assert.equal(record.owner.pid, first.parent, "reporting PID must be the child-owning wrapper");
      const observed = fixture.observations();
      const wrappers = observed.filter((value) => value.script?.endsWith("/plugins/agy/runtime/agy"));
      assert.deepEqual(wrappers.at(-1).args, AgyLaunch.parse(args).argv, "OS-visible wrapper argv must be canonical");
      assert.equal(wrappers[0].pid, wrappers.at(-1).pid, "re-exec must keep the PID");
      const descendants = observed.filter((value) => !value.script?.endsWith("/plugins/agy/runtime/agy"));
      assert.ok(descendants.length >= 2);
      for (const descendant of descendants) {
        assert.deepEqual(descendant.private, { OSC7577_TOKEN: false, AGY_OSC7577_REAL: false, AGY_OSC7577_ORIGINAL_ARGV: false });
      }
      const nextDirectory = `${fixture.root}/next`;
      fs.mkdirSync(nextDirectory);
      fixture.publish(first.state, "d33a13dd-6540-4619-9c2f-883e9d34d54a", nextDirectory);
      const switched = await fixture.wait(() => fixture.records(block).find((value) => value.command?.[2]?.startsWith("d33a")), "idle switch");
      assert.equal(switched.cwd, nextDirectory);
      fixture.publish(first.state, "");
      await fixture.wait(() => fixture.records(block).length === 0, "home clear");
      fixture.publish(first.state, uuid);
      await fixture.wait(() => fixture.records(block).find((value) => value.command?.[2] === uuid), "conversation restored report");
      await fixture.stop();
      await fixture.start(config);
      const restored = await fixture.wait(() => fixture.launches().length >= 2 && fixture.launches()[1], "actual wrapper restoration");
      assert.deepEqual(restored.args, expected.slice(1), "restored child must receive the trusted command, not initial prompts/settings");
      const resumed = await fixture.wait(() => fixture.records(block).find((value) => value.chosen), "resumed wrapper record");
      assert.equal(resumed.untrusted_reason, undefined, "restored wrapper must remain trusted");
      fixture.call(["block", "call", "-b", block, "write", JSON.stringify({ data: "quit\n" })]);
      await fixture.wait(() => fixture.records(block).length === 0, "clean quit clear");
      console.log(`actual wrapper trusted/restored: ${JSON.stringify(args)}`);
    } finally { await fixture.close(); }
  }
  for (const [args, conversation, reason] of [
    [["--unlisted"], uuid, "flag_not_listed"],
    [[], "not-a-uuid", "no_rule"],
  ]) {
    const fixture = new RexFixture();
    try {
      const executable = fixture.prepareWrapper(conversation);
      await fixture.start(config);
      const block = await fixture.create([executable, ...args]);
      const record = await fixture.wait(() => fixture.records(block)[0], "negative trust record");
      assert.equal(record.untrusted_reason, reason);
    } finally { await fixture.close(); }
  }
});
