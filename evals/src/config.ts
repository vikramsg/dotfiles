import { readFile } from "node:fs/promises";
import { dirname, isAbsolute, resolve } from "node:path";
import { z } from "zod";
import { Nonblank } from "./models.ts";

export const Config = z.strictObject({ repo: Nonblank.optional(), runsDir: Nonblank.optional() });
export type Config = z.infer<typeof Config>;

const ConfigEnvironment = z.object({
  EVALS_CONFIG: Nonblank.optional(),
  EVALS_REPO: Nonblank.optional(),
  EVALS_RUNS_DIR: Nonblank.optional(),
  XDG_CONFIG_HOME: z.string().optional(),
});

function absoluteLocations(config: Config, from: string): Config {
  const { repo, runsDir } = config;
  return {
    ...(repo !== undefined && { repo: resolve(from, repo) }),
    ...(runsDir !== undefined && { runsDir: resolve(from, runsDir) }),
  };
}

async function readConfigFile(file: string, explicit: boolean, read: (file: string) => Promise<string>): Promise<Config> {
  let content: string;
  try {
    content = await read(file);
  } catch (error) {
    if (!explicit && error instanceof Error && "code" in error && error.code === "ENOENT") {
      return {};
    }
    throw new Error(`cannot read evals config ${file}: ${error instanceof Error ? error.message : String(error)}`, { cause: error });
  }
  let decoded: unknown;
  try {
    decoded = JSON.parse(content);
  } catch (error) {
    throw new Error(`invalid evals config ${file}: expected valid JSON`, { cause: error });
  }
  const result = Config.safeParse(decoded);
  if (!result.success) {
    throw new Error(`invalid evals config ${file}: ${z.prettifyError(result.error)}`);
  }
  return result.data;
}

export async function loadConfig(
  options: { file?: string | undefined; cwd: string; home: string; env: NodeJS.ProcessEnv },
  read = (file: string) => readFile(file, "utf8"),
): Promise<Config> {
  const { cwd, home } = options;
  const { EVALS_CONFIG, EVALS_REPO: repo, EVALS_RUNS_DIR: runsDir, XDG_CONFIG_HOME: xdg } = ConfigEnvironment.parse(options.env);
  const explicit = options.file === undefined ? EVALS_CONFIG : Nonblank.parse(options.file);
  const file = explicit === undefined
    ? resolve(xdg && isAbsolute(xdg) ? xdg : resolve(home, ".config"), "evals", "config.json")
    : resolve(cwd, explicit);
  const settings = await readConfigFile(file, explicit !== undefined, read);
  return { ...absoluteLocations(settings, dirname(file)), ...absoluteLocations({ repo, runsDir }, cwd) };
}

export async function resolveRunsDir(
  config: Config,
  cwd: string,
  out: string | undefined,
  repository: () => Promise<string>,
): Promise<string> {
  if (out !== undefined) {
    return resolve(cwd, out);
  }
  return config.runsDir ?? resolve(await repository(), ".evals", "runs");
}
