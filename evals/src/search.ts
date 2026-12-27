import { mkdir, writeFile } from "node:fs/promises";
import { join } from "node:path";
import type { Logger } from "pino";
import type { Example, optimizeContext, SearchDeps } from "./ax.ts";
import { evaluateProposal } from "./experiment.ts";
import type { ExperimentSteps } from "./experiment.ts";
import { readContext, taskPaths } from "./fixture.ts";
import type { FixturePlan, FixturePlanner } from "./fixture.ts";
import type { ContextOptimization, ContextScore, FixtureSource, Model, OptimizationResult, Proposal, Rubric, Trial, TrialExecution, TrialFeedback } from "./models.ts";

export type SearchTask = { id: string; execution: TrialExecution; fixture: FixtureSource; judgment: Rubric };
type StartingTask = { task: SearchTask; starting: FixturePlan };

export type SearchPlan = {
  tasks: ReadonlyArray<SearchTask>;
  otherConsumers: ReadonlyArray<SearchTask>;
  optimization: ContextOptimization;
};

async function prepareSearch(search: SearchPlan, plan: FixturePlanner) {
  const { tasks, otherConsumers, optimization } = search;
  const prepare = async (task: SearchTask): Promise<StartingTask> => ({
    task, starting: await plan(task.fixture, { withheld: task.execution.withheld, contextChange: null }),
  });
  const [starting, others] = await Promise.all([Promise.all(tasks.map(prepare)), Promise.all(otherConsumers.map(prepare))]);
  const members = [...starting, ...others];
  const [contexts, ...remaining] = members.map(({ starting }) => optimization.editablePaths.map((path) => readContext(starting, path)));
  const initial = JSON.stringify(contexts);
  if (contexts === undefined || remaining.some((candidate) => JSON.stringify(candidate) !== initial)) {
    throw new Error(`the editable files must start the same in every task using the search: ${members.map(({ task }) => task.id).join(", ")}`);
  }
  const forbidden = starting.flatMap(({ task, starting }) => taskPaths(starting, task.execution, contexts));
  return { starting, contexts, taskPaths: [...new Set(forbidden)].sort() };
}

/** Evaluates in search task order and returns scored feedback in the order requested by the optimizer. */
export async function evaluateSearchBatch<T extends { task: { id: string } }>(
  tasks: ReadonlyArray<T>,
  examples: ReadonlyArray<Example>,
  evaluate: (task: T, slots: ReadonlyArray<number>) => Promise<ContextScore>,
): Promise<ContextScore> {
  const grouped = Map.groupBy(examples, (example) => example.task);
  const feedback = new Map<string, Map<number, TrialFeedback>>();
  let costUSD = 0;
  for (const entry of tasks) {
    const batch = grouped.get(entry.task.id);
    if (batch === undefined) {
      continue;
    }
    const slots = batch.map(({ slot }) => slot);
    const score = await evaluate(entry, slots);
    costUSD += score.costUSD;
    if (score.kind === "incomplete") {
      return { ...score, costUSD };
    }
    const bySlot = new Map<number, TrialFeedback>();
    for (const [index, slot] of slots.entries()) {
      const row = score.feedback[index];
      if (row !== undefined && !bySlot.has(slot)) {
        bySlot.set(slot, row);
      }
    }
    feedback.set(entry.task.id, bySlot);
  }
  return {
    kind: "scored", costUSD,
    feedback: examples.map(({ task, slot }) => {
      const row = feedback.get(task)?.get(slot);
      if (row === undefined) {
        throw new Error(`no feedback for ${task} slot ${slot}`);
      }
      return row;
    }),
  };
}

type SearchEffects = Pick<SearchDeps, "model" | "admit" | "spend"> & {
  plan: FixturePlanner;
  steps: (task: SearchTask, directory: string, plan: () => FixturePlan) => ExperimentSteps;
  optimize: typeof optimizeContext;
  log: Logger;
};

async function evaluateSearchTask(
  { task, starting }: StartingTask,
  slots: ReadonlyArray<number>,
  proposal: Proposal | null,
  directory: string,
  { plan, steps, log }: SearchEffects,
): Promise<ContextScore> {
  const name = proposal?.id ?? "starting";
  const dir = join(directory, `${name}-${task.id}-${slots.join("-")}`);
  await mkdir(dir);
  const fixture = proposal === null ? starting : await plan(task.fixture, { withheld: task.execution.withheld, contextChange: proposal.contextChange });
  const trials = slots.map((slot): Trial => ({
    id: `${task.id}-search-${name}-${slot}`, experimentId: `${task.id}-search`, variant: proposal?.id ?? "baseline", index: slot,
  }));
  const { score, judged } = await evaluateProposal(task.judgment, trials, steps(task, dir, () => fixture));
  await writeFile(join(dir, "assignment.json"), JSON.stringify({ blindIds: judged.assignment }, null, 2));
  const passed = score.kind === "scored" ? score.feedback.filter((feedback) => feedback.passed).length : null;
  const trialScores = score.kind === "scored" ? score.feedback.map((feedback) => feedback.score) : null;
  log.info({ taskId: task.id, proposalId: name, contextChange: proposal?.contextChange ?? null, slots, passed, trialScores, costUSD: score.costUSD }, score.kind === "scored" ? "proposal scored" : "proposal incomplete");
  return score;
}

/** Freezes the optimization result before returning a change that a comparison can use. */
export async function searchContext(search: SearchPlan, dir: string, model: Model, effects: SearchEffects): Promise<OptimizationResult> {
  const prepared = await prepareSearch(search, effects.plan);
  const batches = join(dir, "search");
  await mkdir(batches, { recursive: true });
  const tasks = search.tasks.map(({ id, execution }) => ({ id, prompt: execution.prompt }));
  const result = await effects.optimize(search.optimization, { tasks, model }, prepared.contexts, {
    model: effects.model,
    admit: effects.admit,
    spend: effects.spend,
    taskPaths: prepared.taskPaths,
    evaluate: (proposal, examples) => evaluateSearchBatch(prepared.starting, examples, (task, slots) => evaluateSearchTask(task, slots, proposal, batches, effects)),
  });
  await writeFile(join(dir, "optimization.json"), JSON.stringify(result, null, 2), { flag: "wx" });
  return result;
}
