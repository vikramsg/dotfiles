/**
 * Runs one task's experiment: every trial of the baseline and of each candidate in one shuffled order, then a blind
 * judgment of each captured outcome, then each candidate's comparison with the shared baseline and its acceptance
 * decision. Also runs one context's search trials for an optimization, judged the same way. Judgments are handed to
 * `freeze` before any judgment is matched to its trial.
 */
import { judgmentCostUSD, passes, requiredCheckScore } from "./judgment.ts";
import type { CandidateResult, ContextScore, ExperimentResult, HoldoutResult, Judgment, Outcome, Rubric, Task, Trial, TrialFeedback, Variant, VariantSummary } from "./models.ts";

/** A captured outcome without its trial ID, as the judge gets it. */
export type BlindOutcome = Omit<Extract<Outcome, { kind: "captured" }>, "trialId">;

export type ExperimentSteps = {
  runTrial: (trial: Trial) => Promise<Outcome>;
  /** Judges one captured outcome under a blind ID. */
  judge: (blindId: string, outcome: BlindOutcome) => Promise<Judgment>;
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
 * Compares each candidate with the shared baseline. A trial passes when its judgment passes. Any trial of the candidate
 * or the baseline without a captured outcome or a scored judgment makes that candidate's comparison `incomplete`;
 * otherwise it is `accepted` when its pass rate is strictly higher than the baseline's and at least the target.
 */
function summarize(
  experimentId: string,
  rubric: Rubric,
  target: number,
  trials: ReadonlyArray<Trial>,
  assignment: Readonly<Record<string, string>>,
  judgments: ReadonlyArray<Judgment>,
): ExperimentResult {
  const variantOf = new Map(trials.map((trial) => [trial.id, trial.variant]));
  const summary = (variant: Variant): VariantSummary => {
    const scored = judgments.filter(
      (judgment): judgment is Extract<Judgment, { kind: "scored" }> =>
        judgment.kind === "scored" && variantOf.get(assignment[judgment.blindId] ?? "") === variant,
    );
    const passed = scored.filter((judgment) => passes(rubric, judgment)).length;
    const count = trials.filter((trial) => trial.variant === variant).length;
    return { trials: count, scored: scored.length, passes: passed, passRate: scored.length === count ? passed / count : null };
  };
  const baseline = summary("baseline");
  const names = [...new Set(trials.flatMap((trial) => (trial.variant === "baseline" ? [] : [trial.variant])))];
  const candidates = Object.fromEntries(
    names.map((name): [string, CandidateResult] => {
      const candidate = summary(name);
      const decision = comparePassRates(baseline.passRate, candidate.passRate, target);
      return [name, { ...candidate, decision }];
    }),
  );
  return { experimentId, target, baseline, candidates };
}

function comparePassRates(baseline: number | null, candidate: number | null, target: number): CandidateResult["decision"] {
  if (baseline === null || candidate === null) {
    return "incomplete";
  }
  return candidate > baseline && candidate >= target ? "accepted" : "not-accepted";
}

/** The trials and passes of `summaries` together; a missing summary adds none. */
const pool = (summaries: ReadonlyArray<VariantSummary | undefined>) =>
  summaries.reduce((sum, summary) => ({ trials: sum.trials + (summary?.trials ?? 0), passes: sum.passes + (summary?.passes ?? 0) }), { trials: 0, passes: 0 });

/** The result of a candidate whose search selected no change: nothing ran for it, and it is not accepted. */
export const notCompared: CandidateResult = { trials: 0, scored: 0, passes: 0, passRate: null, decision: "not-accepted" };

/**
 * Pools the holdout tasks' results per candidate: a candidate is accepted when it passes strictly more holdout trials
 * than the baseline. A holdout task without a complete comparison for the candidate, or without any result for it,
 * makes its decision `incomplete`, and so does a mix of compared tasks and tasks whose search selected no change; when
 * none was compared it is `not-accepted`.
 */
export function poolHoldout(tasks: ReadonlyArray<string>, results: ReadonlyMap<string, ExperimentResult>): HoldoutResult {
  const ran = tasks.map((id) => results.get(id));
  const baseline = pool(ran.map((result) => result?.baseline));
  const names = [...new Set(ran.flatMap((result) => Object.keys(result?.candidates ?? {})))];
  const candidates = Object.fromEntries(
    names.map((name) => {
      const entries = ran.map((result) => result?.candidates[name]);
      const pooled = pool(entries);
      return [name, { ...pooled, decision: holdoutDecision(entries, pooled.passes, baseline.passes) }] as const;
    }),
  );
  return { tasks: [...tasks], baseline, candidates };
}

function holdoutDecision(entries: ReadonlyArray<CandidateResult | undefined>, passes: number, baseline: number): CandidateResult["decision"] {
  if (entries.some((entry) => entry === undefined || entry.decision === "incomplete")) {
    return "incomplete";
  }
  // Only `notCompared` has no trials: every experiment runs at least one per variant.
  const compared = entries.filter((entry) => entry?.trials !== 0).length;
  if (compared > 0 && compared < entries.length) {
    return "incomplete";
  }
  return passes > baseline ? "accepted" : "not-accepted";
}

type Judged = { assignment: Record<string, string>; judgments: Array<Judgment> };

/** Gives each captured outcome a fresh blind ID, judges them in a shuffled order and freezes the judgments before unblinding. */
async function judgeBlind(outcomes: ReadonlyArray<Outcome>, steps: ExperimentSteps): Promise<Judged> {
  const blinded = shuffle(
    outcomes.flatMap((outcome) => (outcome.kind === "captured" ? [{ blindId: steps.blindId(), outcome }] : [])),
    steps.random,
  );
  const judgments = await mapConcurrently(blinded, steps.concurrency, ({ blindId, outcome: { trialId: _, ...outcome } }) => steps.judge(blindId, outcome));
  await steps.freeze(judgments);
  return { assignment: Object.fromEntries(blinded.map(({ blindId, outcome }) => [blindId, outcome.trialId])), judgments };
}

/**
 * Runs the experiment of the task with ID `experimentId`: the baseline and each of `candidates`, or the baseline alone
 * when there are none. How its trials run is up to `steps`.
 */
export async function runExperiment(
  experimentId: string,
  task: Pick<Task, "judgment" | "experiment">,
  candidates: ReadonlyArray<string>,
  steps: ExperimentSteps,
): Promise<ExperimentRun> {
  const trials = ["baseline", ...candidates].flatMap((variant) =>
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
 * Scores one context's judged search trials for the optimizer: each trial's full response, whether it passed, the
 * fraction of required checks it passed, the judge's reasons for the required checks it failed, and the cost of its
 * sessions and judge calls. Passed and optional checks give no reasons; the judgments keep them. A trial without an
 * outcome or a scored judgment makes the score `incomplete`, never a failure.
 */
function scoreProposal(rubric: Rubric, outcomes: ReadonlyArray<Outcome>, judged: Judged): ContextScore {
  const byTrial = new Map(judged.judgments.map((judgment) => [judged.assignment[judgment.blindId], judgment]));
  const costUSD =
    outcomes.reduce((sum, outcome) => sum + (outcome.kind === "captured" ? outcome.session.costUSD : (outcome.costUSD ?? 0)), 0) +
    judged.judgments.reduce((sum, judgment) => sum + judgmentCostUSD(judgment), 0);
  const errors: Array<string> = [];
  const feedback: Array<TrialFeedback> = [];
  for (const outcome of outcomes) {
    const judgment = byTrial.get(outcome.trialId);
    if (outcome.kind === "error") {
      errors.push(`${outcome.trialId}: ${outcome.error}`);
    } else if (judgment?.kind === "scored") {
      feedback.push(trialFeedback(rubric, outcome, judgment));
    } else {
      errors.push(`${outcome.trialId}: ${judgment?.error ?? "not judged"}`);
    }
  }
  if (errors.length > 0) {
    return { kind: "incomplete", errors, costUSD };
  }
  return { kind: "scored", feedback, costUSD };
}

function trialFeedback(
  rubric: Rubric,
  outcome: Extract<Outcome, { kind: "captured" }>,
  judgment: Extract<Judgment, { kind: "scored" }>,
): TrialFeedback {
  const reasons = rubric.checks.flatMap((check) => {
    const verdict = judgment.checks[check.id];
    return check.required && verdict && !verdict.passed ? [verdict.reason] : [];
  });
  return {
    trialId: outcome.trialId, response: outcome.session.response, reasons,
    passed: passes(rubric, judgment), score: requiredCheckScore(rubric, judgment),
  };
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
