import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { createEffect, createRoot } from "solid-js";
import { ProgramResume, takeHandedToken } from "../../core/protocol.js";
import { Reporter } from "../../core/tty.js";
import { OpenCodeLaunch } from "./models.js";

// A plugin reload cannot consume FD 3 again; the reporter belongs to the process.
function processState() {
  return (globalThis[Symbol.for("dotfiles.osc7577.opencode")] ??= { reporter: undefined, reminding: false });
}

function remindOnExit() {
  const state = processState();
  if (state.reminding) return;
  state.reminding = true;
  const root = path.resolve(path.dirname(fs.realpathSync(fileURLToPath(import.meta.url))), "../..");
  const text =
    `opencode: temporary OSC 7577 wrapper ${path.join(root, "plugins/opencode/bin/opencode")}.\n` +
    `  Once OpenCode reports OSC 7577 natively, \`just --justfile ${path.join(root, "justfile")} retire-opencode\` lists removal steps.\n`;
  process.on("exit", () => {
    try {
      fs.writeSync(1, text);
    } catch {
      // Exit output cannot be delivered to a lost terminal.
    }
  });
}

function start(context) {
  const state = processState();
  if (state.reporter) {
    state.reporter.beforeWrite = () => context.renderer.idle();
    return state.reporter;
  }
  const token = takeHandedToken(process.env.OPENCODE_OSC7577_FD, process.pid);
  delete process.env.OPENCODE_OSC7577_FD;
  if (!token) return undefined;
  const resume = new ProgramResume(token, process.pid);
  const tty = fs.openSync("/dev/tty", "w");
  state.reporter = new Reporter(resume, (report) => fs.writeSync(tty, report),
    () => Math.floor(Date.now() / 1000), () => context.renderer.idle());
  state.reporter.arm(process);
  // Registered after the reporter's synchronous exit clear.
  process.on("exit", () => fs.closeSync(tty));
  return state.reporter;
}

export default {
  id: "dotfiles.osc7577.opencode",
  setup(context) {
    remindOnExit();
    const reporter = start(context);
    const launch = OpenCodeLaunch.parse(process.argv.slice(2), process.cwd(), process.env);
    if (!reporter) return undefined;
    if (!launch) {
      reporter.detach();
      return undefined;
    }
    return createRoot((dispose) => {
      createEffect(() => {
        const route = context.ui.router.current();
        const sessionID = route?.type === "session" ? route.sessionID : undefined;
        const directory = sessionID ? context.data.session.get(sessionID)?.location?.directory : undefined;
        reporter.show(directory ? launch.resume(sessionID, directory) : null);
      });
      return () => {
        dispose();
        reporter.detach();
      };
    });
  },
};
