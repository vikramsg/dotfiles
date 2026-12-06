import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { EventEmitter } from "node:events";
import { createHash } from "node:crypto";

export function temporary(t) {
  const root = fs.existsSync("/private/tmp/opencode") ? "/private/tmp/opencode" : os.tmpdir();
  const directory = fs.mkdtempSync(path.join(root, "osc7577-test-"));
  t.after(() => fs.rmSync(directory, { recursive: true, force: true }));
  return directory;
}

export class TestProcess extends EventEmitter {
  constructor(pid = 4242) {
    super();
    this.pid = pid;
    this.killed = [];
  }

  kill(pid, signal) {
    this.killed.push([pid, signal]);
  }
}

export function decode(report, token) {
  const body = report.slice("\x1b]7577;".length, -"\x1b\\".length);
  const [unsigned, mac] = body.split(":mac=");
  if (mac !== createHash("sha256").update(`${unsigned}:${token}`).digest("hex")) throw new Error("Invalid report MAC");
  const fields = Object.fromEntries(unsigned.split(":").map((part) => {
    const index = part.indexOf("=");
    return [part.slice(0, index), part.slice(index + 1)];
  }));
  if (fields.argv) fields.argv = fields.argv.split(",").map((word) => Buffer.from(word, "base64").toString("utf8"));
  if (fields.cwd) fields.cwd = Buffer.from(fields.cwd, "base64").toString("utf8");
  return fields;
}
