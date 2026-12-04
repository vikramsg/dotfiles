// TEMPORARY: deprecated as soon as the installed OpenCode reports OSC 7577 itself
// (anomalyco/opencode#66586). Then delete bin/opencode_osc7577; see its README.
//
// Tells the terminal, through OSC 7577, how to reopen the session on screen: herdr-core runs
// `opencode --session <id>` again after a reboot, a crash or a core stop. Reports follow
// the session shown, working or idle, and clear when the TUI shows no session or the user quits.
// SIGHUP, SIGTERM and crashes keep the report, since that is when the terminal needs it.

import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { createEffect, createRoot } from "solid-js";
import { Launch, ProgramResume, ResumeCommand, takeHandedToken } from "./report.js";

// Writes this process's reports to its terminal, newest wish only, between frames.
class Reporter {
  constructor(resume, tty, renderer) {
    this.resume = resume;
    this.tty = tty;
    this.renderer = renderer;
    this.wanted = null; // the command to report, or null to have none
    this.sent = null; // key() of what the terminal holds; null: nothing
    this.flushing = false;
    this.signaled = false;
  }

  show(command) {
    this.wanted = command;
    if (!this.flushing) this.flush();
  }

  // Report again, as after `fg`: another program may have replaced the record meanwhile.
  refresh() {
    this.sent = undefined;
    this.show(this.wanted);
  }

  async flush() {
    this.flushing = true;
    try {
      while ((this.wanted?.key() ?? null) !== this.sent) {
        const command = this.wanted;
        // OpenTUI writes frames to the same terminal; a report written mid-frame could split one
        // of its escape sequences.
        await this.renderer.idle();
        if (command !== this.wanted) continue;
        this.write(command);
      }
    } catch {
      // The terminal or renderer is gone: there is nothing left to tell.
    } finally {
      this.flushing = false;
    }
  }

  write(command) {
    const seconds = Math.floor(Date.now() / 1000);
    fs.writeSync(this.tty, command ? this.resume.set(command, seconds) : this.resume.clear(seconds));
    this.sent = command?.key() ?? null;
  }

  // The plugin was turned off or is reloading: nothing reports the session from here on, so it
  // shouldn't come back. A reload shows it again before the clear goes out. A terminal going
  // down keeps the record.
  detach() {
    if (!this.signaled) this.show(null);
  }

  // The user quit: the session shouldn't come back.
  quit() {
    if (this.sent !== null) this.write(null);
  }
}

// One per OpenCode process, kept for a reloaded copy of the plugin: the token can be read only once.
function processState() {
  return (globalThis[Symbol.for("dotfiles.opencode-osc7577")] ??= { reporter: undefined, reminding: false });
}

// When OpenCode exits, after its own exit output (`Session`, `Continue`), says where this temporary
// package is and how to remove it. Written to stdout, the stream that output went to, so it comes
// after it, and synchronously: the process ends right after this handler.
function remindOnExit() {
  const state = processState();
  if (state.reminding) return;
  state.reminding = true;
  const root = path.dirname(path.dirname(fs.realpathSync(fileURLToPath(import.meta.url))));
  const text =
    `opencode: \`opencode\` here is the temporary OSC 7577 wrapper ${path.join(root, "bin", "opencode")}.\n` +
    `  Remove it once OpenCode reports OSC 7577 itself (anomalyco/opencode#66586): \`just --justfile ${path.resolve(root, "..", "..", "justfile")} opencode-osc7577-cleanup\` lists the steps.\n`;
  process.on("exit", () => {
    try {
      fs.writeSync(1, text);
    } catch {
      // The terminal is already gone.
    }
  });
}

// Signal and exit handlers, once per process.
function arm(reporter) {
  for (const signal of ["SIGHUP", "SIGTERM"]) {
    const mark = () => {
      reporter.signaled = true;
      // Alone, this listener would keep the signal from ending the process: end it the default way.
      if (process.listenerCount(signal) === 1) {
        process.removeListener(signal, mark);
        process.kill(process.pid, signal);
      }
    };
    process.prependListener(signal, mark);
  }
  process.on("SIGCONT", () => reporter.refresh());
  process.on("exit", (code) => {
    // Exit 0 is the user quitting; anything else is a crash, which stays resumable.
    if (code !== 0 || reporter.signaled) return;
    try {
      reporter.quit();
    } catch {
      // The terminal is already gone.
    }
  });
}

function start(context) {
  const state = processState();
  if (state.reporter) return state.reporter;
  // None when OpenCode didn't start through the wrapper. Then a token, if the terminal gave one,
  // is in the environment OpenCode gives agent commands, and resume stays off.
  const token = takeHandedToken(process.env.OPENCODE_OSC7577_FD, process.pid);
  delete process.env.OPENCODE_OSC7577_FD;
  if (!token) return undefined;
  state.reporter = new Reporter(new ProgramResume(token, process.pid), fs.openSync("/dev/tty", "w"), context.renderer);
  arm(state.reporter);
  return state.reporter;
}

export default {
  id: "dotfiles.opencode-osc7577",
  setup(context) {
    remindOnExit();
    const reporter = start(context);
    const launch = Launch.parse(process.argv.slice(2), process.cwd(), process.env);
    if (!reporter || !launch) return undefined;
    return createRoot((dispose) => {
      createEffect(() => {
        const route = context.ui.router.current();
        const sessionID = route?.type === "session" ? route.sessionID : undefined;
        // Until the session's folder is known, report nothing rather than the previous session.
        const directory = sessionID ? context.data.session.get(sessionID)?.location?.directory : undefined;
        reporter.show(directory ? ResumeCommand.forSession(sessionID, directory, launch) : null);
      });
      return () => {
        dispose();
        reporter.detach();
      };
    });
  },
};
