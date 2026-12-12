/**
 * Runs one experiment: every trial of both variants in a shuffled order, then a blind judgment of each captured
 * outcome, then the comparison. Judgments are handed to `freeze` before any judgment is matched to its variant.
 */
import type { Submission } from "./judge.ts";
import type { Experiment, ExperimentResult, Judgment, Outcome, Trial, Variant } from "./models.ts";

export type ExperimentSteps = {
  runTrial(trial: Trial): Promise<Outcome>;
  judge(blindId: string, submission: Submission): Promise<Judgment>;
  /** Persists the judgments; called once, before they are matched to variants. */
  freeze(judgments: readonly Judgment[]): Promise<void>;
  /** A fresh blind ID, unrelated to the trial or its variant. */
  blindId(): string;
  /** A uniform number in [0, 1), for shuffling the trial and judging order. */
  random(): number;
  concurrency: number;
};

export type ExperimentRun = {
  trials: Trial[];
  /** Trial IDs in the order they started. */
  order: string[];
  outcomes: Outcome[];
  /** Blind ID to trial ID, for every captured outcome. */
  assignment: Record<string, string>;
  judgments: Judgment[];
  result: ExperimentResult;
};

function shuffle<T>(items: readonly T[], random: () => number): T[] {
  const shuffled = [...items];
  for (let i = shuffled.length - 1; i > 0; i--) {
    const j = Math.floor(random() * (i + 1));
    [shuffled[i], shuffled[j]] = [shuffled[j]!, shuffled[i]!];
  }
  return shuffled;
}

/** Runs `work` on at most `concurrency` items at a time. After a failure no new item starts, and it rejects once the running ones end. */
async function mapConcurrently<T, R>(items: readonly T[], concurrency: number, work: (item: T) => Promise<R>): Promise<R[]> {
  const results: R[] = new Array(items.length);
  let next = 0;
  let failed = false;
  const worker = async () => {
    while (!failed && next < items.length) {
      const index = next++;
      try {
        results[index] = await work(items[index]!);
      } catch (error) {
        failed = true;
        throw error;
      }
    }
  };
  const settled = await Promise.allSettled(Array.from({ length: Math.min(concurrency, items.length) }, worker));
  const rejected = settled.find((result) => result.status === "rejected");
  if (rejected) throw rejected.reason;
  return results;
}

/**
 * Compares the variants. A trial passes when its judgment passes every required check. Any trial without a captured
 * outcome or a scored judgment makes the comparison `incomplete`; otherwise the candidate is `accepted` when its pass
 * rate is strictly higher than the baseline's and at least the target.
 */
export function summarize(
  experiment: Experiment,
  trials: readonly Trial[],
  assignment: Readonly<Record<string, string>>,
  judgments: readonly Judgment[],
): ExperimentResult {
  const required = experiment.rubric.checks.filter((check) => check.required).map((check) => check.id);
  const variantOf = new Map(trials.map((trial) => [trial.id, trial.variant]));
  const summary = (variant: Variant) => {
    const scored = judgments.filter(
      (judgment): judgment is Extract<Judgment, { kind: "scored" }> =>
        judgment.kind === "scored" && variantOf.get(assignment[judgment.blindId] ?? "") === variant,
    );
    const passes = scored.filter((judgment) => required.every((id) => judgment.checks[id]?.passed)).length;
    const count = trials.filter((trial) => trial.variant === variant).length;
    return { trials: count, scored: scored.length, passes, passRate: scored.length === count ? passes / count : null };
  };
  const baseline = summary("baseline");
  const candidate = summary("candidate");
  const decision =
    baseline.passRate === null || candidate.passRate === null
      ? "incomplete"
      : candidate.passRate > baseline.passRate && candidate.passRate >= experiment.target
        ? "accepted"
        : "not-accepted";
  return { experimentId: experiment.id, target: experiment.target, baseline, candidate, decision };
}

export async function runExperiment(experiment: Experiment, steps: ExperimentSteps): Promise<ExperimentRun> {
  const trials = (["baseline", "candidate"] as const).flatMap((variant) =>
    Array.from({ length: experiment.trialsPerVariant }, (_, index): Trial => ({
      id: `${experiment.id}-${variant}-${index}`,
      experimentId: experiment.id,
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
  return { trials, order: order.map((trial) => trial.id), outcomes, assignment, judgments, result: summarize(experiment, trials, assignment, judgments) };
}
