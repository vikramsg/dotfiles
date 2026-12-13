import { mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterEach, beforeEach, describe, expect, test } from "vitest";
import type { SessionHost } from "../src/environment.ts";
import { judgeOutcome, judgePrompt, judgmentCostUSD, parseVerdict } from "../src/judgment.ts";
import { SessionRequest } from "../src/models.ts";
import type { Rubric, SessionReport } from "../src/models.ts";

const rubric: Rubric = {
  task: "Grade the README.",
  materials: "The change.",
  checks: [
    { id: "good", question: "Is it good?", required: true },
    { id: "short", question: "Is it short?", required: false },
  ],
  example: "A good README.",
};

describe("judge", () => {
  test("the prompt holds every check and the submission but not the context change", () => {
    const prompt = judgePrompt(rubric, { files: { "README.md": "Final docs" }, response: "done" });
    expect(prompt).toContain("Final docs");
    expect(rubric.checks.every((check) => prompt.includes(check.question))).toBe(true);
    expect(prompt).not.toContain("Write for readers.");
  });

  test("accepts a verdict that answers exactly the rubric's checks", () => {
    const reply = 'Here: {"checks": {"good": {"passed": true, "reason": "r"}, "short": {"passed": false, "reason": "r"}}}';
    expect(parseVerdict(rubric, reply).good?.passed).toBe(true);
    expect(() => parseVerdict(rubric, '{"checks": {"good": {"passed": true, "reason": "r"}}}')).toThrow(/not good, short/);
  });
});

const valid = '{"checks": {"good": {"passed": true, "reason": "r"}, "short": {"passed": true, "reason": "r"}}}';
const malformed = '{"checks": {"good": {"passed": true "reason": "r"}}}';

let dir: string;
beforeEach(async () => {
  dir = await mkdtemp(join(tmpdir(), "evals-judge-"));
});
afterEach(async () => {
  await rm(dir, { recursive: true, force: true });
});

/** A host whose sandbox answers each judge session with the next scripted reply, or fails the runner for `null`. */
function scriptedHost(replies: Array<string | null>) {
  const prompts: Array<string> = [];
  const host: SessionHost = {
    model: { upstream: "https://elsewhere.example/v1", providerID: "azure", id: "model", variant: "high", providerSettings: {}, modelSettings: {} },
    sandbox: {
      async run(_policy, argv) {
        const request = SessionRequest.parse(JSON.parse(await readFile(argv.at(-1)!, "utf8")));
        prompts.push(request.prompt);
        const reply = replies[prompts.length - 1];
        if (reply === null || reply === undefined) {
          return { exitCode: 1, stderr: "runner failed" };
        }
        const report: SessionReport = { response: reply, end: { kind: "finished", outcome: "succeeded" }, models: [], filesRead: [], costUSD: 0.25, tokens: { input: 1, output: 1, reasoning: 0 } };
        await writeFile(join(request.state, "report.json"), JSON.stringify(report));
        return { exitCode: 0, stderr: "" };
      },
      async [Symbol.asyncDispose]() {},
    },
    relay: { url: "http://127.0.0.1:1/v1", issueToken: () => "t", revokeToken: () => {} },
    allowedHosts: [],
    runtime: { node: "/node", packageRoot: "/evals" },
    sessionsRoot: dir,
  };
  const judge = () => judgeOutcome(host, { agent: "judge" }, rubric, "blind-1", { files: { "README.md": "Docs" }, response: "done" }, { timeoutMs: 10_000, signal: new AbortController().signal });
  return { judge, prompts, host };
}

describe("judgeOutcome", () => {
  test("a valid first reply is scored and records no invalid replies", async () => {
    const { judge, prompts } = scriptedHost([valid]);
    const judgment = await judge();
    expect(judgment.kind).toBe("scored");
    expect("invalidReplies" in judgment).toBe(false);
    expect(prompts).toHaveLength(1);
  });

  test("an invalid reply is judged once more in a fresh session, kept, and counted in the cost", async () => {
    const { judge, prompts } = scriptedHost([malformed, valid]);
    const judgment = await judge();
    expect(judgment).toMatchObject({ kind: "scored", checks: { good: { passed: true } }, invalidReplies: [{ session: { response: malformed } }] });
    expect(prompts).toEqual([prompts[0], prompts[0]]);
    expect(judgmentCostUSD(judgment)).toBe(0.5);
  });

  test("a second invalid reply gives an error judgment with both replies, and no third session", async () => {
    const { judge, prompts } = scriptedHost([malformed, "no JSON here", valid]);
    const judgment = await judge();
    expect(judgment).toMatchObject({ kind: "error", invalidReplies: [{ session: { response: malformed } }, { session: { response: "no JSON here" } }] });
    expect(prompts).toHaveLength(2);
    expect(judgmentCostUSD(judgment)).toBe(0.5);
  });

  test("the retry shares the judgment's time limit with the first session", async () => {
    const { host } = scriptedHost([]);
    const abortedAtStart: Array<boolean> = [];
    host.sandbox.run = async (_policy, argv, _env, signal) => {
      const request = SessionRequest.parse(JSON.parse(await readFile(argv.at(-1)!, "utf8")));
      abortedAtStart.push(signal.aborted);
      // The first session uses up the time limit, then still writes an invalid reply.
      if (!signal.aborted) {
        await new Promise((resolve) => {
          signal.addEventListener("abort", resolve, { once: true });
        });
      }
      const report: SessionReport = { response: malformed, end: { kind: "finished", outcome: "succeeded" }, models: [], filesRead: [], costUSD: 0, tokens: { input: 1, output: 1, reasoning: 0 } };
      await writeFile(join(request.state, "report.json"), JSON.stringify(report));
      return { exitCode: 0, stderr: "" };
    };
    await judgeOutcome(host, { agent: "judge" }, rubric, "blind-1", { files: {}, response: "done" }, { timeoutMs: 50, signal: new AbortController().signal });
    expect(abortedAtStart).toEqual([false, true]);
  });

  test("a failed judge session is an error judgment and is not retried", async () => {
    const { judge, prompts } = scriptedHost([null, valid]);
    const judgment = await judge();
    expect(judgment).toMatchObject({ kind: "error", error: expect.stringMatching(/runner failed/) });
    expect(prompts).toHaveLength(1);
  });
});
