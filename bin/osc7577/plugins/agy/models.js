import path from "node:path";
import { ResumeCommand } from "../../core/protocol.js";

export class AgyLaunch {
  constructor(flags, cwd) {
    this.flags = Object.freeze(flags);
    this.cwd = cwd;
  }

  static parse(args, cwd, env) {
    const flags = [];
    const persistentValues = ["model", "effort", "mode", "agent", "add-dir", "project"];
    const persistentBooleans = ["sandbox", "dangerously-skip-permissions", "remote-agent", "remote-control"];
    const oneShotValues = ["resume", "conversation", "prompt-interactive", "settings", "log-file",
      "output-format", "input-format", "json-schema", "print-timeout", "print", "prompt"];
    for (let i = 0; i < args.length; i++) {
      const arg = args[i];
      if (arg === "--") break;
      if (["-r", "-i", "-p"].includes(arg)) {
        i++;
        continue;
      }
      const match = /^--([a-z-]+)(?:=(.*))?$/s.exec(arg);
      if (!match) continue;
      const [, name, value] = match;
      if (persistentValues.includes(name)) {
        if (value !== undefined) flags.push(arg);
        else if (i + 1 < args.length) flags.push(arg, args[++i]);
      } else if (persistentBooleans.includes(name)) flags.push(arg);
      else if (oneShotValues.includes(name) && value === undefined) i++;
    }
    // Environment values are intentionally not serialized: OSC 7577 carries argv/cwd only.
    return new AgyLaunch(flags, cwd);
  }

  resume(state) {
    if (state.kind === "home") return null;
    return new ResumeCommand(["agy", ...this.flags, "--conversation", state.conversationID], state.cwd);
  }
}

export class AgyState {
  /** Null is malformed input, not a home screen; only an explicit empty ID clears. */
  static parse(json) {
    let value;
    try {
      value = JSON.parse(json);
    } catch {
      return null;
    }
    if (!value || typeof value !== "object" || typeof value.conversation_id !== "string") return null;
    if (value.conversation_id === "") return new AgyState("home");
    if (typeof value.cwd !== "string" || !path.isAbsolute(value.cwd)) return null;
    return new AgyState("conversation", value.conversation_id, value.cwd);
  }

  constructor(kind, conversationID, cwd) {
    this.kind = kind;
    if (kind === "conversation") {
      this.conversationID = conversationID;
      this.cwd = cwd;
    }
    Object.freeze(this);
  }
}
