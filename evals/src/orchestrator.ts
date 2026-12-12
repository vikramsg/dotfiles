/**
 * Runs trials and judges them blind: an experiment's two variants for the comparison, or one context's search trials
 * for an optimization. Judgments are handed to `freeze` before any judgment is matched to its trial.
 */
import type { Submission } from "./judge.ts";
import type { ContextScore, Experiment, ExperimentResult, Judgment, Outcome, Task, Trial, Variant } from "./models.ts";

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
 * Compares the variants. A trial passes when its judgment passes every required check. Any trial without a captured
 * outcome or a scored judgment makes the comparison `incomplete`; otherwise the candidate is `accepted` when its pass
 * rate is strictly higher than the baseline's and at least the target.
 */
export function summarize(
  experiment: Pick<Experiment, "task" | "target">,
  trials: ReadonlyArray<Trial>,
  assignment: Readonly<Record<string, string>>,
  judgments: ReadonlyArray<Judgment>,
): ExperimentResult {
  const required = requiredChecks(experiment.task);
  const variantOf = new Map(trials.map((trial) => [trial.id, trial.variant]));
  const summary = (variant: Variant) => {
    const scored = judgments.filter(
      (judgment): judgment is Extract<Judgment, { kind: "scored" }> =>
        judgment.kind === "scored" && variantOf.get(assignment[judgment.blindId] ?? "") === variant,
    );
    const passes = scored.filter((judgment) => passed(required, judgment)).length;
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
  return { experimentId: experiment.task.id, target: experiment.target, baseline, candidate, decision };
}

const requiredChecks = (task: Task) => task.rubric.checks.filter((check) => check.required).map((check) => check.id);
const passed = (required: ReadonlyArray<string>, judgment: Extract<Judgment, { kind: "scored" }>) => required.every((id) => judgment.checks[id]?.passed);

type Judged = { assignment: Record<string, string>; judgments: Array<Judgment> };

/** Gives each captured outcome a fresh blind ID, judges them in a shuffled order and freezes the judgments before unblinding. */
async function judgeBlind(outcomes: ReadonlyArray<Outcome>, steps: ExperimentSteps): Promise<Judged> {
  const blinded = shuffle(
    outcomes.flatMap((outcome) => (outcome.kind === "captured" ? [{ blindId: steps.blindId(), outcome }] : [])),
    steps.random,
  );
  const judgments = await mapConcurrently(blinded, steps.concurrency, ({ blindId, outcome }) => steps.judge(blindId, { files: outcome.files, response: outcome.session.response }));
  await steps.freeze(judgments);
  return { assignment: Object.fromEntries(blinded.map(({ blindId, outcome }) => [blindId, outcome.trialId])), judgments };
}

export async function runExperiment(experiment: Experiment, steps: ExperimentSteps): Promise<ExperimentRun> {
  const { id } = experiment.task;
  const trials = (["baseline", "candidate"] as const).flatMap((variant) =>
    Array.from({ length: experiment.trialsPerVariant }, (_, index): Trial => ({ id: `${id}-${variant}-${index}`, experimentId: id, variant, index })),
  );
  const order = shuffle(trials, steps.random);
  const outcomes = await mapConcurrently(order, steps.concurrency, steps.runTrial);
  const { assignment, judgments } = await judgeBlind(outcomes, steps);
  return { trials, order: order.map((trial) => trial.id), outcomes, assignment, judgments, result: summarize(experiment, trials, assignment, judgments) };
}

/**
 * Scores one context's judged search trials for the optimizer: each trial's response and judge reasons, and the cost
 * of its sessions. A trial without an outcome or a scored judgment makes the score `incomplete`, never a failure.
 */
export function scoreProposal(task: Task, outcomes: ReadonlyArray<Outcome>, judged: Judged): ContextScore {
  const required = requiredChecks(task);
  const byTrial = new Map(judged.judgments.map((judgment) => [judged.assignment[judgment.blindId], judgment]));
  const costUSD =
    outcomes.reduce((sum, outcome) => sum + (outcome.kind === "captured" ? outcome.session.costUSD : 0), 0) +
    judged.judgments.reduce((sum, judgment) => sum + (judgment.kind === "scored" ? judgment.session.costUSD : 0), 0);
  const errors = outcomes.flatMap((outcome) => {
    if (outcome.kind === "error") {
      return [`${outcome.trialId}: ${outcome.error}`];
    }
    const judgment = byTrial.get(outcome.trialId);
    return judgment?.kind === "scored" ? [] : [`${outcome.trialId}: ${judgment?.error ?? "not judged"}`];
  });
  if (errors.length > 0) {
    return { kind: "incomplete", errors, costUSD };
  }
  const feedback = outcomes.flatMap((outcome) => {
    const judgment = byTrial.get(outcome.trialId);
    return outcome.kind === "captured" && judgment?.kind === "scored"
      ? [{ trialId: outcome.trialId, passed: passed(required, judgment), response: outcome.session.response, reasons: Object.values(judgment.checks).map((check) => check.reason) }]
      : [];
  });
  return { kind: "scored", feedback, costUSD };
}

/**
 * Runs one context's search trials, judges them blind and scores them. A trial without an outcome already makes the
 * score incomplete, so then nothing is judged.
 */
export async function evaluateProposal(task: Task, trials: ReadonlyArray<Trial>, steps: ExperimentSteps): Promise<{ outcomes: Array<Outcome>; judged: Judged; score: ContextScore }> {
  const outcomes = await mapConcurrently(trials, steps.concurrency, steps.runTrial);
  const judged = outcomes.some((outcome) => outcome.kind === "error") ? { assignment: {}, judgments: [] } : await judgeBlind(outcomes, steps);
  return { outcomes, judged, score: scoreProposal(task, outcomes, judged) };
}
