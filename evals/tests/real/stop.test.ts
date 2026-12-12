/**
 * Opt-in checks that a stop condition ends a real sandboxed session, against a fake model endpoint so no paid model is
 * called. They use the handoff brief scope experiment's fixture, so the fake handoff CLI runs through uv in the sandbox.
 */
import { resolve } from "node:path";
import { afterAll, beforeAll, describe, expect, test } from "vitest";
import load from "../../experiments/handoff-brief-scope/experiment.ts";
import { runTrial } from "../../src/execution.ts";
import { hostGit, planFixture, readTree } from "../../src/fixture.ts";
import type { FixturePlan } from "../../src/fixture.ts";
import { Definition } from "../../src/models.ts";
import type { FixedExecution, Trial } from "../../src/models.ts";
import { harness, startRealHost } from "./host.ts";

let real: Awaited<ReturnType<typeof startRealHost>>;
let plan: FixturePlan;
let execution: FixedExecution;
const git = hostGit(resolve(import.meta.dirname, "../../.."));

beforeAll(async () => {
  real = await startRealHost();
  const definition = Definition.parse(await load(git));
  const task = definition.tasks["handoff-brief-scope"];
  if (!task || !("contextChange" in task.execution)) {
    throw new Error("the definition has no fixed handoff-brief-scope task");
  }
  execution = task.execution;
  const { fixture } = definition.execution;
  const [base, change] = await Promise.all([readTree(git, fixture.baseCommit), readTree(git, fixture.changeCommit)]);
  plan = planFixture(fixture, { withheld: execution.withheld, contextChange: null }, base, change);
});
afterAll(async () => {
  await real?.[Symbol.asyncDispose]();
});

const trial: Trial = { id: "t-stop", experimentId: "real", variant: "baseline", index: 0 };
const run = () =>
  runTrial(
    real.host,
    git,
    trial,
    { prompt: "Send the worker its brief.", stopCondition: execution.stopCondition ?? { kind: "completion" }, harness, outcome: execution.outcome, plan, timeoutMs: 120_000 },
    AbortSignal.timeout(150_000),
  );

describe("stop condition", () => {
  test("a session is interrupted once the brief is sent, and the brief is its outcome", async () => {
    real.upstream.setScript([
      { patch: "*** Begin Patch\n*** Add File: brief.md\n+First brief\n*** End Patch\n" },
      { tool: "shell", arguments: { command: ".agents/skills/handoff/cli/handoff.py send handoff-review-scope < brief.md", description: "Send the brief" } },
      // The next model step never answers, so only the interrupt can end the session.
      { hold: true },
    ]);
    const outcome = await run();

    expect(outcome).toMatchObject({
      kind: "captured",
      files: { ".git/handoff/handoff-review-scope/sent.md": "First brief\n" },
      session: { end: { kind: "stopped", path: ".git/handoff/handoff-review-scope/sent.md" } },
    });
  });

  test("a session that ends without sending is captured with no brief", async () => {
    real.upstream.setScript([{ text: "I have nothing to send." }]);
    const outcome = await run();

    expect(outcome).toMatchObject({
      kind: "captured",
      files: { ".git/handoff/handoff-review-scope/sent.md": null },
      session: { end: { kind: "finished", outcome: "succeeded" } },
    });
  });
});
