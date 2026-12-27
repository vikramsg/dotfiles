/**
 * Builds a task's starting filesystem from historical commits of a host repository: one synthetic commit holding the
 * base tree and the context, plus the task's change left uncommitted. Fixture content is only data: the host writes
 * it and runs git on it before any agent starts, and never runs anything from it.
 */
import { spawn } from "node:child_process";
import { chmod, mkdir, realpath, rm, writeFile } from "node:fs/promises";
import { dirname, join } from "node:path";
import { z } from "zod";
import type { Context, ContextChange, FileEdit, FixtureSource, TrialExecution, UpstreamRepository } from "./models.ts";

export type FileEntry = { content: Buffer; executable: boolean };
export type Tree = ReadonlyMap<string, FileEntry>;

/** Runs git with an argument list and optional stdin, and resolves with its stdout. Rejects on a non-zero exit. */
export type Git = (args: ReadonlyArray<string>, options?: { cwd?: string; input?: Buffer }) => Promise<Buffer>;

/** Runs the `git` executable in `repository` by default, with `env` as its whole environment. */
function gitIn(repository: string, env: NodeJS.ProcessEnv): Git {
  return (args, options = {}) =>
    new Promise((resolve, reject) => {
      const child = spawn("git", ["-c", "core.hooksPath=/dev/null", ...args], { cwd: options.cwd ?? repository, env, stdio: ["pipe", "pipe", "pipe"] });
      const out: Array<Buffer> = [];
      const err: Array<Buffer> = [];
      child.stdout.on("data", (chunk: Buffer) => out.push(chunk));
      child.stderr.on("data", (chunk: Buffer) => err.push(chunk));
      child.on("error", reject);
      child.on("close", (code) =>
        code === 0
          ? resolve(Buffer.concat(out))
          : reject(new Error(`git ${args[0]} failed: ${Buffer.concat(err).toString().trim()}`)),
      );
      // A git that exits before reading all of its input fails through `close`; the broken pipe is not a second error.
      child.stdin.on("error", () => {});
      child.stdin.end(options.input);
    });
}

/** The canonical root of the Git worktree containing `directory`. */
export async function repositoryRoot(directory: string, env: NodeJS.ProcessEnv): Promise<string> {
  const root = await gitIn(directory, { PATH: env.PATH })(["rev-parse", "--show-toplevel"]);
  return realpath(root.toString().replace(/\r?\n$/, ""));
}

/**
 * A {@link Git} backed by the `git` executable. `cwd` defaults to `repository`, and there a command that names a commit
 * missing from the clone fetches it, as {@link fetchingMissingCommits} says.
 *
 * Commands run with no global or system git config, so the user's settings, hooks and credential helpers never apply to
 * fixtures or upstream repositories. Only the fetch of missing commits from the repository's own `origin`, which may be
 * private, runs with the host's environment and config, so its SSH agent and credential helpers sign it in. No command
 * prompts on a terminal, so a fetch that needs credentials it lacks fails instead of waiting. `env` is the host
 * environment the fetch from `origin` runs with; every other command gets only its `PATH`.
 */
export function hostGit(repository: string, env: NodeJS.ProcessEnv): Git {
  // Fixed dates give every fixture commit the same ID shape in both variants.
  const date = "2026-01-01T00:00:00Z";
  const isolated = gitIn(repository, { PATH: env.PATH, GIT_CONFIG_GLOBAL: "/dev/null", GIT_CONFIG_NOSYSTEM: "1", GIT_TERMINAL_PROMPT: "0", GIT_AUTHOR_DATE: date, GIT_COMMITTER_DATE: date });
  return fetchingMissingCommits(isolated, gitIn(repository, { ...env, GIT_TERMINAL_PROMPT: "0" }));
}

/**
 * Wraps `git` so that a failed command on the host repository (no `cwd`) that names a commit missing from the clone,
 * such as one only a pull request's ref reaches, fetches the missing commits by ID from `origin` with `fetchOrigin` and
 * runs once more. Any other failure is rethrown as it was.
 */
export function fetchingMissingCommits(git: Git, fetchOrigin: Git): Git {
  return async (args, options) => {
    try {
      return await git(args, options);
    } catch (error) {
      if (options?.cwd !== undefined) {
        throw error;
      }
      const named = [...new Set(args.flatMap((arg) => arg.match(/\b[0-9a-f]{40}\b/g) ?? []))];
      const present = await Promise.all(named.map((commit) => git(["cat-file", "-e", `${commit}^{commit}`]).then(() => true, () => false)));
      const missing = named.filter((_, index) => !present[index]);
      if (missing.length === 0) {
        throw error;
      }
      await fetchOrigin(["fetch", "--quiet", "--no-tags", "origin", ...missing]);
      return git(args, options);
    }
  };
}

const GitTreeEntry = z.tuple([z.string(), z.string(), z.string(), z.string().min(1)]);
const GitBlobHeader = z.tuple([z.string(), z.literal("blob"), z.string().regex(/^\d+$/).transform(Number).pipe(z.int().nonnegative())]);

function treeEntry(line: string) {
  const [mode, type, object, path] = GitTreeEntry.parse(/^(\S+) (\S+) (\S+)\t(.*)$/s.exec(line)?.slice(1));
  return { mode, type, object, path };
}

function readBlob(batch: Buffer, offset: number, expected: string) {
  const headerEnd = batch.indexOf(0x0a, offset);
  if (headerEnd === -1) {
    throw new Error(`missing git batch header for ${expected}`);
  }
  const [object, , size] = GitBlobHeader.parse(batch.toString("utf8", offset, headerEnd).split(" "));
  const start = headerEnd + 1;
  const end = start + size;
  if (object !== expected || batch[end] !== 0x0a) {
    throw new Error(`mismatched or truncated git batch blob for ${expected}`);
  }
  return { content: batch.subarray(start, end), next: end + 1 };
}

/**
 * Reads every regular file of a commit. Symlinks and submodules are left out, so a fixture cannot point outside
 * itself.
 */
export async function readTree(git: Git, commit: string): Promise<Tree> {
  const entries = (await git(["ls-tree", "-r", "-z", commit]))
    .toString()
    .split("\0")
    .filter(Boolean)
    .map(treeEntry)
    .filter((entry) => entry.type === "blob" && (entry.mode === "100644" || entry.mode === "100755"));
  const batch = await git(["cat-file", "--batch"], { input: Buffer.from(entries.map((e) => e.object).join("\n") + "\n") });
  const tree = new Map<string, FileEntry>();
  let offset = 0;
  for (const entry of entries) {
    const { content, next } = readBlob(batch, offset, entry.object);
    tree.set(entry.path, { content, executable: entry.mode === "100755" });
    offset = next;
  }
  return tree;
}

/** Applies edits in order. Fails when an add, delete or modify cannot match the file's starting state. */
export function applyEdits(tree: Tree, edits: ReadonlyArray<FileEdit>): Tree {
  const next = new Map(tree);
  for (const edit of edits) {
    const current = next.get(edit.path);
    if (edit.kind === "add") {
      if (current) {
        throw new Error(`cannot add ${edit.path}: it exists`);
      }
      next.set(edit.path, { content: Buffer.from(edit.content), executable: edit.executable ?? false });
      continue;
    }
    if (!current) {
      throw new Error(`cannot ${edit.kind} ${edit.path}: it does not exist`);
    }
    if (edit.kind === "delete") {
      next.delete(edit.path);
      continue;
    }
    const text = current.content.toString();
    const at = text.indexOf(edit.find);
    if (edit.find === "" ? text !== "" : at === -1 || text.indexOf(edit.find, at + 1) !== -1) {
      throw new Error(`cannot modify ${edit.path}: the text to replace must occur exactly once`);
    }
    next.set(edit.path, { ...current, content: Buffer.from(text.slice(0, at) + edit.replace + text.slice(at + edit.find.length)) });
  }
  return next;
}

/** The fixture's committed files and its uncommitted change: new content, or null for a deleted file. */
export type FixturePlan = { committed: Tree; uncommitted: ReadonlyMap<string, FileEntry | null> };

export type FixturePlanner = (fixture: FixtureSource, task: { withheld: ReadonlyArray<string>; contextChange: ContextChange | null }) => Promise<FixturePlan>;

/** Shares each commit read across the fixture plans of one run. */
export function fixturePlanner(git: Git): FixturePlanner {
  const trees = new Map<string, Promise<Tree>>();
  const treeOf = (commit: string) => {
    const read = trees.get(commit) ?? readTree(git, commit);
    trees.set(commit, read);
    return read;
  };
  return async (fixture, task) => planFixture(fixture, task, await treeOf(fixture.baseCommit), await treeOf(fixture.changeCommit));
}

const isExcluded = (path: string, prefixes: ReadonlyArray<string>) =>
  prefixes.some((prefix) => path === prefix || path.startsWith(`${prefix}/`));

/**
 * Plans a task's fixture with the starting context (`contextChange` null) or with a context change applied. The change
 * is part of the committed base, so the task's change, which the agent sees as uncommitted, is the same either way.
 * `base` and `change` are the source's two commits.
 */
export function planFixture(
  fixture: FixtureSource,
  task: { withheld: ReadonlyArray<string>; contextChange: ContextChange | null },
  base: Tree,
  change: Tree,
): FixturePlan {
  const { contextChange, withheld } = task;
  const kept = (tree: Tree) => new Map([...tree].filter(([path]) => !isExcluded(path, fixture.exclude)));
  const baseKept = kept(base);
  const baseEdited = applyEdits(baseKept, fixture.baseEdits);
  const committed = contextChange ? applyEdits(baseEdited, contextChange.edits) : baseEdited;
  const changeKept = kept(change);
  const uncommitted = new Map<string, FileEntry | null>();
  const changedPaths = new Set([...baseKept.keys(), ...changeKept.keys()]);
  for (const path of changedPaths) {
    if (withheld.includes(path)) {
      continue;
    }
    const before = base.get(path);
    const after = changeKept.get(path) ?? null;
    if (before && after && before.content.equals(after.content) && before.executable === after.executable) {
      continue;
    }
    if (contextChange?.edits.some((edit) => edit.path === path) || fixture.baseEdits.some((edit) => edit.path === path)) {
      throw new Error(`${path} is both edited in the fixture and part of the task's change`);
    }
    uncommitted.set(path, after);
  }
  return { committed, uncommitted };
}

/** Reads a starting context file from a plan with the starting context. Fails when the file does not exist. */
export function readContext(plan: FixturePlan, path: string): Context {
  const entry = plan.committed.get(path);
  if (!entry) {
    throw new Error(`the fixture has no ${path} to start from`);
  }
  return { path, content: entry.content.toString() };
}

/**
 * Paths a context proposal must not name, so learned guidance stays general: each changed, withheld or scored file
 * and its parent directories of two or more segments, such as `bin/tool`. Single-segment directory names and paths
 * the starting contexts already name are excluded.
 */
export function taskPaths(plan: FixturePlan, execution: Pick<TrialExecution, "withheld" | "outcome">, contexts: ReadonlyArray<Context>): Array<string> {
  const paths = new Set<string>();
  for (const path of [...plan.uncommitted.keys(), ...execution.withheld, ...(execution.outcome.paths ?? [])]) {
    const segments = path.split("/");
    paths.add(path);
    for (let end = 2; end < segments.length; end++) {
      paths.add(segments.slice(0, end).join("/"));
    }
  }
  return [...paths].filter((path) => !contexts.some((context) => context.content.includes(path))).sort();
}

async function writeTree(root: string, files: Iterable<[string, FileEntry]>): Promise<void> {
  for (const [path, entry] of files) {
    const target = join(root, path);
    await mkdir(dirname(target), { recursive: true });
    await writeFile(target, entry.content);
    await chmod(target, entry.executable ? 0o755 : 0o644);
  }
}

/**
 * Writes a planned fixture into the empty directory `workspace` as a fresh repository with one commit on `main`, then
 * writes the uncommitted change.
 */
export async function writeFixture(git: Git, plan: FixturePlan, workspace: string): Promise<void> {
  await writeTree(workspace, plan.committed);
  const env = ["-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid", "-c", "commit.gpgsign=false"];
  await git(["init", "--quiet", "--initial-branch=main", "--template="], { cwd: workspace });
  // --force: a historical file can be tracked even though the fixture's .gitignore matches it.
  await git(["add", "--all", "--force"], { cwd: workspace });
  await git([...env, "commit", "--quiet", "--message=Start"], { cwd: workspace });
  for (const [path, entry] of plan.uncommitted) {
    if (entry) {
      await writeTree(workspace, [[path, entry]]);
    } else {
      await rm(join(workspace, path));
    }
  }
}

/**
 * Fetches each upstream repository's pinned commits, with their history, into a new bare repository `<cache>/<name>`:
 * nothing but those commits, a tag for each ref, and `HEAD` detached at the last ref listed. Fetching by commit ID
 * means a later push upstream cannot change what a session sees.
 */
export async function fetchUpstreams(git: Git, repositories: Readonly<Record<string, UpstreamRepository>>, cache: string): Promise<void> {
  for (const [name, { url, refs }] of Object.entries(repositories)) {
    const repository = join(cache, name);
    await git(["init", "--quiet", "--bare", "--template=", repository], { cwd: cache });
    const commits = Object.values(refs);
    await git(["fetch", "--quiet", "--no-tags", url, ...new Set(commits)], { cwd: repository });
    for (const [ref, commit] of Object.entries(refs)) {
      await git(["update-ref", `refs/tags/${ref}`, commit], { cwd: repository });
    }
    await git(["update-ref", "--no-deref", "HEAD", commits.at(-1) ?? ""], { cwd: repository });
  }
}

/** Copies each repository {@link fetchUpstreams} wrote under `cache` into `<directory>/<name>`, with no remote to fetch from. */
export async function copyUpstreams(git: Git, names: ReadonlyArray<string>, cache: string, directory: string): Promise<void> {
  for (const name of names) {
    const copy = join(directory, name);
    await git(["clone", "--quiet", "--bare", "--no-hardlinks", "--template=", join(cache, name), copy], { cwd: directory });
    await git(["remote", "remove", "origin"], { cwd: copy });
  }
}

/** Fetches each distinct fixture's upstreams once and supplies fresh copies to its sessions. */
export async function prepareUpstreamCopies(git: Git, fixtures: ReadonlyArray<FixtureSource>, root: string) {
  const caches = new Map<string, { directory: string; names: Array<string> }>();
  for (const { upstreamRepositories } of fixtures) {
    if (upstreamRepositories === undefined || Object.keys(upstreamRepositories).length === 0) {
      continue;
    }
    const key = JSON.stringify(upstreamRepositories);
    if (caches.has(key)) {
      continue;
    }
    const directory = join(root, `upstream-cache-${caches.size}`);
    await mkdir(directory);
    await fetchUpstreams(git, upstreamRepositories, directory);
    caches.set(key, { directory, names: Object.keys(upstreamRepositories) });
  }
  return (fixture: FixtureSource): ((directory: string) => Promise<void>) | undefined => {
    const cache = caches.get(JSON.stringify(fixture.upstreamRepositories ?? {}));
    return cache === undefined ? undefined : (directory) => copyUpstreams(git, cache.names, cache.directory, directory);
  };
}
