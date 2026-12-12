/**
 * Runs an experiment definition with real models and writes the results to a new directory.
 *
 *   node src/cli.ts <experiment.ts> --out <new dir> --budget-usd <n> [--only <task id>] [--trials <n>]
 *
 * A definition declares either experiments, each a context change to compare with the starting context, or one
 * optimization, which searches for a context change and then compares the selected change in a fresh experiment.
 *
 * The upstream API key comes from EVALS_AZURE_API_KEY and is used only by the host relay. `--only` and `--trials`
 * apply to experiments: `--trials` overrides the trials per variant, for a pilot. The budget is an admission threshold:
 * once recorded cost passes it, no new session or optimizer model call starts, and work already running finishes. The
 * comparison is then incomplete.
 */
import { randomBytes, randomInt } from "node:crypto";
import { mkdir, mkdtemp, realpath, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { parseArgs } from "node:util";
import { z } from "zod";
import { optimizeContext } from "./ax.ts";
import { hostGit, planFixture, readContext, readTree, taskPaths } from "./fixture.ts";
import type { FixturePlan, Git } from "./fixture.ts";
import { judgeOutcome } from "./judge.ts";
import { Experiment, Optimization } from "./models.ts";
import type { Judgment, OptimizationResult, Outcome, Task, Trial } from "./models.ts";
import { evaluateProposal, runExperiment } from "./orchestrator.ts";
import type { ExperimentSteps } from "./orchestrator.ts";
import { linePrinter } from "./print.ts";
import { startRelay } from "./relay.ts";
import { openSandbox } from "./sandbox.ts";
import { runTrial } from "./trial.ts";
import type { SessionHost } from "./trial.ts";

/** What an experiment definition's default export resolves to. */
const Definition = z.union([
  z.object({ upstream: z.instanceof(URL), experiments: z.array(Experiment).min(1) }),
  z.object({ upstream: z.instanceof(URL), optimization: Optimization, evaluation: Experiment.pick({ trialsPerVariant: true, target: true }) }),
]);
/** An experiment definition module; its default export is checked by calling it and parsing the result with `Definition`. */
const DefinitionModule = z.object({
  default: z.custom<(git: Git) => Promise<z.input<typeof Definition>>>((value) => typeof value === "function"),
});

/** What every trial and judgment of a run shares: the sandbox host, the stop signal and the budget. */
type RunContext = { host: SessionHost; git: Git; signal: AbortSignal; admit: () => boolean; spend: (costUSD: number) => void };

/** Steps that run `task`'s trials with the plan `planOf` picks and judge them blind, writing outcomes and judgments to `dir`. */
function trialSteps(run: RunContext, task: Task, dir: string, planOf: (trial: Trial) => FixturePlan): ExperimentSteps {
  const notStarted = "not started: the run was stopped or the budget was spent";
  return {
    concurrency: 3,
    random: () => randomInt(2 ** 32) / 2 ** 32,
    blindId: () => randomBytes(6).toString("hex"),
    runTrial: async (trial) => {
      const outcome: Outcome = !run.admit()
        ? { kind: "error", trialId: trial.id, error: notStarted }
        : await runTrial(run.host, run.git, trial, { prompt: task.prompt, harness: task.harness, outcome: task.outcome, plan: planOf(trial), timeoutMs: 30 * 60_000 }, run.signal);
      if (outcome.kind === "captured") {
        run.spend(outcome.session.costUSD);
      }
      await writeFile(join(dir, `outcome-${trial.id}.json`), JSON.stringify(outcome, null, 2));
      return outcome;
    },
    judge: async (blindId, submission) => {
      const judgment: Judgment = !run.admit()
        ? { kind: "error", blindId, error: notStarted }
        : await judgeOutcome(run.host, task.judge, task.rubric, blindId, submission, { timeoutMs: 15 * 60_000, signal: run.signal });
      if (judgment.kind === "scored") {
        run.spend(judgment.session.costUSD);
      }
      return judgment;
    },
    freeze: (judgments) => writeFile(join(dir, "judgments.json"), JSON.stringify(judgments, null, 2), { flag: "wx" }),
  };
}

/** Runs one experiment into `<out>/<task id>/` and returns its result. */
async function experimentRun(run: RunContext, experiment: Experiment, out: string) {
  const { task } = experiment;
  const dir = join(out, task.id);
  await mkdir(dir);
  const [base, change] = await Promise.all([readTree(run.git, task.fixture.baseCommit), readTree(run.git, task.fixture.changeCommit)]);
  const plans = {
    baseline: planFixture(task.fixture, base, change, null),
    candidate: planFixture(task.fixture, base, change, experiment.contextChange),
  };
  const result = await runExperiment(experiment, trialSteps(run, task, dir, (trial) => plans[trial.variant]));
  await writeFile(join(dir, "assignment.json"), JSON.stringify({ order: result.order, blindIds: result.assignment }, null, 2));
  await writeFile(join(dir, "result.json"), JSON.stringify(result.result, null, 2));
  return result.result;
}

/**
 * Searches for a context change, writing each searched context's trials to `<out>/search/` and the frozen search
 * result, with its selected change, to `<out>/optimization.json` before any final trial starts.
 */
async function optimizationRun(run: RunContext, optimization: Optimization, relay: { url: string; issueToken(): string }, out: string) {
  const { task } = optimization;
  const [base, change] = await Promise.all([readTree(run.git, task.fixture.baseCommit), readTree(run.git, task.fixture.changeCommit)]);
  const starting = planFixture(task.fixture, base, change, null);
  const contexts = optimization.editablePaths.map((path) => readContext(starting, path));
  await mkdir(join(out, "search"));
  const result = await optimizeContext(optimization, contexts, {
    taskPaths: taskPaths(starting, contexts),
    model: { url: relay.url, token: relay.issueToken(), fetch },
    admit: run.admit,
    spend: run.spend,
    evaluate: async (proposal, slots) => {
      const id = proposal?.id ?? "starting";
      const dir = join(out, "search", `${id}-${slots.join("-")}`);
      await mkdir(dir);
      const plan = proposal ? planFixture(task.fixture, base, change, proposal.contextChange) : starting;
      const trials = slots.map((slot): Trial => ({ id: `${task.id}-search-${id}-${slot}`, experimentId: `${task.id}-search`, variant: proposal ? "candidate" : "baseline", index: slot }));
      const evaluated = await evaluateProposal(task, trials, trialSteps(run, task, dir, () => plan));
      await writeFile(join(dir, "assignment.json"), JSON.stringify({ blindIds: evaluated.judged.assignment }, null, 2));
      return evaluated.score;
    },
  });
  await writeFile(join(out, "optimization.json"), JSON.stringify(result, null, 2), { flag: "wx" });
  return result;
}

/** Runs the definition and prints each result as a line of compact JSON. */
async function main(print: (line: string) => void): Promise<void> {
  const { positionals, values } = parseArgs({
    allowPositionals: true,
    options: { out: { type: "string" }, "budget-usd": { type: "string" }, only: { type: "string" }, trials: { type: "string" } },
  });
  const options = z
    .object({
      definition: z.string(),
      out: z.string(),
      budgetUSD: z.coerce.number().positive(),
      only: z.string().optional(),
      trials: z.coerce.number().int().positive().optional(),
      apiKey: z.string().min(1),
    })
    .parse({ definition: positionals[0], out: values.out, budgetUSD: values["budget-usd"], only: values.only, trials: values.trials, apiKey: process.env.EVALS_AZURE_API_KEY });
  // Only the relay holds the key; no child process inherits it.
  delete process.env.EVALS_AZURE_API_KEY;

  const packageRoot = await realpath(resolve(import.meta.dirname, ".."));
  const git = hostGit(resolve(packageRoot, ".."));
  const { default: load } = DefinitionModule.parse(await import(resolve(options.definition)));
  const loaded = Definition.parse(await load(git));
  if ("optimization" in loaded && (options.only !== undefined || options.trials !== undefined)) {
    throw new Error("--only and --trials apply to experiment definitions, not to an optimization");
  }
  const experiments = "experiments" in loaded ? loaded.experiments.filter((experiment) => !options.only || experiment.task.id === options.only).map((experiment) => ({ ...experiment, trialsPerVariant: options.trials ?? experiment.trialsPerVariant })) : [];
  if ("experiments" in loaded && experiments.length === 0) {
    throw new Error(`no task with id ${options.only}; the definition declares ${loaded.experiments.map((e) => e.task.id).join(", ")}`);
  }
  const tasks = "optimization" in loaded ? [loaded.optimization.task] : experiments.map((experiment) => experiment.task);
  const model = tasks[0]?.harness.model.id;
  if (tasks.some((task) => task.harness.model.id !== model || task.judge.model.id !== model) || ("optimization" in loaded && loaded.optimization.model.id !== model)) {
    throw new Error("the relay serves one model; every harness, judge and optimizer model must use it");
  }
  if (model === undefined) {
    throw new Error("the definition declares no task");
  }
  const out = resolve(options.out);
  await mkdir(out);

  // SIGINT stops running sessions; passing the budget only stops new work from starting.
  const stop = new AbortController();
  process.once("SIGINT", () => stop.abort());
  let spentUSD = 0;
  const spend = (costUSD: number) => {
    spentUSD += costUSD;
  };
  const admit = () => !stop.signal.aborted && spentUSD <= options.budgetUSD;

  // Each session sends one request per model step; 200 bounds a looping session well above the steps a task needs.
  await using relay = await startRelay({ upstream: loaded.upstream, model, apiKey: options.apiKey, maxRequestsPerToken: 200 });
  const allowedHosts = [new URL(relay.url).host];
  await using sandbox = await openSandbox(allowedHosts);
  const sessionsRoot = await realpath(await mkdtemp(join(tmpdir(), "evals-sessions-")));
  const runtime = { node: await realpath(join(packageRoot, "node_modules", ".bin", "node")), packageRoot };
  const run: RunContext = { host: { sandbox, relay, allowedHosts, runtime, sessionsRoot }, git, signal: stop.signal, admit, spend };
  const started = new Date();
  /** What run.json records beyond times and spend: the settings of each phase, the search cost and any error. */
  const record: { experiments?: Array<object>; search?: object; searchCost?: OptimizationResult["cost"]; final?: object; error?: string } = {};
  try {
    if ("optimization" in loaded) {
      const { optimization, evaluation } = loaded;
      record.search = { task: optimization.task.id, editablePaths: optimization.editablePaths, maxProposals: optimization.maxProposals, trialsPerProposal: optimization.trialsPerProposal, optimizerModel: optimization.model, optimizerPrice: optimization.price, harness: optimization.task.harness, judge: optimization.task.judge };
      const searched = await optimizationRun(run, optimization, relay, out);
      record.searchCost = searched.cost;
      print(JSON.stringify({ search: { starting: searched.starting.score, proposals: searched.proposals.map(({ proposal, score }) => ({ id: proposal.id, score })), selected: searched.selectedChange !== null } }));
      if (searched.selectedChange) {
        const experiment: Experiment = { task: optimization.task, contextChange: searched.selectedChange, ...evaluation };
        record.final = { task: experiment.task.id, trialsPerVariant: experiment.trialsPerVariant, target: experiment.target, harness: experiment.task.harness, judge: experiment.task.judge };
        print(JSON.stringify(await experimentRun(run, experiment, out)));
      }
    } else {
      record.experiments = experiments.map(({ task, trialsPerVariant, target }) => ({ id: task.id, trialsPerVariant, harness: task.harness, judge: task.judge, target }));
      for (const experiment of experiments) {
        print(JSON.stringify(await experimentRun(run, experiment, out)));
      }
    }
  } catch (error) {
    record.error = error instanceof Error ? error.message : String(error);
    throw error;
  } finally {
    await rm(sessionsRoot, { recursive: true, force: true });
    await writeFile(
      join(out, "run.json"),
      JSON.stringify({ started: started.toISOString(), finished: new Date().toISOString(), spentUSD, budgetUSD: options.budgetUSD, stopped: stop.signal.aborted, overBudget: spentUSD > options.budgetUSD, ...record }, null, 2),
    );
  }
}

const stdout = linePrinter(process.stdout);
await main(stdout.print);
// After main, so a stdout failure is reported once run.json is written and the relay and sandbox are closed.
await stdout.flushed();
