import { chmod, mkdir, mkdtemp, readdir, rm, symlink, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterEach, beforeEach, describe, expect, test } from "vitest";
import { captureFiles, runSession } from "../src/environment.ts";
import { Secret } from "../src/credentials.ts";
import type { SessionHost, SessionJob, SessionLaunch } from "../src/environment.ts";
import { runTrial } from "../src/execution.ts";
import type { SandboxPolicy, SessionReport } from "../src/models.ts";
import type { Sandbox, SandboxRun } from "../src/sandbox.ts";
import { SessionRequest } from "../src/models.ts";
import { prepareSessionLaunch } from "../src/provider-auth.ts";

let dir: string;
beforeEach(async () => {
  dir = await mkdtemp(join(tmpdir(), "evals-trial-"));
});
afterEach(async () => {
  await rm(dir, { recursive: true, force: true });
});

describe("captureFiles", () => {
  test("reads files, reports deleted ones as null and refuses symlinks on the path", async () => {
    await mkdir(join(dir, "docs"));
    await writeFile(join(dir, "docs", "a.md"), "A");
    await symlink("/etc/hosts", join(dir, "link.md"));
    await symlink(join(dir, "docs"), join(dir, "linked"));
    expect(await captureFiles(dir, ["docs/a.md", "docs/gone.md"])).toEqual({ "docs/a.md": "A", "docs/gone.md": null });
    await expect(captureFiles(dir, ["link.md"])).rejects.toThrow(/not a regular file/);
    await expect(captureFiles(dir, ["linked/a.md"])).rejects.toThrow(/not a regular file/);
  });

  test("fails on a file it cannot look up, instead of reporting it deleted", async () => {
    await mkdir(join(dir, "locked"));
    await writeFile(join(dir, "locked", "a.md"), "A");
    await chmod(join(dir, "locked"), 0o000);
    try {
      await expect(captureFiles(dir, ["locked/a.md"])).rejects.toMatchObject({ code: "EACCES" });
    } finally {
      await chmod(join(dir, "locked"), 0o755);
    }
  });
});

const azureModel = { upstream: "https://azure.example/openai/v1", providerID: "azure", id: "model", variant: "high", providerSettings: { transport: "http" }, modelSettings: { reasoningSummary: "auto" } } as const;
const azure = await prepareSessionLaunch(azureModel, async () => Secret.parse("azure-key"));
const report: SessionReport = {
  response: "done",
  end: { kind: "finished", outcome: "succeeded" },
  models: [{ providerID: "azure", id: "model", variant: "high" }],
  filesRead: [],
  costUSD: 0.25,
  tokens: { input: 1, output: 1, reasoning: 0 },
};

/**
 * A sandbox that runs the session in-process: `behave` sees the request and returns the exit result. Every policy and
 * `PATH` prefix the sandbox is given is recorded.
 */
function fakeHost(behave: (request: SessionRequest) => Promise<SandboxRun>, launch: SessionLaunch = azure) {
  const runs: Array<{ policy: SandboxPolicy; argv: ReadonlyArray<string>; env: Record<string, string>; pathPrefix: ReadonlyArray<string> }> = [];
  const sandbox: Sandbox = {
    async run(policy, argv, env, _signal, pathPrefix = []) {
      runs.push({ policy, argv, env, pathPrefix });
      const { readFile } = await import("node:fs/promises");
      return behave(SessionRequest.parse(JSON.parse(await readFile(argv.at(-1)!, "utf8"))));
    },
    async [Symbol.asyncDispose]() {},
  };
  const host: SessionHost = { launch, maxStepsPerSession: 200, sandbox, runtime: { node: "/node", entrypoint: "/install/evals/dist/cli.js", dependencies: ["/install/node_modules"], repository: "/repo", runs: "/artifacts" }, sessionsRoot: dir };
  return { host, runs };
}

const succeeds = async (request: SessionRequest) => {
  await writeFile(join(request.state, "report.json"), JSON.stringify(report));
  return { exitCode: 0, stderr: "" };
};

const job = (prepare: SessionJob["prepare"] = async () => {}): SessionJob => ({
  agent: "build",
  permissions: [],
  seed: [],
  prompt: "Do it",
  stopCondition: { kind: "completion" },
  prepare,
  timeoutMs: 10_000,
  signal: new AbortController().signal,
});

describe("runSession", () => {
  test("captures before removing its directories", async () => {
    const { host } = fakeHost(async (request) => {
      await writeFile(join(request.workspace, "out.md"), "written");
      await writeFile(join(request.state, "report.json"), JSON.stringify(report));
      return { exitCode: 0, stderr: "" };
    });
    let sentConfig: unknown;
    const captured = await runSession(host, job(), async (workspace, session) => {
      sentConfig = session;
      return captureFiles(workspace, ["out.md"]);
    });
    expect(captured).toEqual({ "out.md": "written" });
    expect(sentConfig).toEqual(report);
    expect(await readdir(dir)).toEqual([]);
  });

  test("rejects and still cleans up when the runner fails or the session does not succeed", async () => {
    for (const behave of [
      async () => ({ exitCode: 1, stderr: "boom" }),
      async (request: SessionRequest) => {
        await writeFile(join(request.state, "report.json"), JSON.stringify({ ...report, end: { kind: "finished", outcome: "failed" } }));
        return { exitCode: 0, stderr: "" };
      },
    ]) {
      const { host } = fakeHost(behave);
      await expect(runSession(host, job(), async () => "captured")).rejects.toThrow();
      expect(await readdir(dir)).toEqual([]);
    }
  });

  test("captures a session the runner stopped for its stop file", async () => {
    const stopped: SessionReport = { ...report, end: { kind: "stopped", path: "sent.md" } };
    const { host } = fakeHost(async (request) => {
      await writeFile(join(request.state, "report.json"), JSON.stringify(stopped));
      return { exitCode: 0, stderr: "" };
    });
    expect(await runSession(host, { ...job(), stopCondition: { kind: "file-created", path: "sent.md" } }, async (_workspace, session) => session.end)).toEqual(stopped.end);
  });

  test("an Azure session gets the model's endpoint and key in its config, the agent's step cap, and reaches only the model's host", async () => {
    let sent: SessionRequest | undefined;
    const { host, runs } = fakeHost(async (request) => ((sent = request), succeeds(request)));
    await runSession(host, job(), async () => null);
    expect(sent?.launch.config).toEqual({
      model: "azure/model",
      share: "disabled",
      agents: { build: { steps: 200 } },
      providers: { azure: { settings: { transport: "http", baseURL: "https://azure.example/openai/v1", apiKey: "azure-key" }, models: { model: { settings: { reasoningSummary: "auto" } } } } },
    });
    expect(sent?.launch.kind).toBe("configured");
    expect(runs.map((run) => run.policy.allowedHosts)).toEqual([["azure.example"]]);
    expect(runs[0]?.argv).toEqual(["/node", host.runtime.entrypoint, "internal", "session-runner", join(sent!.state, "request.json")]);
    expect(JSON.stringify([runs[0]?.argv, runs[0]?.env])).not.toContain("azure-key");
  });

  test("a claude-agent session gets its subscription token and Claude Code, no provider settings, and reaches only Anthropic's API", async () => {
    let sent: SessionRequest | undefined;
    const claude = await prepareSessionLaunch({ providerID: "claude-agent", id: "opus", variant: "low" }, async () => Secret.parse("oauth-token"), async () => "/install/claude");
    const { host, runs } = fakeHost(async (request) => ((sent = request), succeeds(request)), claude);
    await runSession(host, job(), async () => null);
    expect(sent?.launch).toEqual({
      kind: "subscription", model: { providerID: "claude-agent", id: "opus", variant: "low" },
      config: { model: "claude-agent/opus", share: "disabled", agents: { build: { steps: 200 } } },
      token: "oauth-token", executable: "/install/claude",
    });
    expect(runs.map((run) => run.policy.allowedHosts)).toEqual([["api.anthropic.com"]]);
    expect(runs[0]?.policy.allowRead).toContain("/install/claude");
    expect(JSON.stringify([runs[0]?.argv, runs[0]?.env])).not.toContain("oauth-token");
  });

  test("puts a job's bin directory first on the session's PATH", async () => {
    const { host, runs } = fakeHost(succeeds);
    await runSession(host, { ...job(), bin: "tools/bin" }, async () => null);
    await runSession(host, job(), async () => null);
    expect(runs.map((run) => run.pathPrefix.map((path) => path.endsWith("/workspace/tools/bin")))).toEqual([[true], []]);
  });

  test("fills an upstream directory beside the workspace before the session starts, and lets the session read it, only for a job that has one", async () => {
    const seen: Array<Array<string> | null> = [];
    const { host, runs } = fakeHost(async (request) => {
      seen.push(await readdir(join(request.workspace, "..", "upstream")).catch(() => null));
      await writeFile(join(request.state, "report.json"), JSON.stringify(report));
      return { exitCode: 0, stderr: "" };
    });
    await runSession(host, { ...job(), upstream: (directory) => writeFile(join(directory, "repo"), "") }, async () => null);
    await runSession(host, job(), async () => null);
    expect(seen).toEqual([["repo"], null]);
    expect(runs.map((run) => run.policy.allowRead.some((path) => path.endsWith("/upstream")))).toEqual([true, false]);
  });
});

const git = async () => Buffer.from("");

/** A host whose session writes `files` into its workspace and succeeds. */
const writing = (files: Record<string, string>) =>
  fakeHost(async (request) => {
    for (const [path, content] of Object.entries(files)) {
      await mkdir(join(request.workspace, path, ".."), { recursive: true });
      await writeFile(join(request.workspace, path), content);
    }
    return succeeds(request);
  }).host;

describe("runTrial", () => {
  const plan = { committed: new Map(), uncommitted: new Map() };
  const task = {
    prompt: "Deploy it.",
    stopCondition: { kind: "completion" as const },
    harness: { agent: "build", permissions: [] },
    plan,
    timeoutMs: 10_000,
  };
  const trial = { id: "t", experimentId: "demo", variant: "baseline", index: 0 };

  test("captures a response outcome's files with the session", async () => {
    const outcome = await runTrial(writing({ "calls.log": "deploy --dry-run\n" }), git, trial, { ...task, outcome: { kind: "response", paths: ["calls.log"] }, simulationErrorPaths: ["unsimulated.log"] }, new AbortController().signal);
    expect(outcome).toMatchObject({ kind: "captured", files: { "calls.log": "deploy --dry-run\n" }, session: { response: "done" } });
  });

  test("a stand-in's simulation error makes the trial an error, not a captured outcome, that keeps the session's cost", async () => {
    const outcome = await runTrial(writing({ "unsimulated.log": "kubectl delete pod\n" }), git, trial, { ...task, outcome: { kind: "response" }, simulationErrorPaths: ["unsimulated.log"] }, new AbortController().signal);
    expect(outcome).toMatchObject({ kind: "error", costUSD: 0.25 });
    expect(outcome.kind === "error" && outcome.error.includes("kubectl delete pod")).toBe(true);
  });

  test("an outcome that holds the session's credential is an error that does not quote it", async () => {
    const outcome = await runTrial(writing({ "env.txt": "AZURE_KEY=azure-key\n" }), git, trial, { ...task, outcome: { kind: "files", paths: ["env.txt"] } }, new AbortController().signal);
    expect(outcome).toMatchObject({ kind: "error", costUSD: 0.25 });
    expect(JSON.stringify(outcome)).not.toContain("azure-key");
  });

  test("discards a captured value containing a credential that JSON would escape", async () => {
    const key = String.raw`key"with\bytes`;
    const launch = await prepareSessionLaunch(azureModel, async () => Secret.parse(key));
    const { host } = fakeHost(async (request) => {
      await writeFile(join(request.workspace, "out.md"), key);
      return succeeds(request);
    }, launch);
    const outcome = await runTrial(host, git, trial, { ...task, outcome: { kind: "files", paths: ["out.md"] } }, new AbortController().signal);
    expect(outcome).toEqual({ kind: "error", trialId: trial.id, costUSD: 0.25, error: "the outcome holds the session's credential" });
  });

  test("a failed session whose error holds the session's credential is an error that does not quote it", async () => {
    for (const behave of [
      async () => ({ exitCode: 1, stderr: "request failed with api-key azure-key" }),
      async (request: SessionRequest) => {
        // JSON.parse quotes the start of text that is not JSON in its error.
        await writeFile(join(request.state, "report.json"), "azure-key");
        return { exitCode: 0, stderr: "" };
      },
    ]) {
      const outcome = await runTrial(fakeHost(behave).host, git, trial, { ...task, outcome: { kind: "response" } }, new AbortController().signal);
      expect(outcome).toMatchObject({ kind: "error", error: "the session's error holds the session's credential" });
      expect(JSON.stringify(outcome)).not.toContain("azure-key");
    }
  });

  test("a simulation error file that holds the session's credential is a credential error that does not quote it", async () => {
    const outcome = await runTrial(writing({ "unsimulated.log": "curl -H 'api-key: azure-key'\n" }), git, trial, { ...task, outcome: { kind: "response" }, simulationErrorPaths: ["unsimulated.log"] }, new AbortController().signal);
    expect(outcome).toMatchObject({ kind: "error", error: "the outcome holds the session's credential", costUSD: 0.25 });
    expect(JSON.stringify(outcome)).not.toContain("azure-key");
  });
});
