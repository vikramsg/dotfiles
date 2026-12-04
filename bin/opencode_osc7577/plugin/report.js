// OSC 7577 (Program Resume Protocol) reports for the OpenCode TUI: the command that reopens the
// session on screen, and the signed escape sequence that tells the terminal about it.
// Spec: https://www.superlogical.com/rex/docs/build/program-resume

import { createHash } from "node:crypto";
import fs from "node:fs";
import path from "node:path";

// How this OpenCode was started, as far as a resumed one must start the same way: whether it
// auto-approves, which server it uses (null: the background service) and the folder it started in.
export class Launch {
  constructor(auto, standalone, server, cwd) {
    this.auto = auto;
    this.standalone = standalone;
    this.server = server;
    this.cwd = cwd;
  }

  // From OpenCode's arguments after the program, read the way its CLI reads them: a boolean flag
  // is `--auto`, `--auto=<value>` or `--no-auto`, and the last one wins. Null when a resumed
  // OpenCode couldn't start the same way: a password for an explicit `--server` stays in the
  // environment, which the resume command doesn't carry.
  static parse(args, cwd, environment) {
    const on = { auto: false, yolo: false, "dangerously-skip-permissions": false, standalone: false };
    let server = null;
    for (let i = 0; i < args.length; i++) {
      const arg = args[i];
      // The rest are positional, such as a folder named like a flag.
      if (arg === "--") break;
      // Flags that take a value: skip it, so it isn't read as a flag.
      if (arg === "-s") {
        i++;
        continue;
      }
      const flag = /^--(no-)?([a-z-]+)(?:=(.*))?$/s.exec(arg);
      if (!flag) continue;
      const [, negated, name, value] = flag;
      if (name in on) on[name] = !negated && (value === undefined || ["true", "1", "y", "yes", "on"].includes(value.toLowerCase()));
      else if (name === "server" && !negated) server = value ?? args[++i] ?? "";
      else if (value === undefined && ["session", "prompt", "log-level", "completions"].includes(name)) i++;
    }
    if (server !== null && (environment.OPENCODE_PASSWORD || environment.OPENCODE_SERVER_PASSWORD)) return null;
    return new Launch(on.auto || on.yolo || on["dangerously-skip-permissions"], on.standalone, server, cwd);
  }

  flags() {
    return [...(this.auto ? ["--auto"] : []), ...(this.standalone ? ["--standalone"] : []), ...(this.server !== null ? ["--server", this.server] : [])];
  }
}

// What `opencode --session <id>` runs again after a restart. By name, so it finds this package's
// wrapper first on PATH and the resumed OpenCode gets its new terminal's token the same way; once
// the wrapper is gone, the same command still starts OpenCode.
export class ResumeCommand {
  static program = "opencode";

  constructor(argv, cwd) {
    this.argv = argv;
    this.cwd = cwd;
  }

  // The command for `sessionID`, started the way this OpenCode was (`launch`). It runs in the
  // session's folder, except with an explicit `--server`: that folder is on the server's
  // machine, which may not be this one, so it runs where OpenCode was started.
  static forSession(sessionID, sessionDirectory, launch) {
    const cwd = launch.server !== null ? launch.cwd : sessionDirectory;
    return new ResumeCommand([ResumeCommand.program, ...launch.flags(), "--session", sessionID], cwd);
  }

  key() {
    return JSON.stringify([this.argv, this.cwd]);
  }
}

// Signs reports for one OpenCode process with its terminal's token.
export class ProgramResume {
  // The protocol's minimums, which every terminal accepts.
  static maxBytes = 2048;
  static maxArgs = 64;

  constructor(token, pid) {
    if (!/^[A-Za-z0-9_-]{22,64}$/.test(token)) throw new TypeError("OSC7577_TOKEN is malformed");
    this.token = token;
    this.pid = pid;
  }

  // The report that registers `command`, or a clear when the protocol can't carry it, so the
  // terminal doesn't resume an earlier command in its place.
  set(command, seconds) {
    const words = [...command.argv, command.cwd];
    const representable =
      command.argv.length > 0 &&
      command.argv.length <= ProgramResume.maxArgs &&
      // A bare command name, looked up on PATH at resume, or an absolute path; never an option.
      (command.argv[0].startsWith("/") || !/[/]|^-/.test(command.argv[0])) &&
      path.isAbsolute(command.cwd) &&
      words.every((word) => !/[\u0000-\u001f\u007f-\u009f]/.test(word));
    if (!representable) return this.clear(seconds);
    const b64 = (text) => Buffer.from(text, "utf8").toString("base64");
    const report = this.sign(`pid=${this.pid}:time=${seconds}:argv=${command.argv.map(b64).join(",")}:cwd=${b64(command.cwd)}`);
    return Buffer.byteLength(report) <= ProgramResume.maxBytes ? report : this.clear(seconds);
  }

  clear(seconds) {
    return this.sign(`pid=${this.pid}:time=${seconds}:clear=1`);
  }

  sign(body) {
    const mac = createHash("sha256").update(`${body}:${this.token}`).digest("hex");
    return `\x1b]7577;${body}:mac=${mac}\x1b\\`;
  }
}

// The token the wrapper, bin/opencode, handed this process (`pid`) on a file descriptor, read
// once and closed. `handoff` is its OPENCODE_OSC7577_FD, "<fd>:<pid>"; a different pid means the variable
// was inherited without the descriptor, and the descriptor with that number is someone else's.
// Null when there is none: OpenCode was started some other way, or the terminal doesn't support
// resume.
export function takeHandedToken(handoff, pid) {
  const match = /^(\d+):(\d+)$/.exec(handoff ?? "");
  if (!match || Number(match[2]) !== pid) return null;
  const fd = Number(match[1]);
  try {
    return fs.readFileSync(fd, "utf8").trim();
  } catch {
    return null;
  } finally {
    try {
      fs.closeSync(fd);
    } catch {
      // Already closed.
    }
  }
}
