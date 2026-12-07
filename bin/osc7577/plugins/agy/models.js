import path from "node:path";
import { ResumeCommand } from "../../core/protocol.js";

export class AgyLaunch {
  constructor(args, tokens) {
    this.originalArgs = Object.freeze([...args]);
    this.tokens = Object.freeze(tokens);
  }

  static parse(args) {
    if (!Array.isArray(args) || !args.every((arg) => typeof arg === "string" && !arg.includes("\0"))) {
      throw new TypeError("agy launch arguments must be strings without null bytes");
    }
    const tokens = [];
    const persistentValues = ["model", "effort", "mode", "agent", "add-dir", "project"];
    const persistentBooleans = ["sandbox", "dangerously-skip-permissions", "remote-agent", "remote-control"];
    const transientValues = ["conversation", "prompt-interactive", "settings", "log-file",
      "output-format", "input-format", "json-schema", "print-timeout", "print"];
    const aliases = { r: "conversation", resume: "conversation", i: "prompt-interactive", c: "continue",
      p: "print", prompt: "print" };
    for (let i = 0; i < args.length; i++) {
      const arg = args[i];
      // Go stops flag parsing at -- or the first positional argument.
      if (arg === "--" || !arg.startsWith("-") || arg === "-") {
        // Rex otherwise extracts flag-shaped words from Go's positional tail.
        tokens.push(new AgyLiteral(arg === "--" ? args.slice(i) : ["--", ...args.slice(i)]));
        break;
      }
      const match = /^--?([a-z-]+)(?:=(.*))?$/s.exec(arg);
      if (!match) {
        tokens.push(new AgyLiteral([arg]));
        continue;
      }
      const name = aliases[match[1]] ?? match[1];
      const value = match[2];
      if (persistentValues.includes(name) || transientValues.includes(name)) {
        if (value !== undefined) tokens.push(new AgyValueOption(name, value, persistentValues.includes(name)));
        else if (i + 1 < args.length) tokens.push(new AgyValueOption(name, args[++i], persistentValues.includes(name)));
        else tokens.push(new AgyInvalidOption([arg]));
      } else if (persistentBooleans.includes(name) || ["continue", "new-project"].includes(name)) {
        tokens.push(AgyBooleanOption.parse(name, value, persistentBooleans.includes(name), arg));
      } else tokens.push(new AgyLiteral([arg]));
    }
    return new AgyLaunch(args, tokens);
  }

  static fromProcess(args, handoff, pid) {
    if (handoff === undefined) return AgyLaunch.parse(args);
    let data;
    try { data = JSON.parse(handoff); } catch { throw new TypeError("agy original-argv handoff is malformed"); }
    if (!data || data.pid !== pid) throw new TypeError("agy original-argv handoff has the wrong owner");
    const launch = AgyLaunch.parse(data.args);
    if (JSON.stringify(launch.argv) !== JSON.stringify(args)) {
      throw new TypeError("agy original-argv handoff does not match process arguments");
    }
    return launch;
  }

  get argv() {
    return this.tokens.flatMap((token) => token.argv());
  }

  handoff(pid) {
    return JSON.stringify({ pid, args: this.originalArgs });
  }

  resume(state) {
    const flags = this.tokens.map((token) => token.resumeArgv());
    if (state.kind === "home" || flags.includes(null)) return null;
    return new ResumeCommand(["agy", "--conversation", state.conversationID, ...flags.flat()], state.cwd);
  }
}

class AgyValueOption {
  constructor(name, value, persistent) {
    this.name = name;
    this.value = value;
    this.persistent = persistent;
    Object.freeze(this);
  }

  argv() {
    return [`--${this.name}`, this.value];
  }

  resumeArgv() {
    return this.persistent ? this.argv() : [];
  }
}

class AgyBooleanOption {
  static parse(name, value, persistent, original) {
    if (value === undefined || ["1", "t", "T", "TRUE", "true", "True"].includes(value)) {
      return new AgyBooleanOption(name, true, persistent);
    }
    if (["0", "f", "F", "FALSE", "false", "False"].includes(value)) {
      return new AgyBooleanOption(name, false, persistent);
    }
    return new AgyInvalidOption([original]);
  }

  constructor(name, value, persistent) {
    this.name = name;
    this.value = value;
    this.persistent = persistent;
    Object.freeze(this);
  }

  argv() {
    return [`--${this.name}=${this.value}`];
  }

  resumeArgv() {
    return this.persistent ? this.argv() : [];
  }
}

class AgyLiteral {
  constructor(args) {
    this.args = Object.freeze([...args]);
    Object.freeze(this);
  }

  argv() {
    return [...this.args];
  }

  resumeArgv() {
    return [];
  }
}

class AgyInvalidOption extends AgyLiteral {
  resumeArgv() {
    return null;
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
