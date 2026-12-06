import { ResumeCommand } from "../../core/protocol.js";

export class OpenCodeLaunch {
  constructor(auto, standalone, server, cwd) {
    this.auto = auto;
    this.standalone = standalone;
    this.server = server;
    this.cwd = cwd;
  }

  /** Null for an explicit server whose password cannot travel in a resume command. */
  static parse(args, cwd, environment) {
    const on = { auto: false, yolo: false, "dangerously-skip-permissions": false, standalone: false };
    let server = null;
    for (let i = 0; i < args.length; i++) {
      const arg = args[i];
      if (arg === "--") break;
      if (arg === "-s") {
        i++;
        continue;
      }
      const flag = /^--(no-)?([a-z-]+)(?:=(.*))?$/s.exec(arg);
      if (!flag) continue;
      const [, negated, name, value] = flag;
      if (Object.hasOwn(on, name)) on[name] = !negated && (value === undefined || ["true", "1", "y", "yes", "on"].includes(value.toLowerCase()));
      else if (name === "server" && !negated) server = value ?? args[++i] ?? "";
      else if (value === undefined && ["session", "prompt", "log-level", "completions"].includes(name)) i++;
    }
    if (server !== null && (environment.OPENCODE_PASSWORD || environment.OPENCODE_SERVER_PASSWORD)) return null;
    return new OpenCodeLaunch(on.auto || on.yolo || on["dangerously-skip-permissions"], on.standalone, server, cwd);
  }

  resume(sessionID, sessionDirectory) {
    // An explicit server's session directory may be on another machine.
    const cwd = this.server !== null ? this.cwd : sessionDirectory;
    return new ResumeCommand([
      "opencode",
      ...(this.auto ? ["--auto"] : []),
      ...(this.standalone ? ["--standalone"] : []),
      ...(this.server !== null ? ["--server", this.server] : []),
      "--session", sessionID,
    ], cwd);
  }
}
