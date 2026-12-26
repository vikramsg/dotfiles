/** Runs the selected tasks of an experiment definition and writes their raw results. */
import { randomInt } from "node:crypto";
import { mkdir, mkdtemp, realpath, rm, writeFile } from "node:fs/promises";
import { homedir, tmpdir } from "node:os";
import { join, relative, resolve } from "node:path";
import { pino } from "pino";
import type { Logger } from "pino";
import { z } from "zod";
import { runsDirectory, writeRun } from "./artifacts.ts";
import { hostCredentialSources, resolveCredentials, takeCredentialOverrides } from "./credentials.ts";
import { runTrial } from "./execution.ts";
import { optimizeContext } from "./ax.ts";
import { evaluateProposal, notCompared, poolHoldout, runExperiment } from "./experiment.ts";
import type { BlindOutcome, ExperimentSteps } from "./experiment.ts";
import { copyUpstreams, fetchUpstreams, hostGit, planFixture, readContext, readTree, repositoryRoot, taskPaths } from "./fixture.ts";
import type { FixturePlan, Git, Tree } from "./fixture.ts";
import { judgeOutcome, judgmentCostUSD, newBlindId, passes, submissionOf } from "./judgment.ts";
import { Definition } from "./models.ts";
import type {
  Candidate,
  ContextChange,
  ContextOptimization,
  ContextScore,
  DefinitionInput,
  ExperimentResult,
  FixtureSource,
  Judgment,
  OptimizationResult,
  Outcome,
  Rubric,
  RunConfiguration,
  RunRecord,
  Task,
  Trial,
  TrialExecution,
} from "./models.ts";
import { openSandbox, sessionRuntime } from "./sandbox.ts";
import { sessionHosts } from "./environment.ts";
import type { SessionHost, SessionJob } from "./environment.ts";

/** An experiment definition module; its default export is checked by calling it and parsing the result with `Definition`. */
const DefinitionModule = z.object({
  default: z.custom<(git: Git) => Promise<DefinitionInput>>((value) => typeof value === "function"),
});

/** Which candidates a run compares with the baseline: all of each task's, only the named ones, or none. */
export type CandidateSelection = { kind: "all" } | { kind: "named"; names: ReadonlyArray<string> } | { kind: "baseline-only" };

export type RunOptions = {
  definition: string;
  budgetUSD: number;
  only?: string;
  trials?: number;
  candidates: CandidateSelection;
  concurrency?: number;
  repo?: string;
  out?: string;
};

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
  // The definition's search runs only for a run that compares a candidate selecting its change, and then on all its tasks.
  const search = selected.some(([, task]) => Object.values(task.execution.candidates).some((candidate) => "search" in candidate)) ? definition.search : undefined;
  const ids = new Set(selected.map(([id]) => id));
  if (search && !search.tasks.every((id) => ids.has(id))) {
    throw new Error(`--only ${options.only} runs a candidate that needs the definition's search, which runs on ${search.tasks.join(", ")}; add --baseline-only, or --candidate naming candidates that do not run it`);
  }
  // A holdout decides only when every one of its tasks ran.
  const holdout = definition.holdout?.every((id) => ids.has(id)) ? definition.holdout : undefined;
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
      ...(holdout && { holdout }),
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
    blindId: newBlindId,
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
  const starting = await Promise.all(tasks.map(async ({ fixture, execution }) => ({
    plan: await plan(fixture, { withheld: execution.withheld, contextChange: null }),
    execution,
  })));
  const [first, ...others] = starting.map((start) => optimization.editablePaths.map((path) => readContext(start.plan, path)));
  if (!first || others.some((contexts) => JSON.stringify(contexts) !== JSON.stringify(first))) {
    throw new Error("the editable files must start the same in every searched task's fixture");
  }
  await mkdir(join(dir, "search"), { recursive: true });
  const { model } = configuration.environment;
  const result = await optimizeContext(optimization, { tasks: tasks.map((task) => ({ id: task.id, prompt: task.execution.prompt })), model }, first, {
    taskPaths: [...new Set(starting.flatMap((start) => taskPaths(start.plan, start.execution, first)))].sort(),
    model: {
      url: model.upstream,
      apiKey: run.azureApiKey,
      // Bounded like a judgment, and stopped with the run, so a stalled call cannot hold the search.
      fetch: (input, init) =>
        fetch(input, {
          ...init,
          signal: AbortSignal.any([run.signal, AbortSignal.timeout(configuration.judgment.judgmentTimeoutMinutes * 60_000), ...(init?.signal ? [init.signal] : [])]),
        }),
    },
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
        const taskPlan = proposal ? await plan(task.fixture, { withheld: task.execution.withheld, contextChange: proposal.contextChange }) : starting[index]?.plan;
        if (!taskPlan) {
          throw new Error(`no starting plan for ${task.id}`);
        }
        // A proposal's trials are its own variant, named by its ID.
        const trials = slots.map((slot): Trial => ({ id: `${task.id}-search-${name}-${slot}`, experimentId: `${task.id}-search`, variant: proposal ? proposal.id : "baseline", index: slot }));
        const evaluated = await evaluateProposal(task.judgment, trials, trialSteps(run, task, configuration, searchDir, () => taskPlan));
        await writeFile(join(searchDir, "assignment.json"), JSON.stringify({ blindIds: evaluated.judged.assignment }, null, 2));
        const { score } = evaluated;
        const passed = score.kind === "scored" ? score.feedback.filter((feedback) => feedback.passed).length : null;
        const trialScores = score.kind === "scored" ? score.feedback.map((feedback) => feedback.score) : null;
        run.log.info({ taskId: task.id, proposalId: name, contextChange: proposal?.contextChange ?? null, slots, passed, trialScores, costUSD: score.costUSD }, score.kind === "scored" ? "proposal scored" : "proposal incomplete");
        scores.push({ slots, score, task: task.id });
        if (score.kind === "incomplete") {
          // The whole evaluation is incomplete now, so the other tasks' trials would be paid for and discarded.
          break;
        }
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

/** Runs each selected task's experiment and prints each result as a line of compact JSON. */
export async function run(options: RunOptions, entrypoint: string, print: (line: string) => void): Promise<void> {
  const overrides = takeCredentialOverrides(process.env);

  const cwd = process.cwd();
  const repository = await repositoryRoot(resolve(cwd, options.repo ?? "."), process.env);
  // After the credentials are removed from it, so no git command inherits them.
  const git = hostGit(repository, process.env);
  // The real path, so a definition reached through a symlink is still recorded relative to the repository.
  const definitionFile = await realpath(resolve(options.definition));
  const { default: load } = DefinitionModule.parse(await import(definitionFile));
  const definition = Definition.parse(await load(git));
  const { tasks, configuration } = resolveRun(
    definition,
    { definitionPath: relative(repository, definitionFile), budgetUSD: options.budgetUSD, only: options.only, trials: options.trials, candidates: options.candidates, concurrency: options.concurrency },
    { started: new Date(), runtime: { platform: process.platform, node: process.versions.node } },
  );
  const { model: sessionModel, maxStepsPerSession } = configuration.environment.session;
  const { azureApiKey, provider } = await resolveCredentials(sessionModel, overrides, hostCredentialSources(process.env, process.platform, homedir()));
  const output = runsDirectory(repository, cwd, options.out);
  await mkdir(output, { recursive: true });
  const runs = await realpath(output);
  // Not recursive, so a second run started in the same second fails instead of writing into this one's directory.
  const out = join(runs, configuration.run.id);
  await mkdir(out);
  const log = pino({}, pino.multistream([{ stream: pino.destination(2) }, { stream: pino.destination(join(out, "run.log")) }]));
  log.info({ runId: configuration.run.id, out }, "run started");

  // SIGINT stops running sessions; passing the budget only stops new ones from starting.
  const stop = new AbortController();
  const { budgetUSD, concurrency } = configuration.experiment.orchestration;
  let spentUSD = 0;
  const spend = (costUSD: number) => {
    spentUSD += costUSD;
  };
  const admit = () => !stop.signal.aborted && spentUSD <= budgetUSD;

  // Sessions read their inputs from the resolved configuration, so run.json records what ran; only each task's rubric comes from `tasks`.
  const { execution } = configuration;
  await using sandbox = await openSandbox(sessionHosts(sessionModel));
  const runtime = await sessionRuntime(entrypoint, repository, runs);
  // Created last before the `try` that removes it, so a failed lookup above leaves nothing behind.
  const sessionsRoot = await realpath(await mkdtemp(join(tmpdir(), "evals-sessions-")));
  const host: SessionHost = { provider, maxStepsPerSession, sandbox, runtime, sessionsRoot };
  const searches: NonNullable<RunRecord["totals"]["searches"]> = {};
  const interrupt = () => stop.abort();
  process.once("SIGINT", interrupt);
  try {
    const fixtureOf = (task: Task) => task.execution.fixture ?? execution.fixture;
    // Each fixture's upstream repositories are fetched once for the run. The cache sits in the sessions root but outside
    // every session, whose policy denies reading it.
    const caches = new Map<string, { directory: string; names: Array<string> }>();
    for (const fixture of Object.values(tasks).map(fixtureOf)) {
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
      azureApiKey,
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
      // The selected change applies to every task that runs it, held-out ones included, so they must all start from the
      // same editable files; checked before the search spends anything.
      const searchedIds = new Set(search.tasks);
      const consumers = Object.entries(tasks).filter(([id, task]) => searchedIds.has(id) || Object.values(task.execution.candidates).some((candidate) => "search" in candidate));
      const startingContexts = await Promise.all(
        consumers.map(async ([, task]) => {
          const start = await plan(fixtureOf(task), { withheld: task.execution.withheld, contextChange: null });
          return JSON.stringify(search.optimization.editablePaths.map((path) => readContext(start, path)));
        }),
      );
      if (new Set(startingContexts).size > 1) {
        throw new Error(`the editable files must start the same in every task that runs the definition's search: ${consumers.map(([id]) => id).join(", ")}`);
      }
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
    process.off("SIGINT", interrupt);
    await rm(sessionsRoot, { recursive: true, force: true });
    await writeRun(out, {
      ...configuration,
      run: { ...configuration.run, finished: new Date().toISOString() },
      totals: { spentUSD, stopped: stop.signal.aborted, overBudget: spentUSD > budgetUSD, ...(Object.keys(searches).length > 0 && { searches }) },
    });
  }
}
