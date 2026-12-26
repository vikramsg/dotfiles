import { readFile, readdir, realpath, rename, rm, writeFile } from "node:fs/promises";
import { isAbsolute, join, relative, resolve, sep } from "node:path";
import type { z } from "zod";
import { ExperimentResult, HoldoutResult, RunId, RunRecord } from "./models.ts";

/** Resolves explicit output from the caller, or locates the default in the fixture worktree. */
export function runsDirectory(repository: string, cwd: string, out?: string): string {
  return out === undefined ? join(repository, ".evals", "runs") : resolve(cwd, out);
}

/** Publishes the finalized record once it is complete, so inspection cannot read a partial JSON file. */
export async function writeRun(directory: string, run: RunRecord): Promise<void> {
  const temporary = join(directory, ".run.json.tmp");
  try {
    await writeFile(temporary, JSON.stringify(run, null, 2));
    await rename(temporary, join(directory, "run.json"));
  } finally {
    await rm(temporary, { force: true });
  }
}

function isMissing(error: unknown): boolean {
  return error instanceof Error && "code" in error && error.code === "ENOENT";
}

/** Reads the named artifact without following links to a path outside the canonical runs directory. */
async function readArtifact<T>(root: string, path: string, schema: z.ZodType<T>): Promise<T | undefined> {
  try {
    const file = await realpath(join(root, path));
    const location = relative(root, file);
    if (location === ".." || location.startsWith(`..${sep}`) || isAbsolute(location)) {
      throw new Error(`artifact is outside the runs directory: ${path}`);
    }
    return schema.parse(JSON.parse(await readFile(file, "utf8")));
  } catch (error) {
    if (!isMissing(error)) {
      throw error;
    }
    return undefined;
  }
}

export async function listRuns(directory: string): Promise<Array<RunRecord["run"]>> {
  try {
    const root = await realpath(directory);
    const entries = await readdir(root, { withFileTypes: true });
    const runs: Array<RunRecord["run"]> = [];
    for (const entry of entries) {
      if (entry.isDirectory() && RunId.safeParse(entry.name).success) {
        const artifact = await readArtifact(root, join(entry.name, "run.json"), RunRecord);
        if (artifact !== undefined) {
          runs.push(artifact.run);
        }
      }
    }
    return runs.sort((a, b) => b.started.localeCompare(a.started));
  } catch (error) {
    if (!isMissing(error)) {
      throw error;
    }
    return [];
  }
}

async function requireRun(root: string, id: string): Promise<RunRecord> {
  const artifact = await readArtifact(root, join(id, "run.json"), RunRecord);
  if (artifact === undefined) {
    throw new Error(`no recorded run ${id} in ${root}`);
  }
  return artifact;
}

export async function getRun(directory: string, id: string): Promise<RunRecord> {
  return requireRun(await realpath(directory), id);
}

export async function runResults(directory: string, id: string) {
  const root = await realpath(directory);
  const run = await requireRun(root, id);
  const tasks: Array<[string, ExperimentResult]> = [];
  for (const task of Object.keys(run.tasks)) {
    const artifact = await readArtifact(root, join(id, task, "result.json"), ExperimentResult);
    if (artifact !== undefined) {
      tasks.push([task, artifact]);
    }
  }
  const holdout = await readArtifact(root, join(id, "holdout.json"), HoldoutResult);
  return { tasks: Object.fromEntries(tasks), holdout: holdout ?? null };
}
