import { describe, expect, test } from "vitest";
import { judgePrompt, parseVerdict } from "../src/judge.ts";
import type { Submission } from "../src/judge.ts";
import type { Experiment, Judgment, Outcome, SessionReport, Task, Trial } from "../src/models.ts";
import { evaluateProposal, runExperiment } from "../src/orchestrator.ts";
import type { ExperimentSteps } from "../src/orchestrator.ts";

const harness = { agent: "build", model: { providerID: "p", id: "m", variant: "high" }, providerSettings: {}, modelSettings: {}, permissions: [] };
const task: Task = {
  id: "demo",
  prompt: "Update the docs.",
  fixture: { baseCommit: "a".repeat(40), changeCommit: "b".repeat(40), exclude: [], baseEdits: [], withheld: [] },
  outcome: { kind: "files", paths: ["README.md"] },
  harness,
  judge: harness,
  rubric: {
    task: "Grade the README.",
    materials: "The change.",
    checks: [
      { id: "good", question: "Is it good?", required: true },
      { id: "short", question: "Is it short?", required: false },
    ],
    example: "A good README.",
  },
};
const experiment: Experiment = {
  task,
  contextChange: { description: "guidance", edits: [{ kind: "add", path: "GUIDE.md", content: "Write for readers." }] },
  trialsPerVariant: 3,
  target: 2 / 3,
};
const session: SessionReport = { response: "done", finish: "succeeded", models: [harness.model], filesRead: [], costUSD: 0, tokens: { input: 0, output: 0, reasoning: 0 } };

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

describe("runExperiment", () => {
  test("accepts a candidate whose pass rate is strictly higher and meets the target", async () => {
    const { steps, seen } = fakeSteps((trial) => trial.variant === "candidate" || trial.index === 0);
    const run = await runExperiment(experiment, steps);
    expect(run.result).toMatchObject({ baseline: { passes: 1, passRate: 1 / 3 }, candidate: { passes: 3, passRate: 1 }, decision: "accepted" });
    expect(seen.frozen).toEqual([run.judgments]);
  });

  test("does not accept equal pass rates, and scores an outcome with no useful edit as a failure", async () => {
    const { steps } = fakeSteps((trial) => trial.index === 0);
    const run = await runExperiment(experiment, steps);
    expect(run.result).toMatchObject({ baseline: { scored: 3, passes: 1 }, candidate: { scored: 3, passes: 1 }, decision: "not-accepted" });
  });

  test("reports an incomplete comparison when a trial has no outcome", async () => {
    const { steps } = fakeSteps(() => true, "demo-candidate-1");
    const run = await runExperiment(experiment, steps);
    expect(run.result).toMatchObject({ candidate: { trials: 3, scored: 2, passRate: null }, decision: "incomplete" });
  });

  test("gives the judge a blind ID and the submission only", async () => {
    const { steps, seen } = fakeSteps(() => true);
    await runExperiment(experiment, steps);
    for (const judged of seen.judged) {
      expect(Object.keys(judged.submission).sort()).toEqual(["files", "response"]);
      expect(judged.blindId).toMatch(/^blind-\d+$/);
    }
  });
});

describe("evaluateProposal", () => {
  const trials = [0, 1].map((index): Trial => ({ id: `demo-search-p1-${index}`, experimentId: "demo-search", variant: "candidate", index }));

  test("scores the pass fraction with each trial's response and judge reasons, after freezing the judgments", async () => {
    const { steps, seen } = fakeSteps((trial) => trial.index === 1);
    const { judged, score } = await evaluateProposal(task, trials, steps);
    expect(seen.frozen).toEqual([judged.judgments]);
    expect(score).toMatchObject({ kind: "scored", feedback: [{ trialId: "demo-search-p1-0", passed: false, response: "done" }, { trialId: "demo-search-p1-1", passed: true }] });
  });

  test("reports a trial without an outcome as incomplete, not as a failure, and judges nothing", async () => {
    const { steps, seen } = fakeSteps(() => true, "demo-search-p1-1");
    const { score } = await evaluateProposal(task, trials, steps);
    expect(score).toMatchObject({ kind: "incomplete", errors: ["demo-search-p1-0: not judged", "demo-search-p1-1: boom"] });
    expect(seen.judged).toEqual([]);
  });
});

describe("judge", () => {
  test("the prompt holds every check and the submission but not the context change", () => {
    const prompt = judgePrompt(task.rubric, { files: { "README.md": "Final docs" }, response: "done" });
    expect(prompt).toContain("Final docs");
    expect(task.rubric.checks.every((check) => prompt.includes(check.question))).toBe(true);
    expect(prompt).not.toContain("Write for readers.");
  });

  test("accepts a verdict that answers exactly the rubric's checks", () => {
    const reply = 'Here: {"checks": {"good": {"passed": true, "reason": "r"}, "short": {"passed": false, "reason": "r"}}}';
    expect(parseVerdict(task.rubric, reply).good?.passed).toBe(true);
    expect(() => parseVerdict(task.rubric, '{"checks": {"good": {"passed": true, "reason": "r"}}}')).toThrow(/not good, short/);
  });
});
