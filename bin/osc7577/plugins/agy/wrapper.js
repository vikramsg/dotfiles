import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { spawn } from "node:child_process";
import { fileURLToPath } from "node:url";
import { ProgramResume } from "../../core/protocol.js";
import { Reporter } from "../../core/tty.js";
import { AgyLaunch, AgyState } from "./models.js";

/**
 * Run real agy on inherited terminal descriptors; own its transient state file and reporter.
 * `openTTY` and the process owner are explicit so tests never report to the agent's terminal.
 */
export async function runAgy({ real, args, cwd, env, owner, temporaryDirectory, openTTY, spawnChild = spawn }) {
  const token = env.OSC7577_TOKEN;
  delete env.OSC7577_TOKEN;
  delete env.AGY_OSC7577_STATE;
  const resume = new ProgramResume(token, owner.pid);
  const launch = AgyLaunch.parse(args, cwd, env);
  let directory;
  let tty;
  let watcher;
  let disarm;
  const forwarding = [];
  try {
    directory = fs.mkdtempSync(path.join(temporaryDirectory, "osc7577-agy-"));
    fs.chmodSync(directory, 0o700);
    const stateFile = path.join(directory, "state.json");
    fs.writeFileSync(stateFile, "", { mode: 0o600, flag: "wx" });
    tty = openTTY();
    const reporter = new Reporter(resume, tty.write, () => Math.floor(Date.now() / 1000));
    const readState = () => {
      let state;
      try {
        state = AgyState.parse(fs.readFileSync(stateFile, "utf8"));
      } catch {
        return;
      }
      if (state) reporter.show(launch.resume(state));
    };
    // Atomic statusline renames replace the inode, so watch its directory.
    watcher = fs.watch(directory, (event, filename) => {
      if (filename === null || filename.toString() === "state.json") readState();
    });
    watcher.on("error", () => {
      // Losing the watcher must not kill an interactive child; SIGCONT still rereads state.
    });
    const child = spawnChild(real, args, {
      cwd,
      env: { ...env, AGY_OSC7577_STATE: stateFile },
      stdio: "inherit",
    });
    for (const signal of ["SIGHUP", "SIGTERM"]) {
      const forward = () => child.kill(signal);
      owner.on(signal, forward);
      forwarding.push([signal, forward]);
    }
    // Ctrl-C is delivered to the whole foreground group; agy interprets it, not its parent.
    const interrupt = () => {};
    owner.on("SIGINT", interrupt);
    forwarding.push(["SIGINT", interrupt]);
    owner.on("SIGCONT", readState);
    forwarding.push(["SIGCONT", readState]);
    disarm = reporter.arm(owner);
    const outcome = await new Promise((resolve, reject) => {
      child.once("error", reject);
      child.once("exit", (code, signal) => resolve({ code, signal }));
    });
    readState();
    if (outcome.code === 0 && !outcome.signal) reporter.quit();
    else reporter.preserve();
    return outcome;
  } finally {
    disarm?.();
    for (const [signal, handler] of forwarding) owner.removeListener(signal, handler);
    watcher?.close();
    tty?.close();
    if (directory) {
      // The directory is unique to this invocation and contains no durable resume state.
      fs.rmSync(directory, { recursive: true, force: true });
    }
  }
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  const [real, ...args] = process.argv.slice(2);
  try {
    const outcome = await runAgy({
      real, args, cwd: process.cwd(), env: process.env, owner: process,
      temporaryDirectory: os.tmpdir(),
      openTTY: () => {
        const fd = fs.openSync("/dev/tty", "w");
        return { write: (report) => fs.writeSync(fd, report), close: () => fs.closeSync(fd) };
      },
    });
    if (outcome.signal) process.kill(process.pid, outcome.signal);
    else process.exitCode = outcome.code;
  } catch (error) {
    console.error(`agy: OSC 7577 wrapper: ${error.message}`);
    process.exitCode = 1;
  }
}
