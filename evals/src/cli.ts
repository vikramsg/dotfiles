/**
 * Runs the experiment of each task an experiment definition declares, with real models, and writes the results to a new directory.
 *
 *   node src/cli.ts <experiment.ts> --out <new dir> --budget-usd <n> [--only <task id>] [--trials <n>]
 *
 * The upstream API key comes from EVALS_AZURE_API_KEY and is used only by the host relay. `--only` runs one task and
 * `--trials` overrides every task's trials per variant, for a pilot. New sessions stop starting once the recorded cost
 * passes the budget; the comparison is then incomplete. `run.json` in the output directory holds the resolved run
 * configuration and the run's totals. Progress is logged as JSON lines to stderr and to `run.log` in the output directory.
 */
import { randomBytes, randomInt } from "node:crypto";
import { mkdir, mkdtemp, realpath, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join, relative, resolve } from "node:path";
import { parseArgs } from "node:util";
import { pino } from "pino";
import type { Logger } from "pino";
import { z } from "zod";
import { runTrial } from "./execution.ts";
import { optimizeContext } from "./ax.ts";
import { evaluateProposal, runExperiment } from "./experiment.ts";
import type { ExperimentSteps } from "./experiment.ts";
import { copyUpstreams, fetchUpstreams, hostGit, planFixture, readContext, readTree, taskPaths } from "./fixture.ts";
import type { FixturePlan, Git, Tree } from "./fixture.ts";
import { judgeOutcome, passes } from "./judgment.ts";
import { Definition } from "./models.ts";
import type { FixedExecution, Judgment, OptimizationResult, Outcome, Rubric, RunConfiguration, SearchExecution, Task, TaskExecution, Trial } from "./models.ts";
import { linePrinter } from "./print.ts";
import { startRelay } from "./relay.ts";
import { openSandbox } from "./sandbox.ts";
import type { SessionHost, SessionJob } from "./environment.ts";

/** An experiment definition module; its default export is checked by calling it and parsing the result with `Definition`. */
const DefinitionModule = z.object({
  default: z.custom<(git: Git) => Promise<z.input<typeof Definition>>>((value) => typeof value === "function"),
});

/**
 * Selects the tasks to run and resolves the run's configuration: the definition's shared parts with the limits this
 * run applies, and each selected task with `trials` in place of its trials per variant. The configuration lists each
 * task's checks but leaves out the judge's materials and example.
 */
export function resolveRun(
  definition: Definition,
  options: { definitionPath: string; budgetUSD: number; only: string | undefined; trials: number | undefined },
  context: { started: Date; runtime: { platform: string; node: string } },
): { tasks: Record<string, Task>; configuration: RunConfiguration } {
  const selected = Object.entries(definition.tasks)
    .filter(([id]) => !options.only || id === options.only)
    .map(([id, task]): [string, Task] => [id, { ...task, experiment: { ...task.experiment, trialsPerVariant: options.trials ?? task.experiment.trialsPerVariant } }]);
  if (selected.length === 0) {
    throw new Error(`no task with id ${options.only}; the definition declares ${Object.keys(definition.tasks).join(", ")}`);
  }
  const started = context.started.toISOString();
  const { reference } = definition.judgment;
  const configuration: RunConfiguration = {
    // The run ID is the UTC start time to the second, such as 2026-12-12T170544Z.
    run: { id: `${started.slice(0, 19).replaceAll(":", "")}Z`, started, definition: { path: options.definitionPath } },
    environment: {
      runtime: context.runtime,
      // Each session sends one request per model step; 200 bounds a looping session well above the steps a task needs.
      model: { ...definition.environment.model, maxRequestsPerSession: 200 },
    },
    execution: { harness: { ...definition.execution.harness, sessionTimeoutMinutes: 30 }, fixture: definition.execution.fixture },
    judgment: { harness: { ...definition.judgment.harness, judgmentTimeoutMinutes: 15 }, judgmentsPerOutcome: 1, ...(reference && { reference }) },
    experiment: { orchestration: { concurrency: 3, order: "shuffled", budgetUSD: options.budgetUSD }, acceptance: "higher-than-baseline-and-at-least-target" },
    tasks: Object.fromEntries(
      selected.map(([id, task]) => {
        const ids = (required: boolean) => task.judgment.checks.filter((check) => check.required === required).map((check) => check.id);
        return [id, { execution: task.execution, judgment: { checks: { required: ids(true), reported: ids(false) } }, experiment: task.experiment }];
      }),
    ),
  };
  return { tasks: Object.fromEntries(selected), configuration };
}

/** What every trial, judgment and optimizer call of a run shares: the sandbox host, the stop signal, the budget and the progress log. */
type RunContext = {
  host: SessionHost;
  git: Git;
  /** Fills a task session's upstream directory; absent when the fixture has no upstream repositories. */
  upstream?: SessionJob["upstream"];
  signal: AbortSignal;
  admit: () => boolean;
  spend: (costUSD: number) => void;
  concurrency: number;
  log: Logger;
};

const notStarted = "not started: the run was stopped or the budget was spent";

/**
 * The execution a task's experiment runs. A given context change is used as is; an optimization runs `search`, which
 * must have frozen its result before it returns, and its selected change takes the optimization's place. Null when the
 * search selected nothing, so there is nothing to compare.
 */
export async function fixedExecution(execution: TaskExecution, search: (execution: SearchExecution) => Promise<OptimizationResult>): Promise<FixedExecution | null> {
  if (!("optimization" in execution)) {
    return execution;
  }
  const { selectedChange } = await search(execution);
  const { optimization: _, ...common } = execution;
  return selectedChange ? { ...common, contextChange: selectedChange } : null;
}

/** Steps that run a task's trials with the plan `planOf` picks and judge them blind, writing outcomes and judgments to `dir`. */
function trialSteps(
  run: RunContext,
  task: { execution: Pick<FixedExecution, "prompt" | "outcome" | "stopCondition">; judgment: Rubric },
  configuration: RunConfiguration,
  dir: string,
  planOf: (trial: Trial) => FixturePlan,
): ExperimentSteps {
  const { execution, judgment: judging } = configuration;
  return {
    concurrency: run.concurrency,
    random: () => randomInt(2 ** 32) / 2 ** 32,
    blindId: () => randomBytes(6).toString("hex"),
    runTrial: async (trial) => {
      const admitted = run.admit();
      if (admitted) {
        run.log.info({ trialId: trial.id }, "trial started");
      }
      const outcome: Outcome = !admitted
        ? { kind: "error", trialId: trial.id, error: notStarted }
        : await runTrial(
            run.host,
            run.git,
            trial,
            {
              prompt: task.execution.prompt,
              stopCondition: task.execution.stopCondition ?? { kind: "completion" },
              harness: execution.harness,
              outcome: task.execution.outcome,
              plan: planOf(trial),
              ...(run.upstream && { upstream: run.upstream }),
              timeoutMs: execution.harness.sessionTimeoutMinutes * 60_000,
            },
            run.signal,
          );
      if (outcome.kind === "captured") {
        run.spend(outcome.session.costUSD);
        run.log.info({ trialId: trial.id, costUSD: outcome.session.costUSD }, "trial finished");
      } else {
        run.log.info({ trialId: trial.id, error: outcome.error }, "trial errored");
      }
      await writeFile(join(dir, `outcome-${trial.id}.json`), JSON.stringify(outcome, null, 2));
      return outcome;
    },
    judge: async (blindId, submission) => {
      const judgment: Judgment = !run.admit()
        ? { kind: "error", blindId, error: notStarted }
        : await judgeOutcome(run.host, judging.harness, task.judgment, blindId, submission, { timeoutMs: judging.harness.judgmentTimeoutMinutes * 60_000, signal: run.signal });
      if (judgment.kind === "scored") {
        run.spend(judgment.session.costUSD);
      }
      // The blind ID and verdict only: a trial ID or variant would unblind the judgment.
      const verdict = judgment.kind === "scored" ? (passes(task.judgment, judgment) ? "passed" : "failed") : "error";
      run.log.info({ blindId, verdict, costUSD: judgment.kind === "scored" ? judgment.session.costUSD : 0 }, "judgment recorded");
      return judgment;
    },
    freeze: (judgments) => writeFile(join(dir, "judgments.json"), JSON.stringify(judgments, null, 2), { flag: "wx" }),
  };
}

/**
 * Searches for a task's context change, writing each searched context's trials to `<dir>/search/` and the search
 * result, with its selected change, to `<dir>/optimization.json` before the task's experiment can start.
 */
async function searchContext(
  run: RunContext,
  task: { id: string; execution: SearchExecution; judgment: Rubric },
  inputs: { configuration: RunConfiguration; base: Tree; change: Tree; relay: { url: string; issueToken(): string }; dir: string },
): Promise<OptimizationResult> {
  const { configuration, base, change, relay, dir } = inputs;
  const { fixture } = configuration.execution;
  const { withheld, optimization } = task.execution;
  const starting = planFixture(fixture, { withheld, contextChange: null }, base, change);
  const contexts = optimization.editablePaths.map((path) => readContext(starting, path));
  await mkdir(join(dir, "search"));
  const result = await optimizeContext(optimization, { prompt: task.execution.prompt, model: configuration.environment.model }, contexts, {
    taskPaths: taskPaths(starting, contexts),
    model: { url: relay.url, token: relay.issueToken(), fetch },
    admit: run.admit,
    spend: run.spend,
    evaluate: async (proposal, slots) => {
      const name = proposal?.id ?? "starting";
      const searchDir = join(dir, "search", `${name}-${slots.join("-")}`);
      await mkdir(searchDir);
      const plan = proposal ? planFixture(fixture, { withheld, contextChange: proposal.contextChange }, base, change) : starting;
      const trials = slots.map((slot): Trial => ({ id: `${task.id}-search-${name}-${slot}`, experimentId: `${task.id}-search`, variant: proposal ? "candidate" : "baseline", index: slot }));
      const evaluated = await evaluateProposal(task.judgment, trials, trialSteps(run, task, configuration, searchDir, () => plan));
      await writeFile(join(searchDir, "assignment.json"), JSON.stringify({ blindIds: evaluated.judged.assignment }, null, 2));
      const { score } = evaluated;
      const passed = score.kind === "scored" ? score.feedback.filter((feedback) => feedback.passed).length : null;
      run.log.info({ taskId: task.id, proposalId: name, contextChange: proposal?.contextChange ?? null, slots, passed, costUSD: score.costUSD }, score.kind === "scored" ? "proposal scored" : "proposal incomplete");
      return score;
    },
  });
  await writeFile(join(dir, "optimization.json"), JSON.stringify(result, null, 2), { flag: "wx" });
  return result;
}

/** Runs each selected task's experiment and prints each result as a line of compact JSON. */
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
  const repository = resolve(packageRoot, "..");
  const git = hostGit(repository);
  const { default: load } = DefinitionModule.parse(await import(resolve(options.definition)));
  const definition = Definition.parse(await load(git));
  const { tasks, configuration } = resolveRun(
    definition,
    { definitionPath: relative(repository, resolve(options.definition)), budgetUSD: options.budgetUSD, only: options.only, trials: options.trials },
    { started: new Date(), runtime: { platform: process.platform, node: process.versions.node } },
  );
  const out = resolve(options.out);
  await mkdir(out);
  const log = pino({}, pino.multistream([{ stream: pino.destination(2) }, { stream: pino.destination(join(out, "run.log")) }]));

  // SIGINT stops running sessions; passing the budget only stops new ones from starting.
  const stop = new AbortController();
  process.once("SIGINT", () => stop.abort());
  const { budgetUSD, concurrency } = configuration.experiment.orchestration;
  let spentUSD = 0;
  const spend = (costUSD: number) => {
    spentUSD += costUSD;
  };
  const admit = () => !stop.signal.aborted && spentUSD <= budgetUSD;

  // Sessions read their inputs from the resolved configuration, so run.json records what ran; only each task's rubric comes from `tasks`.
  const { execution } = configuration;
  const { model } = configuration.environment;
  await using relay = await startRelay({ upstream: new URL(model.upstream), model: model.id, apiKey: options.apiKey, maxRequestsPerToken: model.maxRequestsPerSession });
  const allowedHosts = [new URL(relay.url).host];
  await using sandbox = await openSandbox(allowedHosts);
  const sessionsRoot = await realpath(await mkdtemp(join(tmpdir(), "evals-sessions-")));
  const runtime = { node: await realpath(join(packageRoot, "node_modules", ".bin", "node")), packageRoot };
  const host: SessionHost = { model, sandbox, relay, allowedHosts, runtime, sessionsRoot };
  const searches: Record<string, OptimizationResult["cost"] & { selected: boolean }> = {};
  try {
    const { fixture } = execution;
    // Fetched once for the run. The cache sits in the sessions root but outside every session, whose policy denies reading it.
    const upstreams = fixture.upstreamRepositories ?? {};
    const cache = join(sessionsRoot, "upstream-cache");
    await mkdir(cache);
    await fetchUpstreams(git, upstreams, cache);
    const names = Object.keys(upstreams);
    const run: RunContext = {
      host,
      git,
      ...(names.length > 0 && { upstream: (directory: string) => copyUpstreams(git, names, cache, directory) }),
      signal: stop.signal,
      admit,
      spend,
      concurrency,
      log,
    };
    const [base, change] = await Promise.all([readTree(git, fixture.baseCommit), readTree(git, fixture.changeCommit)]);
    for (const [id, task] of Object.entries(tasks)) {
      const dir = join(out, id);
      await mkdir(dir);
      const fixed = await fixedExecution(task.execution, async (execution) => {
        const searched = await searchContext(run, { id, execution, judgment: task.judgment }, { configuration, base, change, relay, dir });
        searches[id] = { ...searched.cost, selected: searched.selectedChange !== null };
        const selected = searched.proposals.find(({ proposal }) => proposal.contextChange === searched.selectedChange);
        log.info({ taskId: id, proposalId: selected?.proposal.id ?? null, score: selected?.score ?? null, ...searched.cost }, selected ? "change selected" : "no change selected");
        print(JSON.stringify({ search: id, starting: searched.starting.score, proposals: searched.proposals.map(({ proposal, score }) => ({ id: proposal.id, score })) }));
        return searched;
      });
      if (!fixed) {
        continue;
      }
      const plans = {
        baseline: planFixture(fixture, { ...fixed, contextChange: null }, base, change),
        candidate: planFixture(fixture, fixed, base, change),
      };
      const steps = trialSteps(run, { execution: fixed, judgment: task.judgment }, configuration, dir, (trial) => plans[trial.variant]);
      const result = await runExperiment(id, task, steps);
      await writeFile(join(dir, "assignment.json"), JSON.stringify({ order: result.order, blindIds: result.assignment }, null, 2));
      await writeFile(join(dir, "result.json"), JSON.stringify(result.result, null, 2));
      const { decision, baseline, candidate } = result.result;
      log.info({ taskId: id, decision, baselinePassRate: baseline.passRate, candidatePassRate: candidate.passRate, spentUSD }, "comparison decided");
      print(JSON.stringify(result.result));
    }
  } finally {
    await rm(sessionsRoot, { recursive: true, force: true });
    await writeFile(
      join(out, "run.json"),
      JSON.stringify(
        {
          ...configuration,
          run: { ...configuration.run, finished: new Date().toISOString() },
          totals: { spentUSD, stopped: stop.signal.aborted, overBudget: spentUSD > budgetUSD, ...(Object.keys(searches).length > 0 && { searches }) },
        },
        null,
        2,
      ),
    );
  }
}

if (import.meta.main) {
  const stdout = linePrinter(process.stdout);
  await main(stdout.print);
  // After main, so a stdout failure is reported once run.json is written and the relay and sandbox are closed.
  await stdout.flushed();
}
