/**
 * Runs one task's experiment in phases, each a set of variants' trials in a shuffled order followed by a blind judgment
 * of each captured outcome: the baseline first, then every candidate, all compared with that one baseline. Also runs
 * one context's search trials for an optimization, judged the same way. Each phase's judgments are handed to `freeze`
 * before any of them is matched to its trial.
 */
import { agentReply, judgmentCostUSD, passes, submissionOf } from "./judgment.ts";
import type { Submission } from "./judgment.ts";
import type { BaselineSummary, ContextScore, ExperimentResult, HoldoutResult, Judgment, Outcome, OutcomeSpec, Rubric, Trial, Variant } from "./models.ts";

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

/** One phase of an experiment: the trials of some variants, run in a shuffled order and judged blind together. */
export type PhaseRun = {
  trials: Array<Trial>;
  /** Trial IDs in the order they started. */
  order: Array<string>;
  outcomes: Array<Outcome>;
  /** Blind ID to trial ID, for every captured outcome. */
  assignment: Record<string, string>;
  judgments: Array<Judgment>;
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

const isScored = (judgment: Judgment): judgment is Extract<Judgment, { kind: "scored" }> => judgment.kind === "scored";

/**
 * Compares each candidate with the one baseline. A trial passes when its judgment passes. A baseline trial without a
 * captured outcome or a scored judgment makes every comparison `incomplete`. Otherwise a candidate with no trials,
 * whose search selected no change, is `not-accepted`; one with such a trial of its own is `incomplete`; and one is
 * `accepted` when its pass rate is strictly higher than the baseline's and at least the target.
 */
export function summarize(experimentId: string, rubric: Rubric, target: number, phases: ReadonlyArray<PhaseRun>, candidates: ReadonlyArray<string>): ExperimentResult {
  const trials = phases.flatMap((phase) => phase.trials);
  const variantOf = new Map(trials.map((trial) => [trial.id, trial.variant]));
  const trialOf = (blindId: string) => phases.map((phase) => phase.assignment[blindId]).find((id) => id !== undefined) ?? "";
  const judgments = phases.flatMap((phase) => phase.judgments).filter(isScored);
  const summary = (variant: Variant) => {
    const scored = judgments.filter((judgment) => variantOf.get(trialOf(judgment.blindId)) === variant);
    const passed = scored.filter((judgment) => passes(rubric, judgment)).length;
    const count = trials.filter((trial) => trial.variant === variant).length;
    return { trials: count, scored: scored.length, passes: passed, passRate: scored.length === count && count > 0 ? passed / count : null };
  };
  const baseline = summary("baseline");
  const decided = candidates.map((name) => {
    const candidate = summary(name);
    const decision =
      baseline.passRate === null
        ? "incomplete"
        : candidate.trials === 0
          ? "not-accepted"
          : candidate.passRate === null
            ? "incomplete"
            : candidate.passRate > baseline.passRate && candidate.passRate >= target
              ? "accepted"
              : "not-accepted";
    return [name, { ...candidate, decision }] as const;
  });
  return { experimentId, target, baseline, candidates: Object.fromEntries(decided) };
}

/**
 * A task's baseline phase as `checkBaseline` sees it: the baseline's summary and per-check pass and fail counts over its
 * scored judgments.
 */
export function baselineSummary(experimentId: string, rubric: Rubric, phase: PhaseRun): BaselineSummary {
  const scored = phase.judgments.filter(isScored);
  const checks = Object.fromEntries(
    rubric.checks.map(({ id }) => {
      const passed = scored.filter((judgment) => judgment.checks[id]?.passed === true).length;
      return [id, { passed, failed: scored.length - passed }];
    }),
  );
  return { ...summarize(experimentId, rubric, 0, [phase], []).baseline, checks };
}

/**
 * Pools the holdout tasks' results for each candidate name: it is accepted when its pooled pass rate is strictly higher
 * than the baseline's pooled rate and at least its pooled target, each task's target weighted by the candidate's trials
 * of that task. A holdout task without that candidate, without a complete comparison for it, or without any result
 * makes its decision `incomplete`, and so does a mix of compared tasks and tasks whose search selected no change; when
 * none was compared it is `not-accepted`.
 */
export function poolHoldout(tasks: ReadonlyArray<string>, results: ReadonlyMap<string, ExperimentResult>): HoldoutResult {
  const ran = tasks.map((id) => results.get(id));
  const names = [...new Set(ran.flatMap((result) => Object.keys(result?.candidates ?? {})))];
  const baseline = ran.reduce((sum, result) => ({ trials: sum.trials + (result?.baseline.trials ?? 0), passes: sum.passes + (result?.baseline.passes ?? 0) }), { trials: 0, passes: 0 });
  const pooled = names.map((name) => {
    const own = ran.map((result) => result?.candidates[name]);
    const candidate = own.reduce((sum, result) => ({ trials: sum.trials + (result?.trials ?? 0), passes: sum.passes + (result?.passes ?? 0) }), { trials: 0, passes: 0 });
    const compared = own.filter((result) => result !== undefined && result.trials !== 0).length;
    const complete = own.every((result) => result !== undefined && result.decision !== "incomplete") && (compared === 0 || compared === own.length);
    // Σ targetᵢ · trialsᵢ: the passes the pooled target asks for.
    const targetPasses = ran.reduce((sum, result) => sum + (result?.target ?? 0) * (result?.candidates[name]?.trials ?? 0), 0);
    const target = candidate.trials === 0 ? null : targetPasses / candidate.trials;
    // Cross-multiplied, so the rates compare exactly. The weighted sum can round a few units in the last place above an
    // exact count, such as 0.8 × 3 + 0.6 × 1; a margin that small leaves any real shortfall, such as 2 of 3 against
    // 0.6666666667, still short.
    const higher = candidate.passes * baseline.trials > baseline.passes * candidate.trials;
    const meetsTarget = target !== null && targetPasses - candidate.passes <= 8 * Number.EPSILON * Math.max(1, targetPasses);
    const decision = !complete ? "incomplete" : candidate.trials > 0 && higher && meetsTarget ? "accepted" : "not-accepted";
    return [name, { ...candidate, target, decision }] as const;
  });
  return { tasks: [...tasks], baseline, candidates: Object.fromEntries(pooled) };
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

/**
 * Runs one phase of the task with ID `experimentId`: `trialsPerVariant` trials of each of `variants`, in a shuffled
 * order, then a blind judgment of each captured outcome, frozen before it is matched to its trial. How trials run is up
 * to `steps`.
 */
export async function runPhase(experimentId: string, variants: ReadonlyArray<Variant>, trialsPerVariant: number, steps: ExperimentSteps): Promise<PhaseRun> {
  const trials = variants.flatMap((variant) =>
    Array.from({ length: trialsPerVariant }, (_, index): Trial => ({ id: `${experimentId}-${variant}-${index}`, experimentId, variant, index })),
  );
  const order = shuffle(trials, steps.random);
  const outcomes = await mapConcurrently(order, steps.concurrency, steps.runTrial);
  const { assignment, judgments } = await judgeBlind(outcomes, steps);
  return { trials, order: order.map((trial) => trial.id), outcomes, assignment, judgments };
}

/**
 * Scores one context's judged search trials for the optimizer: each trial's full response and the question form it
 * stopped at, whether it passed, the judge's reasons for the required checks it failed, and the cost of its sessions
 * and judge calls. Passed and optional checks give no reasons; the judgments keep them. A trial without an outcome or a scored judgment makes the score `incomplete`,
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
