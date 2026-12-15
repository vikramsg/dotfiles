import { describe, expect, test } from "vitest";
import { baselineSummary, evaluateProposal, poolHoldout, runPhase, summarize } from "../src/experiment.ts";
import type { ExperimentSteps } from "../src/experiment.ts";
import type { Submission } from "../src/judgment.ts";
import type { ExperimentResult, Judgment, ModelReport, Outcome, SessionReport, Task, Trial } from "../src/models.ts";

type Decision = ExperimentResult["candidates"][string]["decision"];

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
  agents: ["build"],
  filesRead: [],
  costUSD: 0,
  tokens: { input: 0, output: 0, reasoning: 0 },
};
const report: ModelReport = { response: "{}", model: { providerID: "p", id: "m", variant: "high" }, costUSD: 0, tokens: { input: 0, output: 0, reasoning: 0 } };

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
    outcome: { kind: "files", paths: ["README.md"] },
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
      return { kind: "scored", blindId, checks: { good: { passed: passes(trial), reason: "" }, short: { passed: false, reason: "" } }, report };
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

/** The baseline phase, then one phase of `candidates`, as the run orders them. */
async function compare(steps: ExperimentSteps, candidates: Array<string>) {
  const { trialsPerVariant, target } = task.experiment;
  const phases = [await runPhase("demo", ["baseline"], trialsPerVariant, steps), await runPhase("demo", candidates, trialsPerVariant, steps)];
  return { phases, result: summarize("demo", task.judgment, target, phases, candidates) };
}

describe("an experiment's phases", () => {
  test("accepts a candidate whose pass rate is strictly higher and meets the target, each against the one baseline", async () => {
    const { steps, seen } = fakeSteps((trial) => trial.variant === "manual" || trial.index === 0);
    const { phases, result } = await compare(steps, ["manual", "gepa"]);
    expect(result).toMatchObject({
      baseline: { trials: 3, passes: 1, passRate: 1 / 3 },
      candidates: { manual: { passes: 3, passRate: 1, decision: "accepted" }, gepa: { passes: 1, decision: "not-accepted" } },
    });
    expect(seen.frozen).toEqual(phases.map((phase) => phase.judgments));
  });

  test("reports an incomplete comparison for a candidate with a trial without an outcome, and for every candidate when the baseline has one", async () => {
    const candidate = await compare(fakeSteps(() => true, "demo-gepa-1").steps, ["manual", "gepa"]);
    expect(candidate.result.candidates).toMatchObject({ manual: { decision: "not-accepted" }, gepa: { trials: 3, scored: 2, passRate: null, decision: "incomplete" } });
    const baseline = await compare(fakeSteps(() => true, "demo-baseline-1").steps, ["manual"]);
    expect(baseline.result.candidates).toMatchObject({ manual: { decision: "incomplete" } });
    const unrun = summarize("demo", task.judgment, task.experiment.target, [baseline.phases[0]!], ["manual"]);
    expect(unrun.candidates).toMatchObject({ manual: { trials: 0, decision: "incomplete" } });
  });

  test("does not compare a candidate whose search selected no change, and still compares the others", async () => {
    const { phases } = await compare(fakeSteps((trial) => trial.variant === "manual").steps, ["manual"]);
    const result = summarize("demo", task.judgment, task.experiment.target, phases, ["manual", "gepa"]);
    expect(result.candidates).toMatchObject({ manual: { decision: "accepted" }, gepa: { trials: 0, decision: "not-accepted" } });
  });

  test("gives the judge a blind ID and the submission only", async () => {
    const { steps, seen } = fakeSteps(() => true);
    await compare(steps, ["manual", "gepa"]);
    for (const judged of seen.judged) {
      expect(Object.keys(judged.submission).sort()).toEqual(["files", "questions", "response"]);
      expect(judged.blindId).toMatch(/^blind-\d+$/);
    }
  });
});

describe("baselineSummary", () => {
  test("counts each check's passes and failures over the baseline's scored judgments only", async () => {
    const { steps } = fakeSteps((trial) => trial.index === 0, "demo-baseline-2");
    const phase = await runPhase("demo", ["baseline"], 3, steps);
    expect(baselineSummary("demo", task.judgment, phase)).toEqual({
      trials: 3,
      scored: 2,
      passes: 1,
      passRate: null,
      checks: { good: { passed: 1, failed: 1 }, short: { passed: 0, failed: 2 } },
    });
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
    steps.judge = async (blindId, submission) => ({ kind: "scored", blindId, checks: verdicts(submission.files["README.md"]!.slice("docs ".length)), report });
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

const resultOf = (experimentId: string, baseline: number, candidate: number, decision: Decision = "not-accepted"): ExperimentResult => ({
  experimentId,
  target: 2 / 3,
  baseline: { trials: 3, scored: 3, passes: baseline, passRate: baseline / 3 },
  candidates: { candidate: { trials: 3, scored: 3, passes: candidate, passRate: candidate / 3, decision } },
});
const notCompared = (experimentId: string): ExperimentResult => ({
  ...resultOf(experimentId, 1, 0),
  candidates: { candidate: { trials: 0, scored: 0, passes: 0, passRate: null, decision: "not-accepted" } },
});

describe("poolHoldout", () => {
  test("accepts a pooled rate strictly higher than the baseline's that meets the pooled target, whatever each task decided", () => {
    const results = new Map([
      ["a", resultOf("a", 2, 2)],
      ["b", resultOf("b", 2, 2)],
      ["c", resultOf("c", 1, 2)],
    ]);
    expect(poolHoldout(["a", "b", "c"], results)).toEqual({
      tasks: ["a", "b", "c"],
      baseline: { trials: 9, passes: 5 },
      candidates: { candidate: { trials: 9, passes: 6, target: 2 / 3, decision: "accepted" } },
    });
  });

  test("does not accept a higher pooled rate below the pooled target, or an equal one", () => {
    const below = new Map([["a", resultOf("a", 0, 1)], ["b", resultOf("b", 0, 0)], ["c", resultOf("c", 0, 0)]]);
    expect(poolHoldout(["a", "b", "c"], below).candidates.candidate?.decision).toBe("not-accepted");
    const equal = new Map([["a", resultOf("a", 3, 3)], ["b", resultOf("b", 3, 3)]]);
    expect(poolHoldout(["a", "b"], equal).candidates.candidate?.decision).toBe("not-accepted");
    // 2/3 just misses a target of 0.6666666667, as the task's own decision says.
    const met = new Map<string, ExperimentResult>([
      ["a", { ...resultOf("a", 0, 2), target: 0.8 }],
      ["b", { experimentId: "b", target: 0.6, baseline: { trials: 1, scored: 1, passes: 0, passRate: 0 }, candidates: { candidate: { trials: 1, scored: 1, passes: 1, passRate: 1, decision: "accepted" } } }],
    ]);
    // 3 of 4 meets 0.8 × 3 + 0.6 × 1 exactly, though the weighted sum rounds above 3.
    expect(poolHoldout(["a", "b"], met).candidates.candidate?.decision).toBe("accepted");
    const boundary = new Map([["a", { ...resultOf("a", 1, 2), target: 0.6666666667 }]]);
    expect(poolHoldout(["a"], boundary).candidates.candidate?.decision).toBe("not-accepted");
  });

  test("is incomplete when a holdout task's comparison is incomplete or the task never ran", () => {
    const results = new Map([["a", resultOf("a", 0, 3)], ["b", resultOf("b", 0, 3, "incomplete")]]);
    expect(poolHoldout(["a", "b"], results).candidates.candidate?.decision).toBe("incomplete");
    expect(poolHoldout(["a", "missing"], results).candidates.candidate?.decision).toBe("incomplete");
  });

  test("does not accept holdout tasks whose search selected no change, and is incomplete when only some were compared", () => {
    const results = new Map([["a", notCompared("a")], ["b", notCompared("b")], ["c", resultOf("c", 0, 3, "accepted")]]);
    expect(poolHoldout(["a", "b"], results).candidates.candidate?.decision).toBe("not-accepted");
    expect(poolHoldout(["a", "c"], results).candidates.candidate?.decision).toBe("incomplete");
  });
});
