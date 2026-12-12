/**
 * Runs one task's experiment: every trial of both variants in a shuffled order, then a blind judgment of each captured
 * outcome, then the comparison and the acceptance decision. Judgments are handed to `freeze` before any judgment is
 * matched to its variant.
 */
import { passes } from "./judgment.ts";
import type { Submission } from "./judgment.ts";
import type { ExperimentResult, Judgment, Outcome, Rubric, Task, Trial, Variant } from "./models.ts";

export type ExperimentSteps = {
  runTrial: (trial: Trial) => Promise<Outcome>;
  judge: (blindId: string, submission: Submission) => Promise<Judgment>;
  /** Persists the judgments; called once, before they are matched to variants. */
  freeze: (judgments: ReadonlyArray<Judgment>) => Promise<void>;
  /** A fresh blind ID, unrelated to the trial or its variant. */
  blindId: () => string;
  /** A uniform number in [0, 1), for shuffling the trial and judging order. */
  random: () => number;
  concurrency: number;
};

export type ExperimentRun = {
  trials: Array<Trial>;
  /** Trial IDs in the order they started. */
  order: Array<string>;
  outcomes: Array<Outcome>;
  /** Blind ID to trial ID, for every captured outcome. */
  assignment: Record<string, string>;
  judgments: Array<Judgment>;
  result: ExperimentResult;
};

function shuffle<T extends object>(items: ReadonlyArray<T>, random: () => number): Array<T> {
  const shuffled = [...items];
  for (let i = shuffled.length - 1; i > 0; i--) {
    const j = Math.floor(random() * (i + 1));
    const [last, picked] = [shuffled[i], shuffled[j]];
    if (last === undefined || picked === undefined) {
      throw new Error("shuffle index out of range");
    }
    [shuffled[i], shuffled[j]] = [picked, last];
  }
  return shuffled;
}

/** Runs `work` on at most `concurrency` items at a time. After a failure no new item starts, and it rejects once the running ones end. */
async function mapConcurrently<T, R>(items: ReadonlyArray<T>, concurrency: number, work: (item: T) => Promise<R>): Promise<Array<R>> {
  const results: Array<R> = [];
  // Workers share one iterator, so each item is taken exactly once.
  const queue = items.entries();
  let failed = false;
  const worker = async () => {
    for (const [index, item] of queue) {
      if (failed) {
        break;
      }
      try {
        results[index] = await work(item);
      } catch (error) {
        failed = true;
        throw error;
      }
    }
  };
  const settled = await Promise.allSettled(Array.from({ length: Math.min(concurrency, items.length) }, worker));
  const rejected = settled.find((result) => result.status === "rejected");
  if (rejected) {
    throw rejected.reason;
  }
  return results;
}

/**
 * Compares the variants. A trial passes when its judgment passes. Any trial without a captured outcome or a scored
 * judgment makes the comparison `incomplete`; otherwise the candidate is `accepted` when its pass rate is strictly
 * higher than the baseline's and at least the target.
 */
export function summarize(
  experimentId: string,
  rubric: Rubric,
  target: number,
  trials: ReadonlyArray<Trial>,
  assignment: Readonly<Record<string, string>>,
  judgments: ReadonlyArray<Judgment>,
): ExperimentResult {
  const variantOf = new Map(trials.map((trial) => [trial.id, trial.variant]));
  const summary = (variant: Variant) => {
    const scored = judgments.filter(
      (judgment): judgment is Extract<Judgment, { kind: "scored" }> =>
        judgment.kind === "scored" && variantOf.get(assignment[judgment.blindId] ?? "") === variant,
    );
    const passed = scored.filter((judgment) => passes(rubric, judgment)).length;
    const count = trials.filter((trial) => trial.variant === variant).length;
    return { trials: count, scored: scored.length, passes: passed, passRate: scored.length === count ? passed / count : null };
  };
  const baseline = summary("baseline");
  const candidate = summary("candidate");
  const decision =
    baseline.passRate === null || candidate.passRate === null
      ? "incomplete"
      : candidate.passRate > baseline.passRate && candidate.passRate >= target
        ? "accepted"
        : "not-accepted";
  return { experimentId, target, baseline, candidate, decision };
}

/** Runs the experiment of the task with ID `experimentId`; how its trials run is up to `steps`. */
export async function runExperiment(
  experimentId: string,
  task: Pick<Task, "judgment" | "experiment">,
  steps: ExperimentSteps,
): Promise<ExperimentRun> {
  const trials = (["baseline", "candidate"] as const).flatMap((variant) =>
    Array.from({ length: task.experiment.trialsPerVariant }, (_, index): Trial => ({
      id: `${experimentId}-${variant}-${index}`,
      experimentId,
      variant,
      index,
    })),
  );
  const order = shuffle(trials, steps.random);
  const outcomes = await mapConcurrently(order, steps.concurrency, steps.runTrial);
  const blinded = shuffle(
    outcomes.flatMap((outcome) => (outcome.kind === "captured" ? [{ blindId: steps.blindId(), outcome }] : [])),
    steps.random,
  );
  const judgments = await mapConcurrently(blinded, steps.concurrency, ({ blindId, outcome }) => steps.judge(blindId, { files: outcome.files, response: outcome.session.response }));
  await steps.freeze(judgments);
  const assignment = Object.fromEntries(blinded.map(({ blindId, outcome }) => [blindId, outcome.trialId]));
  return { trials, order: order.map((trial) => trial.id), outcomes, assignment, judgments, result: summarize(experimentId, task.judgment, task.experiment.target, trials, assignment, judgments) };
}
