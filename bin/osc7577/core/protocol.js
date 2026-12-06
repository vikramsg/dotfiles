import { createHash } from "node:crypto";
import fs from "node:fs";
import path from "node:path";

export class ResumeCommand {
  constructor(argv, cwd) {
    this.argv = Object.freeze([...argv]);
    this.cwd = cwd;
    Object.freeze(this);
  }

  key() {
    return JSON.stringify([this.argv, this.cwd]);
  }
}

/** Signs OSC 7577 reports for one owner; never includes the token in a report. */
export class ProgramResume {
  // Every conforming terminal accepts commands within these protocol minimums.
  static maxBytes = 2048;
  static maxArgs = 64;

  #token;

  constructor(token, pid) {
    if (!/^[A-Za-z0-9_-]{22,64}$/.test(token)) throw new TypeError("OSC7577_TOKEN is malformed");
    if (!Number.isSafeInteger(pid) || pid <= 0) throw new TypeError("OSC 7577 owner pid must be positive");
    this.#token = token;
    this.pid = pid;
  }

  /** An unrepresentable command clears the owner rather than leaving a stale record. */
  set(command, seconds) {
    const words = [...command.argv, command.cwd];
    const program = command.argv[0];
    const representable =
      command.argv.length > 0 &&
      command.argv.length <= ProgramResume.maxArgs &&
      typeof program === "string" && program.length > 0 &&
      (program.startsWith("/") || !/[/\\:]|^-/.test(program)) &&
      typeof command.cwd === "string" && path.isAbsolute(command.cwd) &&
      words.every((word) => typeof word === "string" && word.isWellFormed() && !/[\u0000-\u001f\u007f-\u009f]/.test(word));
    if (!representable) return this.clear(seconds);
    const b64 = (text) => Buffer.from(text, "utf8").toString("base64");
    const report = this.sign(`pid=${this.pid}:time=${seconds}:argv=${command.argv.map(b64).join(",")}:cwd=${b64(command.cwd)}`);
    return Buffer.byteLength(report) <= ProgramResume.maxBytes ? report : this.clear(seconds);
  }

  clear(seconds) {
    return this.sign(`pid=${this.pid}:time=${seconds}:clear=1`);
  }

  sign(body) {
    const mac = createHash("sha256").update(`${body}:${this.#token}`).digest("hex");
    return `\x1b]7577;${body}:mac=${mac}\x1b\\`;
  }
}

/**
 * Consume and close a PID-addressed descriptor once; inherited markers leave it untouched.
 * `handoff` is "<fd>:<pid>", supplied by the OpenCode shell wrapper.
 */
export function takeHandedToken(handoff, pid) {
  const match = /^(\d+):(\d+)$/.exec(handoff ?? "");
  if (!match || Number(match[2]) !== pid) return null;
  const fd = Number(match[1]);
  // Standard input/output/error are never token handoff descriptors.
  if (!Number.isSafeInteger(fd) || fd < 3) return null;
  try {
    return fs.readFileSync(fd, "utf8").trim();
  } catch {
    return null;
  } finally {
    try {
      fs.closeSync(fd);
    } catch {
      // A failed read can mean the descriptor was already closed.
    }
  }
}
