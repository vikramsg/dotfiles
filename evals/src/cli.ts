#!/usr/bin/env node
import { Command, CommanderError, InvalidArgumentError, Option } from "commander";
import manifest from "../package.json" with { type: "json" };
import type { ApiOptions } from "./api.ts";
import type { RunOptions } from "./run.ts";
import type { SkillRequest } from "./skill.ts";

export type CliHandlers = {
  run(options: RunOptions): Promise<void>;
  sessionRunner(requestPath: string): Promise<void>;
  api(options: ApiOptions): Promise<void>;
  skill(request: SkillRequest): Promise<void>;
};

function nonempty(value: string): string {
  if (value.trim() === "") {
    throw new InvalidArgumentError("must not be empty");
  }
  return value;
}

function positiveNumber(value: string): number {
  const number = Number(value);
  if (!Number.isFinite(number) || number <= 0) {
    throw new InvalidArgumentError("must be a positive number");
  }
  return number;
}

function positiveInteger(value: string): number {
  const number = positiveNumber(value);
  if (!Number.isSafeInteger(number)) {
    throw new InvalidArgumentError("must be a positive integer");
  }
  return number;
}

type RunFlags = Omit<RunOptions, "definition" | "budgetUSD" | "candidates"> & {
  budgetUsd: number;
  candidate?: Array<string>;
  baselineOnly?: boolean;
};

export function createProgram(handlers: CliHandlers): Command {
  const program = new Command("evals")
    .description("Evaluate changes to agent context")
    .version(manifest.version, "-v, --version")
    .showHelpAfterError()
    .allowExcessArguments(false)
    .exitOverride();

  program
    .command("run")
    .description("Run an experiment and write its artifacts")
    .argument("<definition>", "path to the experiment definition", nonempty)
    .requiredOption("--budget-usd <amount>", "stop admitting work after recording this cost in USD", positiveNumber)
    .option("--only <task>", "run only this task", nonempty)
    .option("--trials <count>", "trials per variant", positiveInteger)
    .option("--candidate <name>", "compare this candidate (repeatable)", (value, names: Array<string> = []) => [...names, nonempty(value)])
    .addOption(new Option("--baseline-only", "run no candidates").conflicts("candidate"))
    .option("--concurrency <count>", "maximum parallel sessions or judgments", positiveInteger)
    .option("--repo <path>", "fixture worktree (default: Git root of the current directory)", nonempty)
    .option("--out <dir>", "runs directory (default: <worktree>/.evals/runs)", nonempty)
    .action(async (definition: string, flags: RunFlags) => {
      const { candidate, baselineOnly, budgetUsd, ...options } = flags;
      await handlers.run({
        ...options, definition, budgetUSD: budgetUsd,
        candidates: baselineOnly ? { kind: "baseline-only" } : candidate ? { kind: "named", names: candidate } : { kind: "all" },
      });
    });

  program.command("internal", { hidden: true })
    .command("session-runner")
    .argument("<request-path>")
    .action((requestPath: string) => handlers.sessionRunner(requestPath));

  program.command("api")
    .description("Inspect saved runs or calibrate a blind judge")
    .argument("<operation-or-method>")
    .argument("[path]")
    .option("--param <key=value>", "set an operation parameter (repeatable)", (value, params: Array<string>) => [...params, value], [])
    .option("--data <json|@file|->", "send JSON from the command line, a file, or stdin")
    .action((target: string, path: string | undefined, { param, data }: { param: Array<string>; data?: string }) =>
      handlers.api({ target, path, params: param, ...(data !== undefined && { data }) }),
    );

  const skills = program.command("skill").description("Inspect bundled agent skills");
  skills.command("list")
    .description("List bundled skills")
    .action(() => handlers.skill({ kind: "list" }));
  skills.command("show")
    .description("Print a skill file")
    .argument("<name>")
    .argument("[file]", "file within the skill", "SKILL.md")
    .action((name: string, file: string) => handlers.skill({ kind: "show", name, file }));
  skills.command("path")
    .description("Print the bundled skill directory")
    .argument("<name>")
    .action((name: string) => handlers.skill({ kind: "path", name }));

  return program;
}

if (import.meta.main) {
  const program = createProgram({
    async run(options) {
      const [{ run }, { linePrinter }] = await Promise.all([import("./run.ts"), import("./print.ts")]);
      const stdout = linePrinter(process.stdout);
      await run(options, import.meta.filename, stdout.print);
      await stdout.flushed();
    },
    async sessionRunner(requestPath) {
      const { runSessionFile } = await import("./session-runner.ts");
      await runSessionFile(requestPath);
    },
    async api(options) {
      const [{ api }, { linePrinter }] = await Promise.all([import("./api.ts"), import("./print.ts")]);
      const stdout = linePrinter(process.stdout);
      const stop = new AbortController();
      const interrupt = () => stop.abort();
      process.once("SIGINT", interrupt);
      try {
        stdout.print(JSON.stringify(await api(options, stop.signal)));
        await stdout.flushed();
      } finally {
        process.off("SIGINT", interrupt);
      }
    },
    async skill(request) {
      const [{ skill }, { linePrinter }] = await Promise.all([import("./skill.ts"), import("./print.ts")]);
      const stdout = linePrinter(process.stdout);
      stdout.write(await skill(request));
      await stdout.flushed();
    },
  });
  try {
    await program.parseAsync();
  } catch (error) {
    if (error instanceof CommanderError) {
      process.exitCode = error.exitCode;
    } else {
      process.stderr.write(`${error instanceof Error ? error.message : String(error)}\n`);
      process.exitCode = 1;
    }
  }
}
