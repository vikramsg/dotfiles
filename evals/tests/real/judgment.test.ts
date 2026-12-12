/**
 * Opt-in check of a real judge session in the sandbox, against a fake model endpoint so no paid model is called.
 */
import { afterAll, beforeAll, expect, test } from "vitest";
import { judgeOutcome } from "../../src/judgment.ts";
import type { Rubric } from "../../src/models.ts";
import { harness, startRealHost } from "./host.ts";

let real: Awaited<ReturnType<typeof startRealHost>>;
beforeAll(async () => {
  real = await startRealHost();
});
afterAll(async () => {
  await real?.[Symbol.asyncDispose]();
});

const rubric: Rubric = {
  task: "Grade the README.",
  materials: "The change adds a shortcut.",
  checks: [{ id: "focus", question: "Does it lead with the shortcut?", required: true }],
  example: "A README that leads with the shortcut.",
};

test("a judge session sees only the blinded submission, cannot use tools and returns a parsed verdict", async () => {
  const { host, upstream } = real;
  upstream.setScript([
    { patch: "*** Begin Patch\n*** Add File: note.md\n+judge was here\n*** End Patch\n" },
    { text: '{"checks": {"focus": {"passed": true, "reason": "It leads with the shortcut."}}}' },
  ]);
  const before = upstream.requests.length;
  // The judge's agent is the task agent, which has tools; judgeOutcome must deny them.
  const judgment = await judgeOutcome(host, { agent: harness.agent }, rubric, "blind-1", { files: { "README.md": "Press Cmd+N." }, response: "done" }, { timeoutMs: 120_000, signal: AbortSignal.timeout(150_000) });

  expect(judgment).toMatchObject({ kind: "scored", blindId: "blind-1", checks: { focus: { passed: true } } });
  const steps = upstream.requests.slice(before).filter((request) => !JSON.stringify(request.body.input).includes("You name conversations"));
  const first = JSON.stringify(steps[0]?.body.input);
  expect(first).toContain("Press Cmd+N.");
  expect(first).not.toMatch(/baseline|candidate/);
  expect(steps[0]?.body.tools ?? []).toEqual([]);
  expect(JSON.stringify(steps[1]?.body.input)).toContain("No tool named");
});
