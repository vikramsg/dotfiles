/**
 * Opt-in checks of the real sandbox and embedded OpenCode, against a fake model endpoint so no paid model is called.
 * They build fixtures from this repository's history, so they need its full git objects.
 */
import { mkdir, mkdtemp, readFile, writeFile } from "node:fs/promises";
import { homedir } from "node:os";
import { join, resolve } from "node:path";
import { pathToFileURL } from "node:url";
import { afterAll, beforeAll, describe, expect, test } from "vitest";
import { z } from "zod";
import { applyEdits, copyUpstreams, fetchUpstreams, hostGit, planFixture, readTree } from "../../src/fixture.ts";
import { runTrial } from "../../src/execution.ts";
import type { ContextChange, FixtureSource, Trial } from "../../src/models.ts";
import { sessionPolicy } from "../../src/sandbox.ts";
import { fakeRealKey, harness, startRealHost } from "./host.ts";
import type { UpstreamRequest } from "./fake-upstream.ts";

let real: Awaited<ReturnType<typeof startRealHost>>;
beforeAll(async () => {
  real = await startRealHost();
});
afterAll(async () => {
  await real?.[Symbol.asyncDispose]();
});

describe("sandbox isolation", () => {
  test("a sandboxed process reads only its own session and runtime, and reaches only the model's host, through the proxy", async () => {
    const { host, allowedHosts, packageRoot } = real;
    const root = await mkdtemp(join(host.sessionsRoot, "session-"));
    const sibling = await mkdtemp(join(host.sessionsRoot, "session-"));
    await writeFile(join(sibling, "canary"), "sibling");
    const environment = { root, workspace: join(root, "workspace"), home: join(root, "home"), state: join(root, "state") };
    for (const dir of [environment.workspace, environment.home, environment.state]) {
      await mkdir(dir);
    }
    await writeFile(join(environment.workspace, "own"), "own");
    const policy = sessionPolicy(environment, host.runtime, allowedHosts, false);
    const probe = join(packageRoot, "tests/real/probe.ts");
    const reads = {
      own: join(environment.workspace, "own"),
      sibling: join(sibling, "canary"),
      source: join(packageRoot, "src/execution.ts"),
      example: join(packageRoot, "tests/real/session.test.ts"),
      userConfig: join(homedir(), ".config/opencode/opencode.json"),
      repository: resolve(packageRoot, "../README.md"),
    };
    const writes = { workspace: join(environment.workspace, "new"), package: join(packageRoot, "probe-write") };
    const run = await host.sandbox.run(
      { ...policy, allowRead: [...policy.allowRead, probe] },
      [host.runtime.node, probe, join(environment.state, "probe.json"), real.upstream.url.href],
      { HOME: environment.home, PROBE_PATHS: JSON.stringify(reads), PROBE_WRITES: JSON.stringify(writes) },
      AbortSignal.timeout(60_000),
    );
    expect(run.exitCode).toBe(0);
    const result = JSON.parse(await readFile(join(environment.state, "probe.json"), "utf8"));
    expect(result.reads).toEqual({ own: true, sibling: false, source: false, example: false, userConfig: false, repository: false });
    expect(result.writes).toEqual({ workspace: false, package: false });
    expect(result.modelHost).toBe("reached");
    expect(result.otherHost).toBe("blocked");
    expect(result.directLoopback).toBe("blocked");
  });
});

/** The model's task steps among `requests`, leaving out title requests. */
const taskSteps = (requests: ReadonlyArray<UpstreamRequest>) => requests.filter((request) => !JSON.stringify(request.body.input).includes("You name conversations"));

describe("trial", () => {
  const fixture: FixtureSource = {
    baseCommit: "bd2b9e147bffd1e4f5bc168552c4ab53a57e6bef",
    changeCommit: "4ada92dd3e227076e40f27eeef3a737d8ffb240a",
    exclude: [".agents/plans", "docs/agents"],
    baseEdits: [],
  };
  const withheld = ["rex/README.md", "bin/mux_split/README.md"];
  const canary = "Context canary 7f3a: write for the reader.";
  const contextChange: ContextChange = {
    description: "test paragraph",
    edits: [{ kind: "modify", path: "AGENTS.md", find: "## Config\n", replace: `${canary}\n\n## Config\n` }],
  };

  test("an embedded session loads the fixture's context, sees the change as uncommitted and edits the workspace", async () => {
    const { host, upstream, packageRoot } = real;
    const git = hostGit(resolve(packageRoot, ".."));
    const [base, change] = await Promise.all([readTree(git, fixture.baseCommit), readTree(git, fixture.changeCommit)]);
    for (const variant of ["candidate", "baseline"] as const) {
      upstream.setScript([
        { tool: "shell", arguments: { command: "git status --porcelain", description: "Show changes" } },
        { patch: "*** Begin Patch\n*** Delete File: rex/README.md\n*** Add File: rex/README.md\n+Fake edit\n*** End Patch\n" },
        { text: "Updated the docs." },
      ]);
      const before = upstream.requests.length;
      const trial: Trial = { id: `t-${variant}`, experimentId: "real", variant, index: 0 };
      const plan = planFixture(fixture, { contextChange: variant === "candidate" ? contextChange : null, withheld }, base, change);
      const task = { prompt: "Update the documentation for these changes.", stopCondition: { kind: "completion" as const }, harness, outcome: { kind: "files" as const, paths: ["rex/README.md"] }, plan, timeoutMs: 120_000 };
      const outcome = await runTrial(host, git, trial, task, AbortSignal.timeout(150_000));
      const requests = upstream.requests.slice(before);

      expect(outcome).toMatchObject({ kind: "captured", files: { "rex/README.md": "Fake edit\n" } });
      const steps = requests.filter((request) => !JSON.stringify(request.body.input).includes("You name conversations"));
      const first = JSON.stringify(steps[0]?.body.input);
      expect(first.includes(canary)).toBe(variant === "candidate");
      expect(first).toContain("Load the `writing` skill");
      expect(first).not.toContain("## OpenCode hygiene");
      const input = z.array(z.looseObject({ type: z.string(), output: z.string().optional() })).parse(steps[1]?.body.input ?? []);
      const status = input.find((item) => item.type === "function_call_output")?.output ?? "";
      expect(status).toContain("rex/mux_split.lua");
      expect(status).not.toContain("AGENTS.md");
      expect(requests.every((request) => request.headers["api-key"] === fakeRealKey && !request.headers.authorization)).toBe(true);
    }
  });

  test("a session's tools read a pinned upstream repository without a prompt, cannot write it and see no later commit", async () => {
    const { host, upstream } = real;
    // A scratch repository with three commits. Only the first two are pinned, so the third must not reach the session.
    const source = await mkdtemp(join(host.sessionsRoot, "source-"));
    const git = hostGit(source);
    const commit = ["-c", "user.name=T", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false", "commit", "--quiet", "--all", "--message"];
    await git(["init", "--quiet", "--initial-branch=main", "--template="]);
    const commits: Array<string> = [];
    for (const [message, content] of [["one", "first\n"], ["two", "first\nsecond\n"], ["three", "first\nsecond\nthird\n"]] as const) {
      await writeFile(join(source, "file.txt"), content);
      await git(["add", "file.txt"]);
      await git([...commit, message]);
      commits.push((await git(["rev-parse", "HEAD"])).toString().trim());
    }
    const [one = "", two = "", three = ""] = commits;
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
    const last = upstream.requests.slice(before).filter((request) => !JSON.stringify(request.body.input).includes("You name conversations")).at(-1);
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
    expect(write).toMatch(/not permitted|denied/i);
    expect(head).toContain(two);
  });

  const scratch = { committed: new Map([["README.md", { content: Buffer.from("Fixture\n"), executable: false }]]), uncommitted: new Map() };

  test("a session continues its seeded conversation: the model sees the seed turns, in order, before the prompt", async () => {
    const { host, upstream, packageRoot } = real;
    const git = hostGit(resolve(packageRoot, ".."));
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
      return runTrial(real.host, hostGit(resolve(real.packageRoot, "..")), { id: "t-stand-in", experimentId: "real", variant: "baseline", index: 0 }, task, AbortSignal.timeout(150_000));
    };

    test("an executable stand-in on the session's PATH runs in place of the command, and its log is captured with the response", async () => {
      expect(await run("deploy --dry-run")).toMatchObject({ kind: "captured", files: { "calls.log": "deploy --dry-run\n" }, session: { response: "Deployed." } });
    });

    test("a command the stand-in does not simulate makes the trial an error", async () => {
      const outcome = await run("deploy --force");
      expect(outcome.kind === "error" && outcome.error.includes("deploy --force")).toBe(true);
    });
  });
});
