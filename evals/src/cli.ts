#!/usr/bin/env node
import { readFile } from "node:fs/promises";
import { resolve } from "node:path";
import { addAbortSignal } from "node:stream";
import { text } from "node:stream/consumers";
import { Command, CommanderError, InvalidArgumentError, Option } from "commander";
import manifest from "../package.json" with { type: "json" };
import type { ApiContext, ApiOptions } from "./api.ts";
import { Config } from "./models.ts";
import type { RunOptions } from "./run.ts";
import type { SkillRequest } from "./skill.ts";

/** What `evals run` parsed: the run's options, with the `--repo` and `--out` paths as given instead of resolved. */
export type RunCommand = Omit<RunOptions, "repository" | "runsDir"> & { repo?: string; out?: string };

export type CliHandlers = {
  run(command: RunCommand): Promise<void>;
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

type RunFlags = Omit<RunCommand, "definition" | "budgetUSD" | "candidates"> & {
  budgetUsd: number;
  candidate?: Array<string>;
  baselineOnly?: boolean;
};

export function createProgram(config: Config, handlers: CliHandlers): Command {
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
    .option("--out <dir>", `runs directory (default: <worktree>/${config.runsDir})`, nonempty)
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
  const config = Config.parse({});
  const program = createProgram(config, {
    async run({ repo, out, ...options }) {
      const [{ run }, { takeCredentialOverrides }, { repositoryRoot }, { linePrinter }] = await Promise.all([
        import("./run.ts"), import("./credentials.ts"), import("./fixture.ts"), import("./print.ts"),
      ]);
      // Taken before the repository lookup, so no git command inherits the credentials.
      const overrides = takeCredentialOverrides(process.env);
      const cwd = process.cwd();
      const repository = await repositoryRoot(resolve(cwd, repo ?? "."), process.env);
      // An explicit runs directory is relative to the caller; the default is relative to the fixture repository.
      const runsDir = out === undefined ? resolve(repository, config.runsDir) : resolve(cwd, out);
      const stdout = linePrinter(process.stdout);
      await run({ ...options, repository, runsDir }, overrides, import.meta.filename, stdout.print);
      await stdout.flushed();
    },
    async sessionRunner(requestPath) {
      const { runSessionFile } = await import("./session-runner.ts");
      await runSessionFile(requestPath);
    },
    async api(options) {
      const [{ api }, { readOpenCodeAzure, resolveAzureApiKey, takeCredentialOverrides }, { repositoryRoot }, { linePrinter }] = await Promise.all([
        import("./api.ts"), import("./credentials.ts"), import("./fixture.ts"), import("./print.ts"),
      ]);
      const cwd = process.cwd();
      const context: ApiContext = {
        cwd,
        // Resolved only when an operation reads runs, so `api doc` and `api post /api/judge` work outside a Git checkout.
        runsDir: async (out) => (out === undefined ? resolve(await repositoryRoot(cwd, process.env), config.runsDir) : resolve(cwd, out)),
        readDataFile: (file, signal) => readFile(file, { encoding: "utf8", signal }),
        readStdin: (signal) => text(addAbortSignal(signal, process.stdin)),
        resolveJudgeKey(signal) {
          const { azureApiKey } = takeCredentialOverrides(process.env);
          return resolveAzureApiKey(azureApiKey, () => readOpenCodeAzure(process.env, signal));
        },
        fetch,
      };
      const stdout = linePrinter(process.stdout);
      const stop = new AbortController();
      const interrupt = () => stop.abort();
      process.once("SIGINT", interrupt);
      try {
        stdout.print(JSON.stringify(await api(options, stop.signal, context)));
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
