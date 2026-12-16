/**
 * Runs the experiment of each task an experiment definition declares, with real models, and writes the raw results to
 * `.agents/evals/<run id>/` in the repository, which git ignores.
 *
 *   node src/cli.ts <experiment.ts> --budget-usd <n> [--only <task id>] [--trials <n>] [--concurrency <n>]
 *     [--candidate <name>]... | [--baseline-only]
 *
 * The Azure API key comes from EVALS_AZURE_API_KEY: judge and optimizer calls use it from the host, and Azure task
 * sessions inside the sandbox. When task sessions run on `claude-agent`, they sign in with the Claude subscription token
 * in EVALS_CLAUDE_CODE_OAUTH_TOKEN. `--only` runs one task, unless the definition has a `search`; `--trials` overrides
 * every task's trials per variant, for a pilot. `--candidate` compares only the named candidates with the baseline, and
 * `--baseline-only` runs no candidate, for calibrating the baseline. `--concurrency` defaults to 2 for `claude-agent`
 * sessions, which share one subscription, and to 3 otherwise. New sessions stop starting once the recorded cost passes
 * the budget; the comparison is then incomplete. `run.json` in the output directory holds the resolved run
 * configuration and the run's totals. Progress is logged as JSON lines to stderr and to `run.log` in the output
 * directory.
 */
import { randomBytes, randomInt } from "node:crypto";
import { mkdir, mkdtemp, realpath, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { dirname, join, relative, resolve } from "node:path";
import { parseArgs } from "node:util";
import { pino } from "pino";
import type { Logger } from "pino";
import { z } from "zod";
import { runTrial } from "./execution.ts";
import { optimizeContext } from "./ax.ts";
import { evaluateProposal, notCompared, poolHoldout, runExperiment } from "./experiment.ts";
import type { BlindOutcome, ExperimentSteps } from "./experiment.ts";
import { copyUpstreams, fetchUpstreams, hostGit, planFixture, readContext, readTree, taskPaths } from "./fixture.ts";
import type { FixturePlan, Git, Tree } from "./fixture.ts";
import { judgeOutcome, judgmentCostUSD, passes, submissionOf } from "./judgment.ts";
import { Definition } from "./models.ts";
import type {
  Candidate,
  ContextChange,
  ContextOptimization,
  ContextScore,
  ExperimentResult,
  FixtureSource,
  Judgment,
  OptimizationResult,
  Outcome,
  Rubric,
  RunConfiguration,
  Task,
  Trial,
  TrialExecution,
} from "./models.ts";
import { linePrinter } from "./print.ts";
import { openSandbox } from "./sandbox.ts";
import { sessionHosts } from "./environment.ts";
import type { SessionHost, SessionJob, SessionProvider } from "./environment.ts";

/** An experiment definition module; its default export is checked by calling it and parsing the result with `Definition`. */
const DefinitionModule = z.object({
  default: z.custom<(git: Git) => Promise<z.input<typeof Definition>>>((value) => typeof value === "function"),
});

/** Which candidates a run compares with the baseline: all of each task's, only the named ones, or none. */
export type CandidateSelection = { kind: "all" } | { kind: "named"; names: ReadonlyArray<string> } | { kind: "baseline-only" };

/**
 * Selects the tasks and candidates to run and resolves the run's configuration: the definition's shared parts with the
 * limits this run applies, and each selected task with only the selected candidates and `trials` in place of its trials
 * per variant. The configuration lists each task's checks but leaves out the judge's materials and example.
 */
export function resolveRun(
  definition: Definition,
  options: { definitionPath: string; budgetUSD: number; only: string | undefined; trials: number | undefined; candidates: CandidateSelection; concurrency: number | undefined },
  context: { started: Date; runtime: { platform: string; node: string } },
): { tasks: Record<string, Task>; configuration: RunConfiguration } {
  if (definition.search && options.only) {
    throw new Error("a definition with a search runs whole: its search and experiments share one selected change");
  }
  const { candidates: selection } = options;
  const selected = Object.entries(definition.tasks)
    .filter(([id]) => !options.only || id === options.only)
    .map(([id, task]): [string, Task] => {
      const candidates = Object.fromEntries(
        Object.entries(task.execution.candidates).filter(([name]) => selection.kind === "all" || (selection.kind === "named" && selection.names.includes(name))),
      );
      if (selection.kind === "named" && Object.keys(candidates).length === 0) {
        throw new Error(`task ${id} has none of the candidates ${selection.names.join(", ")}; it has ${Object.keys(task.execution.candidates).join(", ")}`);
      }
      return [id, { ...task, execution: { ...task.execution, candidates }, experiment: { ...task.experiment, trialsPerVariant: options.trials ?? task.experiment.trialsPerVariant } }];
    });
  if (selected.length === 0) {
    throw new Error(`no task with id ${options.only}; the definition declares ${Object.keys(definition.tasks).join(", ")}`);
  }
  // The definition's search runs only for a run that compares a candidate selecting its change.
  const search = selected.some(([, task]) => Object.values(task.execution.candidates).some((candidate) => "search" in candidate)) ? definition.search : undefined;
  const started = context.started.toISOString();
  const { reference } = definition.judgment;
  const { model, sessionModel } = definition.environment;
  const { price: _, ...modelSettings } = model;
  const session = sessionModel ?? modelSettings;
  const configuration: RunConfiguration = {
    // The run ID is the UTC start time to the second, such as 2026-12-12T170544Z.
    run: { id: `${started.slice(0, 19).replaceAll(":", "")}Z`, started, definition: { path: options.definitionPath } },
    environment: {
      runtime: context.runtime,
      model,
      // Each model step is one request; 200 bounds a looping session well above the steps a task needs.
      session: { model: session, maxStepsPerSession: 200 },
    },
    execution: { harness: { ...definition.execution.harness, sessionTimeoutMinutes: 30 }, fixture: definition.execution.fixture },
    judgment: { judgmentTimeoutMinutes: 15, judgmentsPerOutcome: 1, ...(reference && { reference }) },
    experiment: {
      // `claude-agent` sessions share one subscription and its rate limits.
      orchestration: { concurrency: options.concurrency ?? (session.providerID === "claude-agent" ? 2 : 3), order: "shuffled", budgetUSD: options.budgetUSD },
      acceptance: "higher-than-baseline-and-at-least-target",
      ...(search && { search }),
      ...(definition.holdout && { holdout: definition.holdout }),
    },
    tasks: Object.fromEntries(
      selected.map(([id, task]) => {
        const ids = (keep: (check: Rubric["checks"][number]) => boolean) => task.judgment.checks.filter(keep).map((check) => check.id);
        const checks = {
          required: ids((check) => check.required),
          reported: ids((check) => !check.required),
          precision: ids((check) => check.kind === "precision"),
          recall: ids((check) => check.kind === "recall"),
        };
        return [id, { execution: task.execution, judgment: { checks }, experiment: task.experiment }];
      }),
    ),
  };
  return { tasks: Object.fromEntries(selected), configuration };
}

/** What every trial, judgment and optimizer call of a run shares: the sandbox host, the Azure key, the stop signal, the budget and the progress log. */
type RunContext = {
  host: SessionHost;
  git: Git;
  /** Signs judge and optimizer calls to the Azure model. */
  azureApiKey: string;
  /** What fills a task session's upstream directory for `fixture`; undefined when it has no upstream repositories. */
  upstreamOf: (fixture: FixtureSource) => SessionJob["upstream"];
  signal: AbortSignal;
  admit: () => boolean;
  spend: (costUSD: number) => void;
  concurrency: number;
  log: Logger;
};

const notStarted = "not started: the run was stopped or the budget was spent";

/** A judgment's verdict for the progress log. */
function verdictLabel(rubric: Rubric, judgment: Judgment): "passed" | "failed" | "error" {
  switch (judgment.kind) {
    case "scored":
      return passes(rubric, judgment) ? "passed" : "failed";
    case "error":
      return "error";
    default:
      return judgment satisfies never;
  }
}

/**
 * The context change a candidate compares. A given change is used as is; an optimization runs `search`, which must
 * have frozen its result before it returns, and its selected change is used; a candidate that runs its definition's
 * search takes `shared`, that search's selected change. Null when the search selected no change that beat the starting
 * context, so there is nothing to compare.
 */
export async function candidateChange(
  candidate: Candidate,
  search: (optimization: ContextOptimization) => Promise<OptimizationResult>,
  shared: ContextChange | null,
): Promise<ContextChange | null> {
  if ("contextChange" in candidate) {
    return candidate.contextChange;
  }
  if ("search" in candidate) {
    return shared;
  }
  return (await search(candidate.optimization)).selectedChange;
}

/** Steps that run a task's trials with the plan `planOf` picks and judge them blind, writing outcomes and judgments to `dir`. */
function trialSteps(
  run: RunContext,
  task: { execution: TrialExecution; fixture: FixtureSource; judgment: Rubric },
  configuration: RunConfiguration,
  dir: string,
  planOf: (trial: Trial) => FixturePlan,
): ExperimentSteps {
  const { execution, judgment: judging } = configuration;
  const upstream = run.upstreamOf(task.fixture);
  const attemptTrial = async (trial: Trial): Promise<Outcome> => {
    if (!run.admit()) {
      return { kind: "error", trialId: trial.id, error: notStarted };
    }
    run.log.info({ trialId: trial.id }, "trial started");
    return runTrial(
      run.host,
      run.git,
      trial,
      {
        ...task.execution,
        stopCondition: task.execution.stopCondition ?? { kind: "completion" },
        harness: execution.harness,
        plan: planOf(trial),
        ...(upstream && { upstream }),
        timeoutMs: execution.harness.sessionTimeoutMinutes * 60_000,
      },
      run.signal,
    );
  };
  const attemptJudgment = async (blindId: string, outcome: BlindOutcome): Promise<Judgment> => {
    if (!run.admit()) {
      return { kind: "error", blindId, error: notStarted };
    }
    const { model } = configuration.environment;
    const judgeModel = { url: model.upstream, apiKey: run.azureApiKey, fetch, model };
    return judgeOutcome(judgeModel, task.judgment, blindId, submissionOf(task.execution.outcome, outcome), { timeoutMs: judging.judgmentTimeoutMinutes * 60_000, signal: run.signal });
  };
  return {
    concurrency: run.concurrency,
    random: () => randomInt(2 ** 32) / 2 ** 32,
    blindId: () => randomBytes(6).toString("hex"),
    runTrial: async (trial) => {
      const outcome = await attemptTrial(trial);
      switch (outcome.kind) {
        case "captured":
          run.spend(outcome.session.costUSD);
          run.log.info({ trialId: trial.id, costUSD: outcome.session.costUSD, end: outcome.session.end.kind }, "trial finished");
          break;
        case "error":
          run.spend(outcome.costUSD ?? 0);
          run.log.info({ trialId: trial.id, error: outcome.error, costUSD: outcome.costUSD }, "trial errored");
          break;
        default:
          outcome satisfies never;
      }
      await writeFile(join(dir, `outcome-${trial.id}.json`), JSON.stringify(outcome, null, 2));
      return outcome;
    },
    judge: async (blindId, outcome) => {
      const judgment = await attemptJudgment(blindId, outcome);
      const costUSD = judgmentCostUSD(judgment);
      run.spend(costUSD);
      // The blind ID and verdict only: a trial ID or variant would unblind the judgment.
      run.log.info({ blindId, verdict: verdictLabel(task.judgment, judgment), costUSD }, "judgment recorded");
      return judgment;
    },
    freeze: (judgments) => writeFile(join(dir, "judgments.json"), JSON.stringify(judgments, null, 2), { flag: "wx" }),
  };
}

/** Plans a fixture: its starting context, or with a context change applied. */
type Planner = (fixture: FixtureSource, task: { withheld: ReadonlyArray<string>; contextChange: ContextChange | null }) => Promise<FixturePlan>;

/** One task a search runs on: its execution, its fixture source and its rubric. */
type SearchTask = { id: string; execution: TrialExecution; fixture: FixtureSource; judgment: Rubric };

/**
 * Searches for one context change across `tasks`, writing each searched context's trials of each task to
 * `<dir>/search/` and the search result, with its selected change, to `<dir>/optimization.json` before any experiment
 * can start. The editable files must start the same in every task's fixture, so the change applies to each.
 */
async function searchContext(
  run: RunContext,
  search: { dir: string; tasks: ReadonlyArray<SearchTask>; optimization: ContextOptimization },
  inputs: { configuration: RunConfiguration; plan: Planner },
): Promise<OptimizationResult> {
  const { configuration, plan } = inputs;
  const { dir, tasks, optimization } = search;
  const starting = await Promise.all(tasks.map((task) => plan(task.fixture, { withheld: task.execution.withheld, contextChange: null })));
  const contextsOf = (start: FixturePlan) => optimization.editablePaths.map((path) => readContext(start, path));
  const [first, ...others] = starting.map(contextsOf);
  if (!first || others.some((contexts) => JSON.stringify(contexts) !== JSON.stringify(first))) {
    throw new Error("the editable files must start the same in every searched task's fixture");
  }
  await mkdir(join(dir, "search"), { recursive: true });
  const { model } = configuration.environment;
  const result = await optimizeContext(optimization, { tasks: tasks.map((task) => ({ id: task.id, prompt: task.execution.prompt })), model }, first, {
    taskPaths: [...new Set(starting.flatMap((start) => taskPaths(start, first)))].sort(),
    model: { url: model.upstream, apiKey: run.azureApiKey, fetch },
    admit: run.admit,
    spend: run.spend,
    evaluate: async (proposal, examples) => {
      const name = proposal?.id ?? "starting";
      const scores: Array<{ slots: Array<number>; score: ContextScore; task: string }> = [];
      for (const [index, task] of tasks.entries()) {
        const slots = examples.filter((example) => example.task === task.id).map((example) => example.slot);
        if (slots.length === 0) {
          continue;
        }
        const searchDir = join(dir, "search", `${name}-${task.id}-${slots.join("-")}`);
        await mkdir(searchDir);
        const taskPlan = proposal ? await plan(task.fixture, { withheld: task.execution.withheld, contextChange: proposal.contextChange }) : starting[index];
        if (!taskPlan) {
          throw new Error(`no starting plan for ${task.id}`);
        }
        // A proposal's trials are its own variant, named by its ID.
        const trials = slots.map((slot): Trial => ({ id: `${task.id}-search-${name}-${slot}`, experimentId: `${task.id}-search`, variant: proposal ? proposal.id : "baseline", index: slot }));
        const evaluated = await evaluateProposal(task.judgment, trials, trialSteps(run, task, configuration, searchDir, () => taskPlan));
        await writeFile(join(searchDir, "assignment.json"), JSON.stringify({ blindIds: evaluated.judged.assignment }, null, 2));
        const { score } = evaluated;
        const passed = score.kind === "scored" ? score.feedback.filter((feedback) => feedback.passed).length : null;
        run.log.info({ taskId: task.id, proposalId: name, contextChange: proposal?.contextChange ?? null, slots, passed, costUSD: score.costUSD }, score.kind === "scored" ? "proposal scored" : "proposal incomplete");
        scores.push({ slots, score, task: task.id });
      }
      const costUSD = scores.reduce((sum, { score }) => sum + score.costUSD, 0);
      const errors = scores.flatMap(({ score }) => (score.kind === "incomplete" ? score.errors : []));
      if (errors.length > 0) {
        return { kind: "incomplete", errors, costUSD };
      }
      // The feedback of each example, in the order of `examples`.
      const feedback = examples.map(({ task, slot }) => {
        const entry = scores.find((scored) => scored.task === task);
        const found = entry?.score.kind === "scored" ? entry.score.feedback[entry.slots.indexOf(slot)] : undefined;
        if (!found) {
          throw new Error(`no feedback for ${task} slot ${slot}`);
        }
        return found;
      });
      return { kind: "scored", feedback, costUSD };
    },
  });
  await writeFile(join(dir, "optimization.json"), JSON.stringify(result, null, 2), { flag: "wx" });
  return result;
}

/** The Claude Code executable `@anthropic-ai/claude-agent-sdk` ships for this platform, so the lockfile pins its version. */
async function claudeCodeExecutable(packageRoot: string): Promise<string> {
  const sdk = await realpath(join(packageRoot, "node_modules", "@anthropic-ai", "claude-agent-sdk"));
  return realpath(join(dirname(sdk), `claude-agent-sdk-${process.platform}-${process.arch}`, "claude"));
}

/** Runs each selected task's experiment and prints each result as a line of compact JSON. */
async function main(print: (line: string) => void): Promise<void> {
  const { positionals, values } = parseArgs({
    allowPositionals: true,
    options: {
      "budget-usd": { type: "string" },
      only: { type: "string" },
      trials: { type: "string" },
      concurrency: { type: "string" },
      candidate: { type: "string", multiple: true },
      "baseline-only": { type: "boolean" },
    },
  });
  const options = z
    .object({
      definition: z.string(),
      budgetUSD: z.coerce.number().positive(),
      only: z.string().optional(),
      trials: z.coerce.number().int().positive().optional(),
      concurrency: z.coerce.number().int().positive().optional(),
      candidates: z.array(z.string()).optional(),
      baselineOnly: z.boolean().optional(),
      azureApiKey: z.string().min(1),
      claudeToken: z.string().min(1).optional(),
    })
    .refine(({ candidates, baselineOnly }) => !(candidates && baselineOnly), "--candidate and --baseline-only exclude each other")
    .parse({
      definition: positionals[0],
      budgetUSD: values["budget-usd"],
      only: values.only,
      trials: values.trials,
      concurrency: values.concurrency,
      candidates: values.candidate,
      baselineOnly: values["baseline-only"],
      azureApiKey: process.env.EVALS_AZURE_API_KEY,
      claudeToken: process.env.EVALS_CLAUDE_CODE_OAUTH_TOKEN || undefined,
    });
  // No child process inherits the credentials; each reaches only the sessions and calls that need it.
  delete process.env.EVALS_AZURE_API_KEY;
  delete process.env.EVALS_CLAUDE_CODE_OAUTH_TOKEN;

  const packageRoot = await realpath(resolve(import.meta.dirname, ".."));
  const repository = resolve(packageRoot, "..");
  const git = hostGit(repository);
  const { default: load } = DefinitionModule.parse(await import(resolve(options.definition)));
  const definition = Definition.parse(await load(git));
  const candidates: CandidateSelection = options.baselineOnly ? { kind: "baseline-only" } : options.candidates ? { kind: "named", names: options.candidates } : { kind: "all" };
  const { tasks, configuration } = resolveRun(
    definition,
    { definitionPath: relative(repository, resolve(options.definition)), budgetUSD: options.budgetUSD, only: options.only, trials: options.trials, candidates, concurrency: options.concurrency },
    { started: new Date(), runtime: { platform: process.platform, node: process.versions.node } },
  );
  const { model: sessionModel, maxStepsPerSession } = configuration.environment.session;
  let provider: SessionProvider;
  switch (sessionModel.providerID) {
    case "azure":
      provider = { model: sessionModel, apiKey: options.azureApiKey };
      break;
    case "claude-agent":
      if (!options.claudeToken) {
        throw new Error("claude-agent sessions sign in with EVALS_CLAUDE_CODE_OAUTH_TOKEN, a token from `claude setup-token`");
      }
      provider = { model: sessionModel, oauthToken: options.claudeToken, executable: await claudeCodeExecutable(packageRoot) };
      break;
    default:
      throw new Error(`unknown session provider ${String(sessionModel satisfies never)}`);
  }
  const runs = join(repository, ".agents", "evals");
  await mkdir(runs, { recursive: true });
  // Not recursive, so a second run started in the same second fails instead of writing into this one's directory.
  const out = join(runs, configuration.run.id);
  await mkdir(out);
  const log = pino({}, pino.multistream([{ stream: pino.destination(2) }, { stream: pino.destination(join(out, "run.log")) }]));
  log.info({ runId: configuration.run.id, out }, "run started");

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
  await using sandbox = await openSandbox(sessionHosts(sessionModel));
  const sessionsRoot = await realpath(await mkdtemp(join(tmpdir(), "evals-sessions-")));
  const runtime = { node: await realpath(join(packageRoot, "node_modules", ".bin", "node")), packageRoot };
  const host: SessionHost = { provider, maxStepsPerSession, sandbox, runtime, sessionsRoot };
  const searches: Record<string, OptimizationResult["cost"] & { selected: boolean }> = {};
  try {
    const fixtureOf = (task: Task) => task.execution.fixture ?? execution.fixture;
    // Each fixture's upstream repositories are fetched once for the run. The cache sits in the sessions root but outside
    // every session, whose policy denies reading it.
    const caches = new Map<string, { directory: string; names: Array<string> }>();
    for (const fixture of [execution.fixture, ...Object.values(tasks).map(fixtureOf)]) {
      const upstreams = fixture.upstreamRepositories ?? {};
      const key = JSON.stringify(upstreams);
      if (Object.keys(upstreams).length > 0 && !caches.has(key)) {
        const directory = join(sessionsRoot, `upstream-cache-${caches.size}`);
        await mkdir(directory);
        await fetchUpstreams(git, upstreams, directory);
        caches.set(key, { directory, names: Object.keys(upstreams) });
      }
    }
    const run: RunContext = {
      host,
      git,
      azureApiKey: options.azureApiKey,
      upstreamOf: (fixture) => {
        const cache = caches.get(JSON.stringify(fixture.upstreamRepositories ?? {}));
        return cache && ((directory: string) => copyUpstreams(git, cache.names, cache.directory, directory));
      },
      signal: stop.signal,
      admit,
      spend,
      concurrency,
      log,
    };
    const trees = new Map<string, Promise<Tree>>();
    const treeOf = (commit: string) => {
      const read = trees.get(commit) ?? readTree(git, commit);
      trees.set(commit, read);
      return read;
    };
    const plan: Planner = async (fixture, task) => planFixture(fixture, task, await treeOf(fixture.baseCommit), await treeOf(fixture.changeCommit));
    const searched = (key: string, result: OptimizationResult, ids: { taskIds: ReadonlyArray<string> } | { taskId: string; candidate: string }) => {
      searches[key] = { ...result.cost, selected: result.selectedChange !== null };
      const selected = result.proposals.find(({ proposal }) => proposal.contextChange === result.selectedChange);
      log.info({ ...ids, proposalId: selected?.proposal.id ?? null, score: selected?.score ?? null, ...result.cost }, selected ? "change selected" : "no change selected");
      print(JSON.stringify({ search: key, starting: result.starting.score, proposals: result.proposals.map(({ proposal, score }) => ({ id: proposal.id, score })) }));
    };

    // The definition's search, if this run compares a candidate that runs it, selects that candidate's change.
    let shared: ContextChange | null = null;
    const { search } = configuration.experiment;
    if (search) {
      const searchTasks = search.tasks.map((id): SearchTask => {
        const task = tasks[id];
        if (!task) {
          throw new Error(`search task ${id} is not in this run`);
        }
        return { id, execution: task.execution, fixture: fixtureOf(task), judgment: task.judgment };
      });
      const result = await searchContext(run, { dir: join(out, "shared-search"), tasks: searchTasks, optimization: search.optimization }, { configuration, plan });
      searched("shared-search", result, { taskIds: search.tasks });
      shared = result.selectedChange;
    }

    const results = new Map<string, ExperimentResult>();
    for (const [id, task] of Object.entries(tasks)) {
      const dir = join(out, id);
      await mkdir(dir);
      const fixture = fixtureOf(task);
      const changes = new Map<string, ContextChange>();
      const skipped: Array<string> = [];
      for (const [name, candidate] of Object.entries(task.execution.candidates)) {
        const change = await candidateChange(
          candidate,
          async (optimization) => {
            const result = await searchContext(run, { dir: join(dir, name), tasks: [{ id, execution: task.execution, fixture, judgment: task.judgment }], optimization }, { configuration, plan });
            searched(`${id}/${name}`, result, { taskId: id, candidate: name });
            return result;
          },
          shared,
        );
        if (change) {
          changes.set(name, change);
        } else {
          skipped.push(name);
        }
      }
      const notRun = Object.fromEntries(skipped.map((name) => [name, notCompared]));
      let result: ExperimentResult;
      if (changes.size === 0 && skipped.length > 0) {
        // No candidate is left to compare, so the baseline does not run either.
        result = { experimentId: id, target: task.experiment.target, baseline: { trials: 0, scored: 0, passes: 0, passRate: null }, candidates: notRun };
      } else {
        const plans = new Map<string, FixturePlan>([["baseline", await plan(fixture, { withheld: task.execution.withheld, contextChange: null })]]);
        for (const [name, contextChange] of changes) {
          plans.set(name, await plan(fixture, { withheld: task.execution.withheld, contextChange }));
        }
        const planOf = (trial: Trial) => {
          const found = plans.get(trial.variant);
          if (!found) {
            throw new Error(`no plan for ${trial.variant}`);
          }
          return found;
        };
        const steps = trialSteps(run, { execution: task.execution, fixture, judgment: task.judgment }, configuration, dir, planOf);
        const ran = await runExperiment(id, task, [...changes.keys()], steps);
        await writeFile(join(dir, "assignment.json"), JSON.stringify({ order: ran.order, blindIds: ran.assignment }, null, 2));
        result = { ...ran.result, candidates: { ...ran.result.candidates, ...notRun } };
      }
      await writeFile(join(dir, "result.json"), JSON.stringify(result, null, 2));
      const decisions = Object.fromEntries(Object.entries(result.candidates).map(([name, candidate]) => [name, { decision: candidate.decision, passRate: candidate.passRate }]));
      log.info({ taskId: id, baselinePassRate: result.baseline.passRate, candidates: decisions, spentUSD }, "comparison decided");
      results.set(id, result);
      print(JSON.stringify(result));
    }
    const { holdout } = configuration.experiment;
    if (holdout) {
      const pooled = poolHoldout(holdout, results);
      await writeFile(join(out, "holdout.json"), JSON.stringify(pooled, null, 2));
      log.info({ taskIds: holdout, baselinePasses: pooled.baseline.passes, candidates: pooled.candidates, spentUSD }, "holdout decided");
      print(JSON.stringify({ holdout: pooled }));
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
  // After main, so a stdout failure is reported once run.json is written and the sandbox is closed.
  await stdout.flushed();
}
