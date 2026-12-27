import { mkdir, mkdtemp, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { setTimeout as sleep } from "node:timers/promises";
import { afterEach, beforeEach, describe, expect, test } from "vitest";
import type { AskedQuestion, StopCondition } from "../src/models.ts";
import { reportedRead, runSessionFile, runToStop, workspacePath } from "../src/session-runner.ts";
import type { DrivenSession } from "../src/session-runner.ts";
import { prepareSessionAuth } from "../src/session-auth.ts";

let dir: string;

test("reports current and legacy tool arguments, omitting incomplete streamed input", () => {
  expect(reportedRead("read", { filePath: join(dir, "one") }, dir)).toBe("one");
  expect(reportedRead("read", { path: "two" }, dir)).toBe("two");
  expect(reportedRead("skill", { name: "agent-eval" }, dir)).toBe("skill:agent-eval");
  expect(reportedRead("skill", { id: "legacy" }, dir)).toBe("skill:legacy");
  expect(reportedRead("read", '{"path":', dir)).toBeUndefined();
});

test("rejects a request that pairs a subscription token with the wrong model without echoing it", async () => {
  const request = join(dir, "request.json");
  await writeFile(request, JSON.stringify({
    workspace: dir, state: dir, agent: "build", permissions: [], seed: [], prompt: "",
    stopCondition: { kind: "completion" },
    launch: { kind: "subscription", model: { providerID: "azure", id: "m", variant: "low" }, config: {}, token: "secret-token", executable: "/claude" },
  }));
  const run = runSessionFile(request);
  await expect(run).rejects.toThrow("invalid session request");
  await expect(run).rejects.not.toThrow("secret-token");
});

test("sets the subscription environment only for a subscription session", () => {
  const env: NodeJS.ProcessEnv = {};
  prepareSessionAuth({ kind: "configured", model: { providerID: "azure", id: "m", variant: "low" }, config: {} }, env, dir);
  expect(env).toEqual({});
  prepareSessionAuth({
    kind: "subscription", model: { providerID: "claude-agent", id: "opus", variant: "low" },
    config: {}, token: "fake-token", executable: "/claude",
  }, env, dir);
  expect(env).toEqual({
    CLAUDE_CODE_OAUTH_TOKEN: "fake-token", OPENCODE_CLAUDE_PATH: "/claude",
    CLAUDE_CODE_TMPDIR: dir, CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC: "1",
  });
});
beforeEach(async () => {
  dir = await mkdtemp(join(tmpdir(), "evals-runner-"));
});
afterEach(async () => {
  await rm(dir, { recursive: true, force: true });
});

const stop: StopCondition = { kind: "file-created", path: "sent.md" };

const question: AskedQuestion = { header: "Target", question: "Which deployment?", options: [{ label: "staging" }], multiple: false, custom: true };

/**
 * A session whose prompt optionally writes the stop file or raises a question, and whose run lasts until it is
 * interrupted, or ends at once when `endsAlone`. `interrupt` reports whether a run was still going.
 */
function fakeSession(options: { writes: boolean; endsAlone: boolean; interruptFinds: boolean; asks?: boolean }) {
  let asked = false;
  const calls: Array<string> = [];
  const { promise: ended, resolve: end } = Promise.withResolvers<void>();
  const session: DrivenSession = {
    async prompt() {
      calls.push("prompt");
      if (options.writes) {
        await writeFile(join(dir, "sent.md"), "note");
      }
      asked = options.asks ?? false;
    },
    idle: () => (options.endsAlone ? Promise.resolve() : ended),
    async interrupt() {
      calls.push("interrupt");
      end();
      return options.interruptFinds;
    },
    questions: async () => (asked ? [question] : null),
  };
  return { session, calls };
}

describe("runToStop", () => {
  test("interrupts the run once its stop file appears, and reports it stopped only if the interrupt ended the run", async () => {
    for (const interruptFinds of [true, false]) {
      const { session, calls } = fakeSession({ writes: true, endsAlone: false, interruptFinds });
      expect(await runToStop(stop, dir, session)).toEqual(interruptFinds ? { kind: "stopped", path: "sent.md" } : null);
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
      questions: async () => null,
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

  test("interrupts the run at the agent's first question and returns its questions", async () => {
    const { session, calls } = fakeSession({ writes: false, endsAlone: false, interruptFinds: true, asks: true });
    expect(await runToStop({ kind: "question" }, dir, session)).toEqual({ kind: "asked", questions: [question] });
    expect(calls).toEqual(["prompt", "interrupt"]);
  });
});

describe("workspacePath", () => {
  test("reports a read path relative to the workspace, whether the tool got it relative or absolute", () => {
    expect(workspacePath("/tmp/session/workspace", "docs/a.md")).toBe("docs/a.md");
    expect(workspacePath("/tmp/session/workspace", "/tmp/session/workspace/docs/a.md")).toBe("docs/a.md");
    expect(workspacePath("/tmp/session/workspace", "../upstream/x/HEAD")).toBe("../upstream/x/HEAD");
  });
});
