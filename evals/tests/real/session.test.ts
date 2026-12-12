/**
 * Opt-in checks of the real sandbox and embedded OpenCode, against a fake model endpoint so no paid model is called.
 * They build fixtures from this repository's history, so they need its full git objects.
 */
import { mkdir, mkdtemp, readFile, writeFile } from "node:fs/promises";
import { homedir } from "node:os";
import { join, resolve } from "node:path";
import { afterAll, beforeAll, describe, expect, test } from "vitest";
import { z } from "zod";
import { hostGit, planFixture, readTree } from "../../src/fixture.ts";
import { runTrial } from "../../src/execution.ts";
import type { ContextChange, FixtureSource, Trial } from "../../src/models.ts";
import { sessionPolicy } from "../../src/sandbox.ts";
import { fakeRealKey, harness, startRealHost } from "./host.ts";

let real: Awaited<ReturnType<typeof startRealHost>>;
beforeAll(async () => {
  real = await startRealHost();
});
afterAll(async () => {
  await real?.[Symbol.asyncDispose]();
});

describe("sandbox isolation", () => {
  test("a sandboxed process reads only its own session and runtime, and reaches only the relay", async () => {
    const { host, packageRoot } = real;
    const root = await mkdtemp(join(host.sessionsRoot, "session-"));
    const sibling = await mkdtemp(join(host.sessionsRoot, "session-"));
    await writeFile(join(sibling, "canary"), "sibling");
    const environment = { root, workspace: join(root, "workspace"), home: join(root, "home"), state: join(root, "state") };
    for (const dir of [environment.workspace, environment.home, environment.state]) {
      await mkdir(dir);
    }
    await writeFile(join(environment.workspace, "own"), "own");
    const policy = sessionPolicy(environment, host.runtime, host.allowedHosts, false);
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
      [host.runtime.node, probe, join(environment.state, "probe.json"), host.relay.url],
      { HOME: environment.home, PROBE_PATHS: JSON.stringify(reads), PROBE_WRITES: JSON.stringify(writes) },
      AbortSignal.timeout(60_000),
    );
    expect(run.exitCode).toBe(0);
    const result = JSON.parse(await readFile(join(environment.state, "probe.json"), "utf8"));
    expect(result.reads).toEqual({ own: true, sibling: false, source: false, example: false, userConfig: false, repository: false });
    expect(result.writes).toEqual({ workspace: false, package: false });
    expect(result.relayStatus).toBe(401);
    expect(result.otherHost).toBe("blocked");
    expect(result.directLoopback).toBe("blocked");
    expect(result.envHasKey).toBe(false);
  });
});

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
});
