import { mkdtemp, mkdir, realpath, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterEach, beforeEach, expect, test } from "vitest";
import { hostGit, repositoryRoot } from "../../src/fixture.ts";

let directory: string;
beforeEach(async () => {
  directory = await realpath(await mkdtemp(join(tmpdir(), "evals-repository-")));
});
afterEach(async () => {
  await rm(directory, { recursive: true, force: true });
});

test("Git finds the fixture worktree root from a nested directory", async () => {
  const repository = join(directory, "repository");
  const nested = join(repository, "nested");
  await mkdir(nested, { recursive: true });
  await hostGit(repository, process.env)(["init", "--quiet"]);
  expect(await repositoryRoot(nested, process.env)).toBe(repository);
});

test("Git refuses a directory outside a worktree", async () => {
  await expect(repositoryRoot(directory, process.env)).rejects.toThrow(/rev-parse/);
});
