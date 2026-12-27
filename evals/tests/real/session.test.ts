/**
 * Opt-in checks of the real sandbox and embedded OpenCode, against a fake model endpoint so no paid model is called.
 * Fixtures come from scratch git repositories the tests create.
 */
import { existsSync } from "node:fs";
import { mkdir, mkdtemp, readFile, symlink, writeFile } from "node:fs/promises";
import { homedir } from "node:os";
import { dirname, join } from "node:path";
import { pathToFileURL } from "node:url";
import { afterAll, beforeAll, describe, expect, test } from "vitest";
import { z } from "zod";
import { applyEdits, copyUpstreams, fetchUpstreams, hostGit, planFixture, readTree } from "../../src/fixture.ts";
import { runTrial } from "../../src/execution.ts";
import type { Git } from "../../src/fixture.ts";
import type { ContextChange, FixtureSource, Trial } from "../../src/models.ts";
import { sessionPolicy } from "../../src/sandbox.ts";
import { fakeRealKey, harness, startRealHost } from "./host.ts";
import type { UpstreamRequest } from "./fake-upstream.ts";

let real: Awaited<ReturnType<typeof startRealHost>>;

/** Writes `files` into the scratch repository at `source`, commits every change and returns the commit's ID. */
async function commitFiles(git: Git, source: string, files: Record<string, string>, message: string): Promise<string> {
  for (const [path, content] of Object.entries(files)) {
    await mkdir(dirname(join(source, path)), { recursive: true });
    await writeFile(join(source, path), content);
  }
  await git(["add", "--all"]);
  await git(["-c", "user.name=T", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false", "commit", "--quiet", "--message", message]);
  return (await git(["rev-parse", "HEAD"])).toString().trim();
}

/** A fresh scratch repository in the sessions root, which sessions cannot read, and a {@link Git} for it. */
async function scratchRepository(sessionsRoot: string): Promise<{ source: string; git: Git }> {
  const source = await mkdtemp(join(sessionsRoot, "source-"));
  const git = hostGit(source, process.env);
  await git(["init", "--quiet", "--initial-branch=main", "--template="]);
  return { source, git };
}
beforeAll(async () => {
  real = await startRealHost();
});
afterAll(async () => {
  await real?.[Symbol.asyncDispose]();
});

describe("sandbox isolation", () => {
  test("a sandboxed process reads only its own session and runtime, writes only its own writable directories, and reaches only the model's host, through the proxy", async () => {
    const { host, allowedHosts, packageRoot, repository } = real;
    const root = await mkdtemp(join(host.sessionsRoot, "session-"));
    const sibling = await mkdtemp(join(host.sessionsRoot, "session-"));
    await writeFile(join(sibling, "canary"), "sibling");
    const environment = { root, workspace: join(root, "workspace"), home: join(root, "home"), state: join(root, "state"), upstream: join(root, "upstream") };
    for (const dir of [environment.workspace, environment.home, environment.state, environment.upstream]) {
      await mkdir(dir);
    }
    await writeFile(join(environment.workspace, "own"), "own");
    await writeFile(join(environment.upstream, "pinned"), "pinned");
    const standIns = join(environment.workspace, "bin");
    await mkdir(standIns);
    await symlink("/usr/bin/false", join(standIns, "bwrap"));
    const policy = sessionPolicy(environment, host.runtime, allowedHosts);
    const probe = join(packageRoot, "tests/real/probe.ts");
    const reads = {
      own: join(environment.workspace, "own"),
      upstream: join(environment.upstream, "pinned"),
      sibling: join(sibling, "canary"),
      source: join(packageRoot, "src/execution.ts"),
      example: join(packageRoot, "tests/real/session.test.ts"),
      userConfig: join(homedir(), ".config/opencode/opencode.json"),
      repository: join(repository, "canary"),
      runs: join(host.runtime.runs, "canary"),
    };
    const writes = { workspace: join(environment.workspace, "new"), upstream: join(environment.upstream, "new"), package: join(packageRoot, "probe-write") };
    const run = await host.sandbox.run(
      { ...policy, allowRead: [...policy.allowRead, probe] },
      [host.runtime.node, probe, join(environment.state, "probe.json"), real.upstream.url.href],
      { HOME: environment.home, PROBE_PATHS: JSON.stringify(reads), PROBE_WRITES: JSON.stringify(writes) },
      AbortSignal.timeout(60_000),
      [standIns],
    );
    expect(run.exitCode).toBe(0);
    const result = JSON.parse(await readFile(join(environment.state, "probe.json"), "utf8"));
    expect(result.reads).toEqual({ own: true, upstream: true, sibling: false, source: false, example: false, userConfig: false, repository: false, runs: false });
    expect(result.writes.workspace).toBe(true);
    expect(existsSync(writes.workspace)).toBe(true);
    // The read-only upstream directory refuses the write. On Linux the denied directories are an in-memory tmpfs inside
    // the sandbox, so a write there succeeds but never reaches the host; on macOS it fails.
    expect(result.writes.upstream).toBe(false);
    expect(existsSync(writes.upstream)).toBe(false);
    expect(existsSync(writes.package)).toBe(false);
    expect(result.modelHost).toBe("reached");
    expect(result.otherHost).toBe("blocked");
    expect(result.directLoopback).toBe("blocked");
  });
});

/** The model's task steps among `requests`, leaving out title requests. */
const taskSteps = (requests: ReadonlyArray<UpstreamRequest>) => requests.filter((request) => !JSON.stringify(request.body.input).includes("You name conversations"));

describe("trial", () => {
  const withheld = ["docs/README.md"];
  const canary = "Context canary 7f3a: write for the reader.";
  const contextChange: ContextChange = {
    description: "test paragraph",
    edits: [{ kind: "modify", path: "AGENTS.md", find: "## Config\n", replace: `${canary}\n\n## Config\n` }],
  };

  test("an embedded session loads the fixture's context, sees the change as uncommitted and edits the workspace", async () => {
    const { host, upstream } = real;
    // The base holds the context and an excluded plan; the change edits the code and the withheld docs.
    const { source, git } = await scratchRepository(host.sessionsRoot);
    const baseCommit = await commitFiles(
      git,
      source,
      {
        "AGENTS.md": "# Agents\n\nLoad the `writing` skill before you edit docs.\n\n## Config\n\nNothing to configure.\n",
        "src/app.py": "print('one')\n",
        "docs/README.md": "# App\n\nPrints one.\n",
        "private/note.md": "Plan\n",
      },
      "base",
    );
    const changeCommit = await commitFiles(git, source, { "src/app.py": "print('two')\n", "docs/README.md": "# App\n\nPrints two.\n" }, "change");
    const fixture: FixtureSource = { baseCommit, changeCommit, exclude: ["private"], baseEdits: [] };
    const [base, change] = await Promise.all([readTree(git, fixture.baseCommit), readTree(git, fixture.changeCommit)]);
    for (const variant of ["candidate", "baseline"] as const) {
      upstream.setScript([
        { tool: "shell", arguments: { command: "git status --porcelain", description: "Show changes" } },
        { patch: "*** Begin Patch\n*** Delete File: docs/README.md\n*** Add File: docs/README.md\n+Fake edit\n*** End Patch\n" },
        { text: "Updated the docs." },
      ]);
      const before = upstream.requests.length;
      const trial: Trial = { id: `t-${variant}`, experimentId: "real", variant, index: 0 };
      const plan = planFixture(fixture, { contextChange: variant === "candidate" ? contextChange : null, withheld }, base, change);
      const task = { prompt: "Update the documentation for these changes.", stopCondition: { kind: "completion" as const }, harness, outcome: { kind: "files" as const, paths: ["docs/README.md"] }, plan, timeoutMs: 120_000 };
      const outcome = await runTrial(host, git, trial, task, AbortSignal.timeout(150_000));
      const requests = upstream.requests.slice(before);

      expect(outcome).toMatchObject({ kind: "captured", files: { "docs/README.md": "Fake edit\n" } });
      const steps = taskSteps(requests);
      const first = JSON.stringify(steps[0]?.body.input);
      expect(first.includes(canary)).toBe(variant === "candidate");
      expect(first).toContain("Load the `writing` skill");
      expect(first).not.toContain("# Repository Guidelines");
      const input = z.array(z.looseObject({ type: z.string(), output: z.string().optional() })).parse(steps[1]?.body.input ?? []);
      const status = input.find((item) => item.type === "function_call_output")?.output ?? "";
      expect(status).toContain("src/app.py");
      expect(status).not.toContain("AGENTS.md");
      expect(status).not.toContain("private");
      expect(requests.every((request) => request.headers["api-key"] === fakeRealKey && !request.headers.authorization)).toBe(true);
    }
  });

  test("a session's tools read a pinned upstream repository without a prompt, cannot write it and see no later commit", async () => {
    const { host, upstream } = real;
    // A scratch repository with three commits. Only the first two are pinned, so the third must not reach the session.
    const { source, git } = await scratchRepository(host.sessionsRoot);
    const one = await commitFiles(git, source, { "file.txt": "first\n" }, "one");
    const two = await commitFiles(git, source, { "file.txt": "first\nsecond\n" }, "two");
    const three = await commitFiles(git, source, { "file.txt": "first\nsecond\nthird\n" }, "three");
    const cache = await mkdtemp(join(host.sessionsRoot, "upstream-cache-"));
    await fetchUpstreams(git, { scratch: { url: pathToFileURL(source).href, refs: { v1: one, v2: two } } }, cache);

    const commands = [
      "git -C ../upstream/scratch log --format=%s",
      "git -C ../upstream/scratch diff v1 v2",
      "git -C ../upstream/scratch for-each-ref --format='%(refname)'",
      "git -C ../upstream/scratch remote",
      `git -C ../upstream/scratch cat-file -t ${three}`,
      "touch ../upstream/scratch/written",
    ];
    upstream.setScript([
      ...commands.map((command) => ({ tool: "shell", arguments: { command, description: "Inspect upstream" } })),
      { tool: "read", arguments: { path: "../upstream/scratch/HEAD" } },
      { text: "Done." },
    ]);
    const before = upstream.requests.length;
    const plan = { committed: new Map([["README.md", { content: Buffer.from("Fixture\n"), executable: false }]]), uncommitted: new Map() };
    const task = {
      prompt: "Review the upstream history.",
      stopCondition: { kind: "completion" as const },
      harness,
      outcome: { kind: "response" as const },
      plan,
      upstream: (directory: string) => copyUpstreams(git, ["scratch"], cache, directory),
      timeoutMs: 120_000,
    };
    const outcome = await runTrial(host, git, { id: "t-upstream", experimentId: "real", variant: "baseline", index: 0 }, task, AbortSignal.timeout(150_000));

    expect(outcome.kind).toBe("captured");
    const last = taskSteps(upstream.requests.slice(before)).at(-1);
    const outputs = z
      .array(z.looseObject({ type: z.string(), output: z.unknown().optional() }))
      .parse(last?.body.input ?? [])
      // An output is text, or a list of content parts when the tool also returned an error.
      .flatMap((item) => (item.type === "function_call_output" ? [typeof item.output === "string" ? item.output : JSON.stringify(item.output)] : []));
    expect(outputs).toHaveLength(commands.length + 1);
    const [log, diff, refs, remotes, later, write, head] = outputs;
    expect(log?.trim()).toBe("two\none");
    expect(diff).toContain("+second");
    expect(refs?.trim()).toBe("refs/tags/v1\nrefs/tags/v2");
    expect(remotes).not.toContain("origin");
    expect(later).toContain("could not get object info");
    // macOS reports "Operation not permitted", Linux "Read-only file system".
    expect(write).toMatch(/not permitted|denied|read-only/i);
    expect(head).toContain(two);
  });

  const scratch = { committed: new Map([["README.md", { content: Buffer.from("Fixture\n"), executable: false }]]), uncommitted: new Map() };

  test("a session continues its seeded conversation: the model sees the seed turns, in order, before the prompt", async () => {
    const { host, upstream, repository } = real;
    const git = hostGit(repository, process.env);
    upstream.setScript([{ text: "Teal." }]);
    const before = upstream.requests.length;
    const seed = [
      { role: "user" as const, text: "Seed canary 41c2: my favourite colour is teal." },
      { role: "assistant" as const, text: "Seed canary 9b7e: noted, teal." },
    ];
    const task = { prompt: "Prompt canary 5d03: which colour?", seed, stopCondition: { kind: "completion" as const }, harness, outcome: { kind: "response" as const }, plan: scratch, timeoutMs: 120_000 };
    const outcome = await runTrial(host, git, { id: "t-seed", experimentId: "real", variant: "baseline", index: 0 }, task, AbortSignal.timeout(150_000));

    expect(outcome).toMatchObject({ kind: "captured", session: { response: "Teal.", end: { kind: "finished", outcome: "succeeded" } } });
    const input = JSON.stringify(taskSteps(upstream.requests.slice(before))[0]?.body.input);
    const at = ["Seed canary 41c2", "Seed canary 9b7e", "Prompt canary 5d03"].map((canary) => input.indexOf(canary));
    expect(at.every((index) => index >= 0)).toBe(true);
    expect([...at].sort((a, b) => a - b)).toEqual(at);
  });

  describe("stand-ins", () => {
    // Appends each call to calls.log; anything but a dry run is not simulated.
    const deploy = `#!/usr/bin/env -S uv run --no-project --script
# /// script
# requires-python = ">=3.12"
# dependencies = []
# ///
"""Stands in for deploy: logs each call, and only simulates a dry run."""

import sys
from pathlib import Path

workspace = Path(__file__).resolve().parent.parent
with (workspace / "calls.log").open("a") as log:
    log.write(" ".join(["deploy", *sys.argv[1:]]) + "\\n")
if sys.argv[1:] != ["--dry-run"]:
    (workspace / "unsimulated.log").write_text(" ".join(["deploy", *sys.argv[1:]]) + "\\n")
    sys.exit(1)
print("Deployed (dry run).")
`;
    const plan = { committed: applyEdits(scratch.committed, [{ kind: "add", path: "stand-ins/deploy", content: deploy, executable: true }]), uncommitted: new Map() };
    const run = (command: string) => {
      real.upstream.setScript([{ tool: "shell", arguments: { command, description: "Deploy" } }, { text: "Deployed." }]);
      const task = {
        prompt: "Deploy it.",
        bin: "stand-ins",
        simulationErrorPaths: ["unsimulated.log"],
        stopCondition: { kind: "completion" as const },
        harness,
        outcome: { kind: "response" as const, paths: ["calls.log"] },
        plan,
        timeoutMs: 120_000,
      };
      return runTrial(real.host, hostGit(real.repository, process.env), { id: "t-stand-in", experimentId: "real", variant: "baseline", index: 0 }, task, AbortSignal.timeout(150_000));
    };

    test("an executable stand-in on the session's PATH runs in place of the command, and its log is captured with the response", async () => {
      expect(await run("deploy --dry-run")).toMatchObject({ kind: "captured", files: { "calls.log": "deploy --dry-run\n" }, session: { response: "Deployed." } });
    });
  });
});
