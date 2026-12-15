/**
 * Runs one task's experiment: every trial of both variants in a shuffled order, then a blind judgment of each captured
 * outcome, then the comparison and the acceptance decision. Also runs one context's search trials for an optimization,
 * judged the same way. Judgments are handed to `freeze` before any judgment is matched to its trial.
 */
import { agentReply, judgmentCostUSD, passes, submissionOf } from "./judgment.ts";
import type { Submission } from "./judgment.ts";
import type { ContextScore, ExperimentResult, HoldoutResult, Judgment, Outcome, OutcomeSpec, Rubric, Task, Trial, Variant } from "./models.ts";

export type ExperimentSteps = {
  runTrial: (trial: Trial) => Promise<Outcome>;
  /** What of each outcome the judge sees. */
  outcome: OutcomeSpec;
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

/** The result of a task whose search selected no change: nothing ran, and the change is not accepted. */
export function notCompared(experimentId: string, target: number): ExperimentResult {
  const none = { trials: 0, scored: 0, passes: 0, passRate: null };
  return { experimentId, target, baseline: none, candidate: none, decision: "not-accepted" };
}

/**
 * Pools the holdout tasks' results: the candidate is accepted when it passes strictly more holdout trials than the
 * baseline. A holdout task without a complete comparison, or without any result, makes the decision `incomplete`, and
 * so does a mix of compared tasks and tasks whose search selected no change; when none was compared it is `not-accepted`.
 */
export function poolHoldout(tasks: ReadonlyArray<string>, results: ReadonlyMap<string, ExperimentResult>): HoldoutResult {
  const ran = tasks.map((id) => results.get(id));
  const pooled = (variant: Variant) =>
    ran.reduce((sum, result) => ({ trials: sum.trials + (result?.[variant].trials ?? 0), passes: sum.passes + (result?.[variant].passes ?? 0) }), { trials: 0, passes: 0 });
  const baseline = pooled("baseline");
  const candidate = pooled("candidate");
  // Only a result from `notCompared` has no trials: every experiment runs at least one per variant.
  const compared = ran.filter((result) => result?.candidate.trials !== 0).length;
  const complete = ran.every((result) => result !== undefined && result.decision !== "incomplete") && (compared === 0 || compared === ran.length);
  return { tasks: [...tasks], baseline, candidate, decision: !complete ? "incomplete" : candidate.passes > baseline.passes ? "accepted" : "not-accepted" };
}

type Judged = { assignment: Record<string, string>; judgments: Array<Judgment> };

/** Gives each captured outcome a fresh blind ID, judges them in a shuffled order and freezes the judgments before unblinding. */
async function judgeBlind(outcomes: ReadonlyArray<Outcome>, steps: ExperimentSteps): Promise<Judged> {
  const blinded = shuffle(
    outcomes.flatMap((outcome) => (outcome.kind === "captured" ? [{ blindId: steps.blindId(), outcome }] : [])),
    steps.random,
  );
  const judgments = await mapConcurrently(blinded, steps.concurrency, ({ blindId, outcome }) => steps.judge(blindId, submissionOf(steps.outcome, outcome)));
  await steps.freeze(judgments);
  return { assignment: Object.fromEntries(blinded.map(({ blindId, outcome }) => [blindId, outcome.trialId])), judgments };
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
  const { assignment, judgments } = await judgeBlind(outcomes, steps);
  return { trials, order: order.map((trial) => trial.id), outcomes, assignment, judgments, result: summarize(experimentId, task.judgment, task.experiment.target, trials, assignment, judgments) };
}

/**
 * Scores one context's judged search trials for the optimizer: each trial's full response and the question form it
 * stopped at, whether it passed, the
 * judge's reasons for the required checks it failed, and the cost of its sessions and judge calls. Passed and optional checks give no
 * reasons; the judgments keep them. A trial without an outcome or a scored judgment makes the score `incomplete`,
 * never a failure.
 */
export function scoreProposal(rubric: Rubric, outcomes: ReadonlyArray<Outcome>, judged: Judged): ContextScore {
  const byTrial = new Map(judged.judgments.map((judgment) => [judged.assignment[judgment.blindId], judgment]));
  const costUSD =
    outcomes.reduce((sum, outcome) => sum + (outcome.kind === "captured" ? outcome.session.costUSD : 0), 0) +
    judged.judgments.reduce((sum, judgment) => sum + judgmentCostUSD(judgment), 0);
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
      ? [
          {
            trialId: outcome.trialId,
            passed: passes(rubric, judgment),
            response: agentReply(outcome.session.response, outcome.session.end.kind === "asked" ? outcome.session.end.questions : null),
            reasons: rubric.checks.flatMap((check) => {
              const verdict = judgment.checks[check.id];
              return check.required && verdict && !verdict.passed ? [verdict.reason] : [];
            }),
          },
        ]
      : [];
  });
  return { kind: "scored", feedback, costUSD };
}

/**
 * Runs one context's search trials, judges them blind and scores them. A trial without an outcome already makes the
 * score incomplete, so then nothing is judged.
 */
export async function evaluateProposal(rubric: Rubric, trials: ReadonlyArray<Trial>, steps: ExperimentSteps): Promise<{ outcomes: Array<Outcome>; judged: Judged; score: ContextScore }> {
  const outcomes = await mapConcurrently(trials, steps.concurrency, steps.runTrial);
  const judged = outcomes.some((outcome) => outcome.kind === "error") ? { assignment: {}, judgments: [] } : await judgeBlind(outcomes, steps);
  return { outcomes, judged, score: scoreProposal(rubric, outcomes, judged) };
}
