import { describe, expect, test } from "vitest";
import { evaluateProposal, runExperiment } from "../src/experiment.ts";
import type { ExperimentSteps } from "../src/experiment.ts";
import type { Submission } from "../src/judgment.ts";
import type { Judgment, Outcome, SessionReport, Task, Trial } from "../src/models.ts";

const task: Pick<Task, "judgment" | "experiment"> = {
  judgment: {
    task: "Grade the README.",
    materials: "The change.",
    checks: [
      { id: "good", question: "Is it good?", required: true },
      { id: "short", question: "Is it short?", required: false },
    ],
    example: "A good README.",
  },
  experiment: { trialsPerVariant: 3, target: 2 / 3 },
};
const session: SessionReport = {
  response: "done",
  end: { kind: "finished", outcome: "succeeded" },
  models: [{ providerID: "p", id: "m", variant: "high" }],
  filesRead: [],
  costUSD: 0,
  tokens: { input: 0, output: 0, reasoning: 0 },
};

/**
 * Fake steps: each trial "writes" a README naming its own trial, and the judge passes a submission when `passes`
 * holds for that trial. The judge sees only the submission, so it recovers the trial from the README text.
 */
function fakeSteps(passes: (trial: Trial) => boolean, failTrial?: string) {
  const seen = { judged: [] as Array<{ blindId: string; submission: Submission }>, frozen: [] as Array<Array<Judgment>> };
  const trials = new Map<string, Trial>();
  let ids = 0;
  const steps: ExperimentSteps = {
    concurrency: 2,
    random: () => 0.5,
    blindId: () => `blind-${ids++}`,
    async runTrial(trial) {
      trials.set(trial.id, trial);
      if (trial.id === failTrial) {
        return { kind: "error", trialId: trial.id, error: "boom" } satisfies Outcome;
      }
      return { kind: "captured", trialId: trial.id, files: { "README.md": `docs ${trial.id}` }, session };
    },
    async judge(blindId, submission) {
      seen.judged.push({ blindId, submission });
      const trial = trials.get(submission.files["README.md"]!.slice("docs ".length))!;
      return { kind: "scored", blindId, checks: { good: { passed: passes(trial), reason: "" }, short: { passed: false, reason: "" } }, session };
    },
    async freeze(judgments) {
      seen.frozen.push([...judgments]);
    },
  };
  return { steps, seen };
}

/** Verdicts for three checks, each reason naming its trial: `b` passes only on trial 1, optional `c` always fails. */
const verdicts = (trialId: string) => ({
  a: { passed: true, reason: `${trialId} passed a` },
  b: { passed: trialId.endsWith("1"), reason: `${trialId} b` },
  c: { passed: false, reason: `${trialId} failed c` },
});

describe("runExperiment", () => {
  test("accepts a candidate whose pass rate is strictly higher and meets the target", async () => {
    const { steps, seen } = fakeSteps((trial) => trial.variant === "candidate" || trial.index === 0);
    const run = await runExperiment("demo", task, steps);
    expect(run.result).toMatchObject({ baseline: { passes: 1, passRate: 1 / 3 }, candidate: { passes: 3, passRate: 1 }, decision: "accepted" });
    expect(seen.frozen).toEqual([run.judgments]);
  });

  test("does not accept equal pass rates, and scores an outcome with no useful edit as a failure", async () => {
    const { steps } = fakeSteps((trial) => trial.index === 0);
    const run = await runExperiment("demo", task, steps);
    expect(run.result).toMatchObject({ baseline: { scored: 3, passes: 1 }, candidate: { scored: 3, passes: 1 }, decision: "not-accepted" });
  });

  test("reports an incomplete comparison when a trial has no outcome", async () => {
    const { steps } = fakeSteps(() => true, "demo-candidate-1");
    const run = await runExperiment("demo", task, steps);
    expect(run.result).toMatchObject({ candidate: { trials: 3, scored: 2, passRate: null }, decision: "incomplete" });
  });

  test("gives the judge a blind ID and the submission only", async () => {
    const { steps, seen } = fakeSteps(() => true);
    await runExperiment("demo", task, steps);
    for (const judged of seen.judged) {
      expect(Object.keys(judged.submission).sort()).toEqual(["files", "response"]);
      expect(judged.blindId).toMatch(/^blind-\d+$/);
    }
  });
});

describe("evaluateProposal", () => {
  const trials = [0, 1].map((index): Trial => ({ id: `demo-search-p1-${index}`, experimentId: "demo-search", variant: "candidate", index }));

  test("gives each trial its response and only the reasons of failed required checks, after freezing every judgment", async () => {
    const rubric = {
      ...task.judgment,
      checks: [
        { id: "a", question: "A?", required: true },
        { id: "b", question: "B?", required: true },
        { id: "c", question: "C?", required: false },
      ],
    };
    const { steps, seen } = fakeSteps(() => true);
    steps.judge = async (blindId, submission) => ({ kind: "scored", blindId, checks: verdicts(submission.files["README.md"]!.slice("docs ".length)), session });
    const { judged, score } = await evaluateProposal(rubric, trials, steps);
    expect(seen.frozen).toEqual([judged.judgments]);
    expect(judged.judgments).toHaveLength(2);
    for (const judgment of judged.judgments) {
      expect(judgment).toMatchObject({ kind: "scored", checks: verdicts(judged.assignment[judgment.blindId]!) });
    }
    expect(score).toEqual({
      kind: "scored",
      costUSD: 0,
      feedback: [
        { trialId: "demo-search-p1-0", passed: false, response: "done", reasons: ["demo-search-p1-0 b"] },
        { trialId: "demo-search-p1-1", passed: true, response: "done", reasons: [] },
      ],
    });
  });

  test("reports a trial without an outcome as incomplete, not as a failure, and judges nothing", async () => {
    const { steps, seen } = fakeSteps(() => true, "demo-search-p1-1");
    const { score } = await evaluateProposal(task.judgment, trials, steps);
    expect(score).toMatchObject({ kind: "incomplete", errors: ["demo-search-p1-0: not judged", "demo-search-p1-1: boom"] });
    expect(seen.judged).toEqual([]);
  });
});
