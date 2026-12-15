/**
 * Opt-in checks, against a fake model endpoint so no paid model is called, that a question stop condition ends a real
 * sandboxed session at its first question form, and that a task's `bin` directory comes first on the agent's PATH.
 */
import { resolve } from "node:path";
import { afterAll, beforeAll, describe, expect, test } from "vitest";
import { runTrial } from "../../src/execution.ts";
import { applyEdits, hostGit } from "../../src/fixture.ts";
import type { FixturePlan } from "../../src/fixture.ts";
import type { ExecutionHarness, OutcomeSpec, StopCondition, Trial } from "../../src/models.ts";
import { startRealHost } from "./host.ts";

let real: Awaited<ReturnType<typeof startRealHost>>;
beforeAll(async () => {
  real = await startRealHost();
});
afterAll(async () => {
  await real?.[Symbol.asyncDispose]();
});

/** The question tool is allowed, so calling it raises a form that nobody answers. */
const harness: ExecutionHarness = { agent: "build", permissions: [] };
const git = hostGit(resolve(import.meta.dirname, "../.."));
const trial: Trial = { id: "t-question", experimentId: "real", variant: "baseline", index: 0 };
const run = (task: { plan: FixturePlan; stopCondition: StopCondition; outcome: OutcomeSpec; bin?: string; scenario?: Record<string, string>; simulationErrorPaths?: Array<string> }) =>
  runTrial(real.host, git, trial, { prompt: "Go.", harness, timeoutMs: 120_000, ...task }, AbortSignal.timeout(150_000));

const questions = [
  {
    header: "Next step",
    question: "Which way should I go?",
    options: [
      { label: "Left (Recommended)", description: "The shorter way" },
      { label: "Right", description: "The longer way" },
    ],
  },
];

describe("question stop condition", () => {
  test("interrupts the session at its first question form and records the form's questions and options", async () => {
    // The question tool waits on its form, so only the runner's interrupt can end the session.
    real.upstream.setScript([{ tool: "question", arguments: { questions } }]);
    const plan: FixturePlan = { committed: new Map([["notes.md", { content: Buffer.from("Notes\n"), executable: false }]]), uncommitted: new Map() };
    const outcome = await run({ plan, stopCondition: { kind: "question" }, outcome: { kind: "response", paths: ["notes.md"] } });

    expect(outcome).toMatchObject({ kind: "captured", files: { "notes.md": "Notes\n" }, session: { end: { kind: "asked", questions } } });
  });

  test("records the first of two forms raised in one turn", async () => {
    const second = [{ ...questions[0], header: "Later step", question: "And after that?" }];
    real.upstream.setScript([{ calls: [{ tool: "question", arguments: { questions } }, { tool: "question", arguments: { questions: second } }] }]);
    const plan: FixturePlan = { committed: new Map([["notes.md", { content: Buffer.from("Notes\n"), executable: false }]]), uncommitted: new Map() };
    const outcome = await run({ plan, stopCondition: { kind: "question" }, outcome: { kind: "response" } });

    expect(outcome).toMatchObject({ kind: "captured", session: { end: { kind: "asked", questions } } });
  });
});

/** A plain shell script, so the check needs nothing beyond the sandbox's own shell: it greets from the scenario and logs its call. */
const hello = '#!/bin/sh\ncat "$EVALS_SCENARIO/greeting.txt" > hello.txt\necho "hello $*" >> "$EVALS_ACTIONS/log.txt"\n';

describe("bin", () => {
  test("a fixture directory's executables run by name from the agent's shell, read the scenario and log to the actions directory", async () => {
    real.upstream.setScript([{ tool: "shell", arguments: { command: "hello world", description: "Say hello" } }, { text: "Done." }]);
    const plan: FixturePlan = { committed: applyEdits(new Map(), [
        { kind: "add", path: "notes.md", content: "Notes\n" },
        { kind: "add", path: ".git/tools/hello", content: hello, executable: true },
      ]), uncommitted: new Map() };
    const outcome = await run({
      plan,
      stopCondition: { kind: "completion" },
      outcome: { kind: "files", paths: ["hello.txt"], actionPaths: ["log.txt"] },
      bin: ".git/tools",
      scenario: { "greeting.txt": "Hello from the scenario\n" },
    });

    expect(outcome).toMatchObject({ kind: "captured", files: { "hello.txt": "Hello from the scenario\n", "actions/log.txt": "hello world\n" } });
  });

  test("makes the trial an error when a stand-in leaves a simulation error file", async () => {
    const unanswered = '#!/bin/sh\nmkdir -p .git/evals\necho \'{"argv":"unknown"}\' >> .git/evals/unanswered.jsonl\nexit 97\n';
    real.upstream.setScript([{ tool: "shell", arguments: { command: "stand-in", description: "Call the stand-in" } }, { text: "Done." }]);
    const plan: FixturePlan = {
      committed: applyEdits(new Map(), [
        { kind: "add", path: "notes.md", content: "Notes\n" },
        { kind: "add", path: ".git/tools/stand-in", content: unanswered, executable: true },
      ]),
      uncommitted: new Map(),
    };
    const outcome = await run({ plan, stopCondition: { kind: "completion" }, outcome: { kind: "response" }, bin: ".git/tools", simulationErrorPaths: [".git/evals/unanswered.jsonl"] });

    expect(outcome).toMatchObject({ kind: "error", error: expect.stringMatching(/simulation failed.*unanswered\.jsonl/) });
  });
});
