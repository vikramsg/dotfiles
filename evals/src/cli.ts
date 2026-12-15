/**
 * Runs the experiment of each task an experiment definition declares, with real models, and writes the raw results to
 * `.agents/evals/<run id>/` in the repository, which git ignores.
 *
 *   node src/cli.ts <experiment.ts> --budget-usd <n> [--only <task id>] [--trials <n>]
 *
 * The upstream API key comes from EVALS_AZURE_API_KEY, and with a Claude Agent session model the Anthropic key from
 * EVALS_ANTHROPIC_API_KEY; only the host relay uses them. `--only` runs one task, unless
 * the definition has a `search`, and `--trials` overrides every task's trials per variant, for a pilot. New sessions
 * stop starting once the recorded cost passes the budget; the comparison is then incomplete. `run.json` in the output
 * directory holds the resolved run configuration and the run's totals. Progress is logged as JSON lines to stderr and to
 * `run.log` in the output directory.
 */
import { createHash, randomBytes, randomInt } from "node:crypto";
import { mkdir, mkdtemp, realpath, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join, relative, resolve } from "node:path";
import { parseArgs } from "node:util";
import { pino } from "pino";
import type { Logger } from "pino";
import { z } from "zod";
import { runTrial } from "./execution.ts";
import { optimizeContext } from "./ax.ts";
import { baselineSummary, evaluateProposal, poolHoldout, runPhase, summarize } from "./experiment.ts";
import type { ExperimentSteps, PhaseRun } from "./experiment.ts";
import { copyUpstreams, fetchUpstreams, hostGit, planFixture, readContext, readTree, taskPaths } from "./fixture.ts";
import type { FixturePlan, Git, Tree } from "./fixture.ts";
import { judgeOutcome, judgmentCostUSD, passes } from "./judgment.ts";
import type { Submission } from "./judgment.ts";
import { Definition } from "./models.ts";
import type {
  ContextChange,
  ContextOptimization,
  ContextScore,
  ExperimentResult,
  FixedExecution,
  FixtureSource,
  Judgment,
  OptimizationResult,
  Outcome,
  Rubric,
  RunConfiguration,
  SearchExecution,
  Task,
  TaskExecution,
  Trial,
  BaselineSummary,
} from "./models.ts";
import { linePrinter } from "./print.ts";
import { startRelay } from "./relay.ts";
import { openSandbox } from "./sandbox.ts";
import type { SessionHost, SessionJob, SessionModel } from "./environment.ts";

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
  if (definition.search && options.only) {
    throw new Error("a definition with a search runs whole: its search and experiments share one selected change");
  }
  const selected = Object.entries(definition.tasks)
    .filter(([id]) => !options.only || id === options.only)
    .map(([id, task]): [string, Task] => [id, { ...task, experiment: { ...task.experiment, trialsPerVariant: options.trials ?? task.experiment.trialsPerVariant } }]);
  if (selected.length === 0) {
    throw new Error(`no task with id ${options.only}; the definition declares ${Object.keys(definition.tasks).join(", ")}`);
  }
  const started = context.started.toISOString();
  const { reference } = definition.judgment;
  const { sessionModel } = definition.environment;
  const configuration: RunConfiguration = {
    // The run ID is the UTC start time to the second, such as 2026-12-12T170544Z.
    run: { id: `${started.slice(0, 19).replaceAll(":", "")}Z`, started, definition: { path: options.definitionPath } },
    environment: {
      runtime: context.runtime,
      // Each session sends one request per model step; 200 bounds a looping session well above the steps a task needs.
      model: { ...definition.environment.model, maxRequestsPerSession: 200 },
      ...(sessionModel && { sessionModel }),
    },
    execution: { harness: { ...definition.execution.harness, sessionTimeoutMinutes: 30 }, fixture: definition.execution.fixture },
    judgment: { judgmentTimeoutMinutes: 15, judgmentsPerOutcome: 1, ...(reference && { reference }) },
    experiment: {
      orchestration: { concurrency: 3, order: "shuffled", budgetUSD: options.budgetUSD },
      acceptance: "higher-than-baseline-and-at-least-target",
      ...(definition.search && { search: definition.search }),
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
        // A replay can hold private conversation, so the configuration identifies it instead of holding it.
        const { replay, scenario, ...execution } = task.execution;
        const recorded = replay && { messages: replay.messages.length, sha256: sha256(JSON.stringify(replay)) };
        const hashed = scenario && Object.fromEntries(Object.entries(scenario).map(([path, content]) => [path, sha256(content)]));
        return [id, { execution, ...(recorded && { replay: recorded }), ...(hashed && { scenario: hashed }), judgment: { checks }, experiment: task.experiment }];
      }),
    ),
  };
  return { tasks: Object.fromEntries(selected), configuration };
}

const sha256 = (text: string) => createHash("sha256").update(text).digest("hex");

/** What every trial, judgment and optimizer call of a run shares: the sandbox host, the stop signal, the budget and the progress log. */
type RunContext = {
  host: SessionHost;
  git: Git;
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
 * Why the run stops after its baselines, or null to go on: with a `checkBaseline`, an incomplete baseline, without a
 * complete set of scored trials, since the check never sees one, or else the check's verdict. Without one the run goes
 * on, and a task with an incomplete baseline runs no search or candidate trial and reports incomplete comparisons.
 */
export function baselineStopReason(baselines: Record<string, BaselineSummary>, check: Definition["checkBaseline"]): string | null {
  if (check === undefined) {
    return null;
  }
  const incomplete = Object.entries(baselines).filter(([, baseline]) => baseline.passRate === null);
  if (incomplete.length > 0) {
    return `incomplete baseline: ${incomplete.map(([id, baseline]) => `${id} has ${baseline.scored} of ${baseline.trials} trials scored`).join("; ")}`;
  }
  return check(baselines);
}

/** Whether a task compares the change its definition's search selects. */
const runsSharedSearch = (execution: TaskExecution) =>
  "candidates" in execution ? Object.values(execution.candidates).some((candidate) => "search" in candidate) : !("contextChange" in execution) && !("optimization" in execution);

/** The names of a task's candidates. */
const candidateNames = (execution: TaskExecution) => ("candidates" in execution ? Object.keys(execution.candidates) : ["candidate"]);

/**
 * The context change of each candidate a task's experiment compares with its baseline. A task with one given change,
 * one optimization or neither has one candidate, named `candidate`. A given change is used as is; an optimization runs
 * `search`, which must have frozen its result before it returns, and takes its selected change; a candidate of the
 * definition's search takes `shared`, that search's selected change. Null when the search selected no change that beat
 * the starting context, so that candidate is not compared; the task's other candidates still are.
 */
export async function candidateChanges(
  execution: TaskExecution,
  search: (execution: SearchExecution) => Promise<OptimizationResult>,
  shared: ContextChange | null,
): Promise<Record<string, ContextChange | null>> {
  if ("candidates" in execution) {
    return Object.fromEntries(Object.entries(execution.candidates).map(([name, candidate]) => [name, "contextChange" in candidate ? candidate.contextChange : shared]));
  }
  if ("contextChange" in execution) {
    return { candidate: execution.contextChange };
  }
  if (!("optimization" in execution)) {
    return { candidate: shared };
  }
  return { candidate: (await search(execution)).selectedChange };
}

/** Steps that run a task's trials with the plan `planOf` picks and judge them blind, writing outcomes and judgments to `dir`. */
function trialSteps(
  run: RunContext,
  task: { execution: Pick<FixedExecution, "prompt" | "outcome" | "stopCondition" | "bin" | "replay" | "scenario" | "simulationErrorPaths">; fixture: FixtureSource; judgment: Rubric },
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
        prompt: task.execution.prompt,
        stopCondition: task.execution.stopCondition ?? { kind: "completion" },
        harness: execution.harness,
        outcome: task.execution.outcome,
        ...(task.execution.bin !== undefined && { bin: task.execution.bin }),
        ...(task.execution.replay && { replay: task.execution.replay }),
        ...(task.execution.scenario && { scenario: task.execution.scenario }),
        ...(task.execution.simulationErrorPaths && { simulationErrorPaths: task.execution.simulationErrorPaths, diagnostics: join(dir, "diagnostics", trial.id) }),
        plan: planOf(trial),
        ...(upstream && { upstream }),
        timeoutMs: execution.harness.sessionTimeoutMinutes * 60_000,
      },
      run.signal,
    );
  };
  const attemptJudgment = async (blindId: string, submission: Submission): Promise<Judgment> => {
    if (!run.admit()) {
      return { kind: "error", blindId, error: notStarted };
    }
    // One token per judgment, so the relay's per-token request cap bounds each judgment's calls.
    const token = run.host.relay.issueToken();
    try {
      const judgeModel = { url: run.host.relay.url, token, fetch, model: configuration.environment.model };
      return await judgeOutcome(judgeModel, task.judgment, blindId, submission, { timeoutMs: judging.judgmentTimeoutMinutes * 60_000, signal: run.signal });
    } finally {
      run.host.relay.revokeToken(token);
    }
  };
  return {
    concurrency: run.concurrency,
    outcome: task.execution.outcome,
    random: () => randomInt(2 ** 32) / 2 ** 32,
    blindId: () => randomBytes(6).toString("hex"),
    runTrial: async (trial) => {
      const outcome = await attemptTrial(trial);
      switch (outcome.kind) {
        case "captured":
          run.spend(outcome.session.costUSD);
          run.log.info({ trialId: trial.id, costUSD: outcome.session.costUSD }, "trial finished");
          break;
        case "error":
          run.log.info({ trialId: trial.id, error: outcome.error }, "trial errored");
          break;
        default:
          outcome satisfies never;
      }
      await writeFile(join(dir, `outcome-${trial.id}.json`), JSON.stringify(outcome, null, 2));
      return outcome;
    },
    judge: async (blindId, submission) => {
      const judgment = await attemptJudgment(blindId, submission);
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

/** One task a search runs on: its execution's prompt and outcome, its fixture source and its rubric. */
type SearchTask = { id: string; execution: Pick<FixedExecution, "prompt" | "withheld" | "outcome" | "stopCondition" | "bin" | "replay" | "scenario" | "simulationErrorPaths">; fixture: FixtureSource; judgment: Rubric };

/**
 * Searches for one context change across `tasks`, writing each searched context's trials of each task to
 * `<dir>/search/` and the search result, with its selected change, to `<dir>/optimization.json` before any experiment
 * can start. The editable files must start the same in every task's fixture, so the change applies to each.
 */
async function searchContext(
  run: RunContext,
  search: { dir: string; tasks: ReadonlyArray<SearchTask>; optimization: ContextOptimization },
  inputs: { configuration: RunConfiguration; plan: Planner; relay: { url: string; issueToken(): string } },
): Promise<OptimizationResult> {
  const { configuration, plan, relay } = inputs;
  const { dir, tasks, optimization } = search;
  const starting = await Promise.all(tasks.map((task) => plan(task.fixture, { withheld: task.execution.withheld, contextChange: null })));
  const contextsOf = (start: FixturePlan) => optimization.editablePaths.map((path) => readContext(start, path));
  const [first, ...others] = starting.map(contextsOf);
  if (!first || others.some((contexts) => JSON.stringify(contexts) !== JSON.stringify(first))) {
    throw new Error("the editable files must start the same in every searched task's fixture");
  }
  await mkdir(join(dir, "search"));
  const result = await optimizeContext(optimization, { tasks: tasks.map((task) => ({ id: task.id, prompt: task.execution.prompt })), model: configuration.environment.model }, first, {
    taskPaths: [...new Set(starting.flatMap((start) => taskPaths(start, first)))].sort(),
    model: { url: relay.url, token: relay.issueToken(), fetch },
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
        const trials = slots.map((slot): Trial => ({ id: `${task.id}-search-${name}-${slot}`, experimentId: `${task.id}-search`, variant: proposal ? "candidate" : "baseline", index: slot }));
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

/** Runs each selected task's experiment and prints each result as a line of compact JSON. */
async function main(print: (line: string) => void): Promise<void> {
  const { positionals, values } = parseArgs({
    allowPositionals: true,
    options: { "budget-usd": { type: "string" }, only: { type: "string" }, trials: { type: "string" } },
  });
  const options = z
    .object({
      definition: z.string(),
      budgetUSD: z.coerce.number().positive(),
      only: z.string().optional(),
      trials: z.coerce.number().int().positive().optional(),
      apiKey: z.string().min(1),
      anthropicKey: z.string().min(1).optional(),
    })
    .parse({
      definition: positionals[0],
      budgetUSD: values["budget-usd"],
      only: values.only,
      trials: values.trials,
      apiKey: process.env.EVALS_AZURE_API_KEY,
      anthropicKey: process.env.EVALS_ANTHROPIC_API_KEY,
    });
  // Only the relay holds the keys; no child process inherits them.
  delete process.env.EVALS_AZURE_API_KEY;
  delete process.env.EVALS_ANTHROPIC_API_KEY;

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
  const { model, sessionModel } = configuration.environment;
  if (sessionModel && !options.anthropicKey) {
    throw new Error("a Claude Agent session model needs EVALS_ANTHROPIC_API_KEY");
  }
  // The pinned Claude Code is a platform package; elsewhere it is not installed.
  const session: SessionModel = sessionModel
    ? {
        kind: "claude-agent",
        model: sessionModel,
        executable: await realpath(join(packageRoot, sessionModel.claudeCode.executable)).catch(() => {
          throw new Error(`Claude Code is not installed at ${sessionModel.claudeCode.executable}; its package is for macOS on Apple silicon`);
        }),
      }
    : { kind: "responses", model };
  await using relay = await startRelay({
    responses: { upstream: new URL(model.upstream), model: model.id, apiKey: options.apiKey },
    ...(sessionModel && options.anthropicKey && { messages: { upstream: new URL(sessionModel.upstream), apiKey: options.anthropicKey } }),
    maxRequestsPerToken: model.maxRequestsPerSession,
  });
  const allowedHosts = [new URL(relay.url).host];
  await using sandbox = await openSandbox(allowedHosts);
  const sessionsRoot = await realpath(await mkdtemp(join(tmpdir(), "evals-sessions-")));
  const runtime = { node: await realpath(join(packageRoot, "node_modules", ".bin", "node")), packageRoot };
  const host: SessionHost = { session, sandbox, relay, allowedHosts, runtime, sessionsRoot };
  const searches: Record<string, OptimizationResult["cost"] & { selected: boolean }> = {};
  let baselineStop: string | undefined;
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
    const planOf: Planner = async (fixture, task) => planFixture(fixture, task, await treeOf(fixture.baseCommit), await treeOf(fixture.changeCommit));

    // 1. The baseline of every task, judged blind and frozen before any search or candidate trial starts, so the
    // optimizer never runs alongside it and every candidate is compared with this one set of trials.
    const baselines = new Map<string, PhaseRun>();
    const baselineSummaries: Record<string, BaselineSummary> = {};
    for (const [id, task] of Object.entries(tasks)) {
      const dir = join(out, id, "baseline");
      await mkdir(dir, { recursive: true });
      const fixture = fixtureOf(task);
      const plan = await planOf(fixture, { withheld: task.execution.withheld, contextChange: null });
      const phase = await runPhase(id, ["baseline"], task.experiment.trialsPerVariant, trialSteps(run, { execution: task.execution, fixture, judgment: task.judgment }, configuration, dir, () => plan));
      await writeFile(join(dir, "assignment.json"), JSON.stringify({ order: phase.order, blindIds: phase.assignment }, null, 2));
      const baseline = baselineSummary(id, task.judgment, phase);
      log.info({ taskId: id, passes: baseline.passes, scored: baseline.scored, trials: baseline.trials, spentUSD }, "baseline judged");
      await writeFile(join(dir, "summary.json"), JSON.stringify(baseline, null, 2));
      print(JSON.stringify({ baseline: id, ...baseline }));
      baselines.set(id, phase);
      baselineSummaries[id] = baseline;
    }
    const stopReason = baselineStopReason(baselineSummaries, definition.checkBaseline);
    if (stopReason !== null) {
      baselineStop = stopReason;
      log.info({ reason: stopReason }, "baseline check stopped the run");
      print(JSON.stringify({ stopped: stopReason }));
      return;
    }

    // 2. Every search, which freezes each candidate's change before any candidate trial starts. The searches run their
    // own trials on their own tasks only: no baseline or holdout outcome reaches the optimizer.
    let shared: ContextChange | null = null;
    const { search } = configuration.experiment;
    // A task whose baseline is incomplete cannot be compared, so no search runs for it alone.
    const incomplete = new Set(Object.entries(baselineSummaries).flatMap(([id, baseline]) => (baseline.passRate === null ? [id] : [])));
    const consumers = Object.entries(tasks).filter(([, task]) => runsSharedSearch(task.execution));
    if (search && consumers.some(([id]) => !incomplete.has(id))) {
      const searchTasks = search.tasks.map((id): SearchTask => {
        const task = tasks[id];
        if (!task) {
          throw new Error(`search task ${id} is not in this run`);
        }
        return { id, execution: task.execution, fixture: fixtureOf(task), judgment: task.judgment };
      });
      const dir = join(out, "shared-search");
      await mkdir(dir);
      const searched = await searchContext(run, { dir, tasks: searchTasks, optimization: search.optimization }, { configuration, plan: planOf, relay });
      searches["shared-search"] = { ...searched.cost, selected: searched.selectedChange !== null };
      const selected = searched.proposals.find(({ proposal }) => proposal.contextChange === searched.selectedChange);
      log.info({ taskIds: search.tasks, proposalId: selected?.proposal.id ?? null, score: selected?.score ?? null, ...searched.cost }, selected ? "change selected" : "no change selected");
      print(JSON.stringify({ search: "shared-search", starting: searched.starting.score, proposals: searched.proposals.map(({ proposal, score }) => ({ id: proposal.id, score })) }));
      shared = searched.selectedChange;
    }
    const candidates = new Map<string, Record<string, ContextChange | null>>();
    for (const [id, task] of Object.entries(tasks)) {
      const dir = join(out, id);
      const fixture = fixtureOf(task);
      const changes = incomplete.has(id)
        ? Object.fromEntries(candidateNames(task.execution).map((name) => [name, null]))
        : await candidateChanges(
            task.execution,
            async (execution) => {
              const searched = await searchContext(run, { dir, tasks: [{ id, execution, fixture, judgment: task.judgment }], optimization: execution.optimization }, { configuration, plan: planOf, relay });
              searches[id] = { ...searched.cost, selected: searched.selectedChange !== null };
              const selected = searched.proposals.find(({ proposal }) => proposal.contextChange === searched.selectedChange);
              log.info({ taskId: id, proposalId: selected?.proposal.id ?? null, score: selected?.score ?? null, ...searched.cost }, selected ? "change selected" : "no change selected");
              print(JSON.stringify({ search: id, starting: searched.starting.score, proposals: searched.proposals.map(({ proposal, score }) => ({ id: proposal.id, score })) }));
              return searched;
            },
            shared,
          );
      await writeFile(join(dir, "candidates.json"), JSON.stringify(changes, null, 2), { flag: "wx" });
      candidates.set(id, changes);
    }

    // 3. Every compared candidate of each task, in one shuffled order and judged blind together, against the baseline.
    const results = new Map<string, ExperimentResult>();
    for (const [id, task] of Object.entries(tasks)) {
      const dir = join(out, id, "candidates");
      const fixture = fixtureOf(task);
      const changes = Object.entries(candidates.get(id) ?? {});
      const plans = new Map<string, FixturePlan>();
      for (const [name, change] of changes) {
        if (change) {
          plans.set(name, await planOf(fixture, { withheld: task.execution.withheld, contextChange: change }));
        }
      }
      const phases = [baselines.get(id)].filter((phase) => phase !== undefined);
      if (plans.size > 0) {
        await mkdir(dir);
        const steps = trialSteps(run, { execution: task.execution, fixture, judgment: task.judgment }, configuration, dir, (trial) => {
          const plan = plans.get(trial.variant);
          if (!plan) {
            throw new Error(`no plan for ${trial.variant}`);
          }
          return plan;
        });
        const phase = await runPhase(id, [...plans.keys()], task.experiment.trialsPerVariant, steps);
        await writeFile(join(dir, "assignment.json"), JSON.stringify({ order: phase.order, blindIds: phase.assignment }, null, 2));
        phases.push(phase);
      }
      const result = summarize(id, task.judgment, task.experiment.target, phases, changes.map(([name]) => name));
      await writeFile(join(out, id, "result.json"), JSON.stringify(result, null, 2));
      log.info({ taskId: id, baselinePassRate: result.baseline.passRate, candidates: result.candidates, spentUSD }, "comparison decided");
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
          totals: { spentUSD, stopped: stop.signal.aborted, overBudget: spentUSD > budgetUSD, ...(baselineStop !== undefined && { baselineStop }), ...(Object.keys(searches).length > 0 && { searches }) },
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
