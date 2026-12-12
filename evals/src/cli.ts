/**
 * Runs the experiment of each task an experiment definition declares, with real models, and writes the results to a new directory.
 *
 *   node src/cli.ts <experiment.ts> --out <new dir> --budget-usd <n> [--only <task id>] [--trials <n>]
 *
 * The upstream API key comes from EVALS_AZURE_API_KEY and is used only by the host relay. `--only` runs one task and
 * `--trials` overrides every task's trials per variant, for a pilot. New sessions stop starting once the recorded cost
 * passes the budget; the comparison is then incomplete. `run.json` in the output directory holds the resolved run
 * configuration and the run's totals.
 */
import { randomBytes, randomInt } from "node:crypto";
import { mkdir, mkdtemp, realpath, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join, relative, resolve } from "node:path";
import { parseArgs } from "node:util";
import { z } from "zod";
import { runTrial } from "./execution.ts";
import { runExperiment } from "./experiment.ts";
import { hostGit, planFixture, readTree } from "./fixture.ts";
import type { Git } from "./fixture.ts";
import { judgeOutcome } from "./judgment.ts";
import { Definition } from "./models.ts";
import type { Judgment, Outcome, RunConfiguration, Task } from "./models.ts";
import { linePrinter } from "./print.ts";
import { startRelay } from "./relay.ts";
import { openSandbox } from "./sandbox.ts";
import type { SessionHost } from "./environment.ts";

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
  const { execution, judgment: judging } = configuration;
  const { model } = configuration.environment;
  await using relay = await startRelay({ upstream: new URL(model.upstream), model: model.id, apiKey: options.apiKey, maxRequestsPerToken: model.maxRequestsPerSession });
  const allowedHosts = [new URL(relay.url).host];
  await using sandbox = await openSandbox(allowedHosts);
  const sessionsRoot = await realpath(await mkdtemp(join(tmpdir(), "evals-sessions-")));
  const runtime = { node: await realpath(join(packageRoot, "node_modules", ".bin", "node")), packageRoot };
  const host: SessionHost = { model, sandbox, relay, allowedHosts, runtime, sessionsRoot };
  try {
    const { fixture } = execution;
    const [base, change] = await Promise.all([readTree(git, fixture.baseCommit), readTree(git, fixture.changeCommit)]);
    for (const [id, task] of Object.entries(tasks)) {
      const dir = join(out, id);
      await mkdir(dir);
      const plans = {
        baseline: planFixture(fixture, task.execution, base, change, "baseline"),
        candidate: planFixture(fixture, task.execution, base, change, "candidate"),
      };
      const run = await runExperiment(id, task, {
        concurrency,
        random: () => randomInt(2 ** 32) / 2 ** 32,
        blindId: () => randomBytes(6).toString("hex"),
        runTrial: async (trial) => {
          const outcome: Outcome = !admit()
            ? { kind: "error", trialId: trial.id, error: "not started: the run was stopped or the budget was spent" }
            : await runTrial(
                host,
                git,
                trial,
                {
                  prompt: task.execution.prompt,
                  harness: execution.harness,
                  outcome: task.execution.outcome,
                  plan: plans[trial.variant],
                  timeoutMs: execution.harness.sessionTimeoutMinutes * 60_000,
                },
                stop.signal,
              );
          if (outcome.kind === "captured") {
            spend(outcome.session.costUSD);
          }
          await writeFile(join(dir, `outcome-${trial.id}.json`), JSON.stringify(outcome, null, 2));
          return outcome;
        },
        judge: async (blindId, submission) => {
          const judgment: Judgment = !admit()
            ? { kind: "error", blindId, error: "not started: the run was stopped or the budget was spent" }
            : await judgeOutcome(host, judging.harness, task.judgment, blindId, submission, {
                timeoutMs: judging.harness.judgmentTimeoutMinutes * 60_000,
                signal: stop.signal,
              });
          if (judgment.kind === "scored") {
            spend(judgment.session.costUSD);
          }
          return judgment;
        },
        freeze: (judgments) => writeFile(join(dir, "judgments.json"), JSON.stringify(judgments, null, 2), { flag: "wx" }),
      });
      await writeFile(join(dir, "assignment.json"), JSON.stringify({ order: run.order, blindIds: run.assignment }, null, 2));
      await writeFile(join(dir, "result.json"), JSON.stringify(run.result, null, 2));
      print(JSON.stringify(run.result));
    }
  } finally {
    await rm(sessionsRoot, { recursive: true, force: true });
    await writeFile(
      join(out, "run.json"),
      JSON.stringify(
        {
          ...configuration,
          run: { ...configuration.run, finished: new Date().toISOString() },
          totals: { spentUSD, stopped: stop.signal.aborted, overBudget: spentUSD > budgetUSD },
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
