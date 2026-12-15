import { mkdir, mkdtemp, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { setTimeout as sleep } from "node:timers/promises";
import { afterEach, beforeEach, describe, expect, test } from "vitest";
import type { StopCondition } from "../src/models.ts";
import { runToStop } from "../src/session-runner.ts";
import type { DrivenSession, Stop } from "../src/session-runner.ts";

let dir: string;
beforeEach(async () => {
  dir = await mkdtemp(join(tmpdir(), "evals-runner-"));
});
afterEach(async () => {
  await rm(dir, { recursive: true, force: true });
});

const stop: StopCondition = { kind: "file-created", path: "sent.md" };

/**
 * A session whose prompt optionally writes the stop file and whose run lasts until it is interrupted, or ends at once
 * when `endsAlone`. `interrupt` reports whether a run was still going.
 */
function fakeSession(options: { writes: boolean; endsAlone: boolean; interruptFinds: boolean }) {
  const calls: Array<string> = [];
  const { promise: ended, resolve: end } = Promise.withResolvers<void>();
  const session: DrivenSession = {
    async prompt() {
      calls.push("prompt");
      if (options.writes) {
        await writeFile(join(dir, "sent.md"), "note");
      }
    },
    idle: () => (options.endsAlone ? Promise.resolve() : ended),
    async interrupt() {
      calls.push("interrupt");
      end();
      return options.interruptFinds;
    },
    asking: async () => null,
  };
  return { session, calls };
}

describe("runToStop", () => {
  test("interrupts the run once its stop file appears, and reports it stopped only if the interrupt ended the run", async () => {
    for (const interruptFinds of [true, false]) {
      const { session, calls } = fakeSession({ writes: true, endsAlone: false, interruptFinds });
      expect(await runToStop(stop, dir, session)).toEqual(interruptFinds ? { kind: "file-created", path: "sent.md" } : null);
      expect(calls).toEqual(["prompt", "interrupt"]);
      await rm(join(dir, "sent.md"));
    }
  });

  test("a session that goes idle by itself without the stop file is not interrupted", async () => {
    const { session, calls } = fakeSession({ writes: false, endsAlone: true, interruptFinds: true });
    expect(await runToStop(stop, dir, session)).toBeNull();
    expect(calls).toEqual(["prompt"]);
  });

  test("a directory at the stop path does not stop the session", async () => {
    const calls: Array<string> = [];
    const session: DrivenSession = {
      prompt: async () => void (await mkdir(join(dir, "sent.md"))),
      // Ends by itself after several checks for the file, so only a wrongly matched directory would interrupt it.
      idle: () => sleep(600),
      interrupt: async () => (calls.push("interrupt"), true),
      asking: async () => null,
    };
    expect(await runToStop(stop, dir, session)).toBeNull();
    expect(calls).toEqual([]);
  });

  test("refuses a stop file that exists before the prompt is sent", async () => {
    await writeFile(join(dir, "sent.md"), "stale");
    const { session, calls } = fakeSession({ writes: false, endsAlone: true, interruptFinds: true });
    await expect(runToStop(stop, dir, session)).rejects.toThrow(/exists before the session started/);
    expect(calls).toEqual([]);
  });
});

/** A session that raises a form after `formAfter` checks, or never, and whose run lasts until interrupted unless it `endsAlone`. */
function askingSession(options: { formAfter: number | null; endsAlone: boolean; interruptFinds: boolean }) {
  const calls: Array<string> = [];
  const { promise: ended, resolve: end } = Promise.withResolvers<void>();
  let checks = 0;
  const session: DrivenSession = {
    prompt: async () => void calls.push("prompt"),
    idle: () => (options.endsAlone ? sleep(600) : ended),
    async interrupt() {
      calls.push("interrupt");
      end();
      return options.interruptFinds;
    },
    // Each check after the form appears names a different call, so the stop must carry the first one seen.
    asking: async () => (options.formAfter !== null && ++checks > options.formAfter ? `call-${checks}` : null),
  };
  return { session, calls };
}

describe("runToStop with a question stop", () => {
  const question: StopCondition = { kind: "question" };

  test("interrupts the run once a question form is pending, and reports the question only if the interrupt ended the run", async () => {
    for (const interruptFinds of [true, false]) {
      const { session, calls } = askingSession({ formAfter: 2, endsAlone: false, interruptFinds });
      const expected: Stop | null = interruptFinds ? { kind: "question", callID: "call-3" } : null;
      expect(await runToStop(question, dir, session)).toEqual(expected);
      expect(calls).toEqual(["prompt", "interrupt"]);
    }
  });

  test("a session that goes idle by itself without a form is not interrupted", async () => {
    const { session, calls } = askingSession({ formAfter: null, endsAlone: true, interruptFinds: true });
    expect(await runToStop(question, dir, session)).toBeNull();
    expect(calls).toEqual(["prompt"]);
  });
});
