// OSC 7577 (Program Resume Protocol) reports for the OpenCode TUI: the command that reopens the
// session on screen, and the signed escape sequence that tells the terminal about it.
// Spec: https://www.superlogical.com/rex/docs/build/program-resume

import { createHash } from "node:crypto";
import fs from "node:fs";
import path from "node:path";

// What `opencode-osc7577 --session <id>` runs again after a restart: the wrapper, so the
// resumed OpenCode hands its new terminal's token over the same way.
export class ResumeCommand {
  static program = "opencode-osc7577";

  constructor(argv, cwd) {
    this.argv = argv;
    this.cwd = cwd;
  }

  // The command for `sessionID`, keeping the launch flags that change how OpenCode connects or
  // approves (`launch.args` is OpenCode's argv after the program). It runs in the session's
  // folder, except with an explicit `--server`: that folder is on the server's machine, which
  // may not be this one, so it runs where OpenCode was started (`launch.cwd`). Null when the
  // command can't be resumed: a password for an explicit `--server` stays in the environment,
  // and the resumed OpenCode starts without it.
  static forSession(sessionID, sessionDirectory, launch, environment) {
    let auto = false;
    let standalone = false;
    let server = null;
    for (let i = 0; i < launch.args.length; i++) {
      const arg = launch.args[i];
      // The rest are positional, such as a folder named like a flag.
      if (arg === "--") break;
      if (["--auto", "--yolo", "--dangerously-skip-permissions"].includes(arg)) auto = true;
      else if (arg === "--standalone") standalone = true;
      else if (arg === "--server") server = launch.args[++i] ?? "";
      else if (arg.startsWith("--server=")) server = arg.slice("--server=".length);
      // Flags that take a value: skip the value too, so it isn't read as a flag.
      else if (["--session", "-s", "--prompt", "--log-level"].includes(arg)) i++;
    }
    if (server !== null && (environment.OPENCODE_PASSWORD || environment.OPENCODE_SERVER_PASSWORD)) return null;
    const flags = [...(auto ? ["--auto"] : []), ...(standalone ? ["--standalone"] : []), ...(server !== null ? ["--server", server] : [])];
    const cwd = server !== null ? launch.cwd : sessionDirectory;
    return new ResumeCommand([ResumeCommand.program, ...flags, "--session", sessionID], cwd);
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

// The token `opencode-osc7577` handed this process (`pid`) on a file descriptor, read once and
// closed. `handoff` is its OPENCODE_OSC7577_FD, "<fd>:<pid>"; a different pid means the variable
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
