/**
 * Runs the experiments an experiment definition declares, with real models, and writes the results to a new directory.
 *
 *   node src/cli.ts <experiment.ts> --out <new dir> --budget-usd <n> [--only <task id>] [--trials <n>]
 *
 * The upstream API key comes from EVALS_AZURE_API_KEY and is used only by the host relay. `--trials` overrides every
 * experiment's trials per variant, for a pilot. New sessions stop starting once the recorded cost passes the budget;
 * the comparison is then incomplete.
 */
import { randomBytes, randomInt } from "node:crypto";
import { mkdir, mkdtemp, realpath, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { parseArgs } from "node:util";
import { z } from "zod";
import { hostGit, planFixture, readTree } from "./fixture.ts";
import type { Git } from "./fixture.ts";
import { judgeOutcome } from "./judge.ts";
import { Experiment } from "./models.ts";
import type { Judgment, Outcome } from "./models.ts";
import { runExperiment } from "./orchestrator.ts";
import { linePrinter } from "./print.ts";
import { startRelay } from "./relay.ts";
import { openSandbox } from "./sandbox.ts";
import { runTrial } from "./trial.ts";
import type { SessionHost } from "./trial.ts";

/** What an experiment definition's default export resolves to. */
const Definition = z.object({ upstream: z.instanceof(URL), experiments: z.array(Experiment).min(1) });
/** An experiment definition module; its default export is checked by calling it and parsing the result with `Definition`. */
const DefinitionModule = z.object({
  default: z.custom<(git: Git) => Promise<z.input<typeof Definition>>>((value) => typeof value === "function"),
});

/** Runs the experiments and prints each one's result as a line of compact JSON. */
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
  const experiments = loaded.experiments
    .filter((experiment) => !options.only || experiment.id === options.only)
    .map((experiment) => ({ ...experiment, trialsPerVariant: options.trials ?? experiment.trialsPerVariant }));
  const [first] = experiments;
  if (!first) {
    throw new Error(`no task with id ${options.only}; the definition declares ${loaded.experiments.map((e) => e.id).join(", ")}`);
  }
  const out = resolve(options.out);
  await mkdir(out);

  // SIGINT stops running sessions; passing the budget only stops new ones from starting.
  const stop = new AbortController();
  process.once("SIGINT", () => stop.abort());
  let spentUSD = 0;
  const spend = (costUSD: number) => {
    spentUSD += costUSD;
  };
  const admit = () => !stop.signal.aborted && spentUSD <= options.budgetUSD;

  const model = first.harness.model.id;
  if (experiments.some((experiment) => experiment.harness.model.id !== model || experiment.judge.model.id !== model)) {
    throw new Error("the relay serves one model; every harness and judge must use it");
  }
  // Each session sends one request per model step; 200 bounds a looping session well above the steps a task needs.
  await using relay = await startRelay({ upstream: loaded.upstream, model, apiKey: options.apiKey, maxRequestsPerToken: 200 });
  const allowedHosts = [new URL(relay.url).host];
  await using sandbox = await openSandbox(allowedHosts);
  const sessionsRoot = await realpath(await mkdtemp(join(tmpdir(), "evals-sessions-")));
  const runtime = { node: await realpath(join(packageRoot, "node_modules", ".bin", "node")), packageRoot };
  const host: SessionHost = { sandbox, relay, allowedHosts, runtime, sessionsRoot };
  const started = new Date();
  try {
    for (const experiment of experiments) {
      const dir = join(out, experiment.id);
      await mkdir(dir);
      const [base, change] = await Promise.all([readTree(git, experiment.fixture.baseCommit), readTree(git, experiment.fixture.changeCommit)]);
      const plans = {
        baseline: planFixture(experiment.fixture, base, change, experiment.contextChange, "baseline"),
        candidate: planFixture(experiment.fixture, base, change, experiment.contextChange, "candidate"),
      };
      const run = await runExperiment(experiment, {
        concurrency: 3,
        random: () => randomInt(2 ** 32) / 2 ** 32,
        blindId: () => randomBytes(6).toString("hex"),
        runTrial: async (trial) => {
          const outcome: Outcome = !admit()
            ? { kind: "error", trialId: trial.id, error: "not started: the run was stopped or the budget was spent" }
            : await runTrial(host, git, trial, { prompt: experiment.prompt, harness: experiment.harness, outcome: experiment.outcome, plan: plans[trial.variant], timeoutMs: 30 * 60_000 }, stop.signal);
          if (outcome.kind === "captured") {
            spend(outcome.session.costUSD);
          }
          await writeFile(join(dir, `outcome-${trial.id}.json`), JSON.stringify(outcome, null, 2));
          return outcome;
        },
        judge: async (blindId, submission) => {
          const judgment: Judgment = !admit()
            ? { kind: "error", blindId, error: "not started: the run was stopped or the budget was spent" }
            : await judgeOutcome(host, experiment.judge, experiment.rubric, blindId, submission, { timeoutMs: 15 * 60_000, signal: stop.signal });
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
      JSON.stringify({ started: started.toISOString(), finished: new Date().toISOString(), spentUSD, budgetUSD: options.budgetUSD, stopped: stop.signal.aborted, overBudget: spentUSD > options.budgetUSD, experiments: experiments.map(({ id, trialsPerVariant, harness, judge, target }) => ({ id, trialsPerVariant, harness, judge, target })) }, null, 2),
    );
  }
}

const stdout = linePrinter(process.stdout);
await main(stdout.print);
// After main, so a stdout failure is reported once run.json is written and the relay and sandbox are closed.
await stdout.flushed();
