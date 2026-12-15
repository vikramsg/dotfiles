import { createHash } from "node:crypto";
import { mkdir, mkdtemp, readdir, readFile, rm, symlink, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { afterEach, beforeEach, describe, expect, test } from "vitest";
import { captureFiles, runSession } from "../src/environment.ts";
import type { SessionHost, SessionJob, SessionModel } from "../src/environment.ts";
import type { MessagesGrant } from "../src/messages.ts";
import type { ClaudeAgentModel, Model, SessionReport } from "../src/models.ts";
import type { MessagesRecord } from "../src/relay.ts";
import type { Sandbox, SandboxRun } from "../src/sandbox.ts";
import { SessionRequest } from "../src/models.ts";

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
});

const model: Model = {
  upstream: "https://elsewhere.example/openai/v1",
  providerID: "azure",
  id: "model",
  variant: "high",
  providerSettings: {},
  modelSettings: {},
  price: { inputUSDPerMillion: 2, outputUSDPerMillion: 10 },
};
const report: SessionReport = {
  response: "done",
  end: { kind: "finished", outcome: "succeeded" },
  models: [{ providerID: "azure", id: "model", variant: "high" }],
  agents: ["build"],
  filesRead: [],
  costUSD: 0,
  tokens: { input: 1, output: 1, reasoning: 0 },
};

/** A sandbox that runs the session in-process: `behave` sees the request and returns the exit result. */
function fakeHost(behave: (request: SessionRequest) => Promise<SandboxRun>, session: SessionModel = { kind: "responses", model }, seen?: MessagesRecord) {
  const tokens = { issued: [] as Array<string>, revoked: [] as Array<string>, grants: [] as Array<MessagesGrant> };
  const sandbox: Sandbox = {
    async run(_policy, argv) {
      const { readFile } = await import("node:fs/promises");
      return behave(SessionRequest.parse(JSON.parse(await readFile(argv.at(-1)!, "utf8"))));
    },
    async [Symbol.asyncDispose]() {},
  };
  const host: SessionHost = {
    session,
    sandbox,
    relay: {
      url: "http://127.0.0.1:1/v1",
      messagesURL: "http://127.0.0.1:1",
      issueToken: () => (tokens.issued.push(`t${tokens.issued.length}`), tokens.issued.at(-1)!),
      issueMessagesToken: (grant) => (tokens.grants.push(grant), tokens.issued.push(`m${tokens.issued.length}`), tokens.issued.at(-1)!),
      messagesRecord: () => seen,
      revokeToken: (token) => void tokens.revoked.push(token),
    },
    allowedHosts: ["127.0.0.1:1"],
    runtime: { node: "/node", packageRoot: "/evals" },
    sessionsRoot: dir,
  };
  return { host, tokens };
}

const job = (prepare: SessionJob["prepare"] = async () => {}): SessionJob => ({
  agent: "build",
  permissions: [],
  prompt: "Do it",
  stopCondition: { kind: "completion" },
  writableWorkspace: true,
  prepare,
  timeoutMs: 10_000,
  signal: new AbortController().signal,
});

describe("runSession", () => {
  test("gives the session only a synthetic token and captures before removing its directories", async () => {
    const { host, tokens } = fakeHost(async (request) => {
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
    expect(tokens.revoked).toEqual(tokens.issued);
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
      const { host, tokens } = fakeHost(behave);
      await expect(runSession(host, job(), async () => "captured")).rejects.toThrow();
      expect(tokens.revoked).toEqual(tokens.issued);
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

  test("sends the relay URL and token to the session in place of any provider endpoint or key", async () => {
    let sent: SessionRequest | undefined;
    const { host, tokens } = fakeHost(
      async (request) => {
        sent = request;
        await writeFile(join(request.state, "report.json"), JSON.stringify(report));
        return { exitCode: 0, stderr: "" };
      },
      { kind: "responses", model: { ...model, providerSettings: { baseURL: "https://elsewhere", apiKey: "k" } } },
    );
    await runSession(host, job(), async () => null);
    expect(sent?.config.providers).toEqual({
      azure: { settings: { baseURL: "http://127.0.0.1:1/v1", apiKey: tokens.issued[0] }, models: { model: { settings: {} } } },
    });
    expect(JSON.stringify(sent)).not.toContain("elsewhere");
  });

  test("fills an upstream directory beside the workspace before the session starts, only for a job that has one", async () => {
    const seen: Array<Array<string> | null> = [];
    const { host } = fakeHost(async (request) => {
      seen.push(await readdir(join(request.workspace, "..", "upstream")).catch(() => null));
      await writeFile(join(request.state, "report.json"), JSON.stringify(report));
      return { exitCode: 0, stderr: "" };
    });
    await runSession(host, { ...job(), upstream: (directory) => writeFile(join(directory, "repo"), "") }, async () => null);
    await runSession(host, job(), async () => null);
    expect(seen).toEqual([["repo"], null]);
  });
});

const record = (violations: Array<string> = []): MessagesRecord => ({
  violations,
  record: {
    agentSteps: [{ thinking: { type: "adaptive" }, effort: "high", thinkingBlocks: 1 }],
    auxiliaryRequests: 1,
    usage: [
      { model: "claude-opus-5-5", input: 1_000_000, output: 0, cacheWrite: 0, cacheRead: 1_000_000 },
      { model: "claude-haiku-5-5", input: 0, output: 1_000_000, cacheWrite: 0, cacheRead: 0 },
    ],
  },
});

const unrendered = () => {
  throw new Error("the replay names SKILL.md, which the fixture does not have");
};

describe("runSession on a Claude Agent model", () => {
  const claude: ClaudeAgentModel = {
    providerID: "claude-agent",
    id: "opus",
    variant: "high",
    servedModel: "claude-opus-5-5",
    claudeCode: { executable: "node_modules/claude", version: "2.1.306" },
    upstream: "https://api.anthropic.example",
    prices: {
      "claude-opus-5-5": { inputUSDPerMillion: 5, outputUSDPerMillion: 25, cacheWriteUSDPerMillion: 6, cacheReadUSDPerMillion: 1 },
      "claude-haiku-5-5": { inputUSDPerMillion: 1, outputUSDPerMillion: 5, cacheWriteUSDPerMillion: 1, cacheReadUSDPerMillion: 0 },
    },
  };
  const session: SessionModel = { kind: "claude-agent", model: claude, executable: "/evals/node_modules/claude" };
  const onClaude: SessionReport = { ...report, models: [{ providerID: "claude-agent", id: "opus", variant: "high" }] };
  const history = [{ role: "user" as const, content: [{ type: "text" as const, text: "Earlier." }] }];

  test("starts Claude Code against the relay with the replay in the grant and prices the relay's usage", async () => {
    let sent: { request: SessionRequest; env: Record<string, string> } | undefined;
    const { host, tokens } = fakeHost(async (request) => {
      await writeFile(join(request.state, "report.json"), JSON.stringify(onClaude));
      return { exitCode: 0, stderr: "" };
    }, session, record());
    const run = host.sandbox.run.bind(host.sandbox);
    host.sandbox.run = async (policy, argv, env, signal) => {
      sent = { request: SessionRequest.parse(JSON.parse(await (await import("node:fs/promises")).readFile(argv.at(-1)!, "utf8"))), env };
      return run(policy, argv, env, signal);
    };
    const captured = await runSession(host, { ...job(), replay: () => history }, async (_workspace, report, relay) => ({ costUSD: report.costUSD, relay }));

    expect(captured).toEqual({ costUSD: 5 + 1 + 5, relay: { ...record().record, replaySha256: createHash("sha256").update(JSON.stringify(history)).digest("hex") } });
    expect(tokens.grants).toEqual([
      { servedModel: "claude-opus-5-5", effort: "high", claudeCodeVersion: "2.1.306", auxiliaryModels: ["claude-opus-5-5", "claude-haiku-5-5"], replay: { trigger: "Do it", history } },
    ]);
    expect(sent?.request).toMatchObject({
      config: { compaction: { auto: false }, providers: { "claude-agent": { settings: { baseURL: "http://127.0.0.1:1", apiKey: tokens.issued[0] } } } },
      model: { providerID: "claude-agent", id: "opus", variant: "high" },
      connect: { integrationID: "claude-agent", methodID: "claude-login" },
    });
    expect(sent?.env).toMatchObject({ OPENCODE_CLAUDE_PATH: "/evals/node_modules/claude" });
  });

  test("does not score a session the relay refused or flagged, or one that ran on another model or agent", async () => {
    const cases: Array<[SessionReport, MessagesRecord, RegExp]> = [
      [onClaude, record(["the replay prefix is truncated"]), /prefix is truncated/],
      [onClaude, { ...record(), record: { ...record().record, agentSteps: [] } }, /no agent step/],
      [{ ...onClaude, models: [{ providerID: "claude-agent", id: "sonnet", variant: "high" }] }, record(), /claude-agent\/sonnet#high/],
      [{ ...onClaude, agents: ["plan"] }, record(), /agent plan/],
    ];
    for (const [sessionReport, seen, reason] of cases) {
      const { host } = fakeHost(async (request) => {
        await writeFile(join(request.state, "report.json"), JSON.stringify(sessionReport));
        return { exitCode: 0, stderr: "" };
      }, session, seen);
      await expect(runSession(host, job(), async () => null)).rejects.toThrow(reason);
    }
  });

  test("does not capture a session that left a simulation error file, and keeps the file for diagnosis outside the session", async () => {
    const secret = '{"argv":["gh","pr","merge"],"token":"private-value"}\n';
    const { host } = fakeHost(async (request) => {
      await mkdir(join(request.workspace, ".git", "evals"), { recursive: true });
      await writeFile(join(request.workspace, ".git", "evals", "unanswered.jsonl"), secret);
      await writeFile(join(request.state, "report.json"), JSON.stringify(onClaude));
      return { exitCode: 0, stderr: "" };
    }, session, record());
    const diagnostics = join(await mkdtemp(join(tmpdir(), "evals-diagnostics-")), "trial-0");
    const failure = runSession(host, { ...job(), simulationErrorPaths: [".git/evals/unanswered.jsonl"], diagnostics }, async () => "captured");

    await expect(failure).rejects.toThrow(/simulation failed: .*unanswered\.jsonl/);
    await expect(failure).rejects.not.toThrow(/private-value/);
    expect(await readFile(join(diagnostics, ".git", "evals", "unanswered.jsonl"), "utf8")).toBe(secret);
    expect(await readdir(dir)).toEqual([]);
    await rm(dirname(diagnostics), { recursive: true });
  });

  test("keeps a simulation error file when the session runner fails, and still reports the runner's failure", async () => {
    const { host } = fakeHost(async (request) => {
      await mkdir(join(request.workspace, ".git", "evals"), { recursive: true });
      await writeFile(join(request.workspace, ".git", "evals", "unanswered.jsonl"), "{}\n");
      return { exitCode: null, stderr: "timed out" };
    }, session, record());
    const diagnostics = join(await mkdtemp(join(tmpdir(), "evals-diagnostics-")), "trial-0");

    await expect(runSession(host, { ...job(), simulationErrorPaths: [".git/evals/unanswered.jsonl"], diagnostics }, async () => "captured")).rejects.toThrow(/runner exited/);
    expect(await readFile(join(diagnostics, ".git", "evals", "unanswered.jsonl"), "utf8")).toBe("{}\n");
    expect(await readdir(dir)).toEqual([]);
    await rm(dirname(diagnostics), { recursive: true });
  });

  test("keeps each simulation error file on its own, refusing only one reached through a link", async () => {
    const outside = join(await mkdtemp(join(tmpdir(), "evals-outside-")), "secret.jsonl");
    await writeFile(outside, "host secret\n");
    const { host } = fakeHost(async (request) => {
      await mkdir(join(request.workspace, ".git", "evals"), { recursive: true });
      await writeFile(join(request.workspace, ".git", "evals", "unanswered.jsonl"), "{}\n");
      await symlink(outside, join(request.workspace, ".git", "evals", "linked.jsonl"));
      return { exitCode: null, stderr: "timed out" };
    }, session, record());
    const diagnostics = join(await mkdtemp(join(tmpdir(), "evals-diagnostics-")), "trial-0");
    const paths = [".git/evals/unanswered.jsonl", ".git/evals/linked.jsonl"];

    await expect(runSession(host, { ...job(), simulationErrorPaths: paths, diagnostics }, async () => "captured")).rejects.toThrow(/runner exited/);
    expect(await readdir(join(diagnostics, ".git", "evals"))).toEqual(["unanswered.jsonl"]);
    await rm(dirname(outside), { recursive: true });
    await rm(dirname(diagnostics), { recursive: true });
  });

  test("keeps no simulation error file reached through a link", async () => {
    const outside = join(await mkdtemp(join(tmpdir(), "evals-outside-")), "secret.jsonl");
    await writeFile(outside, "host secret\n");
    const { host } = fakeHost(async (request) => {
      await mkdir(join(request.workspace, ".git"), { recursive: true });
      await symlink(dirname(outside), join(request.workspace, ".git", "evals"));
      await writeFile(join(request.state, "report.json"), JSON.stringify(onClaude));
      return { exitCode: 0, stderr: "" };
    }, session, record());
    const diagnostics = join(await mkdtemp(join(tmpdir(), "evals-diagnostics-")), "trial-0");

    await expect(runSession(host, { ...job(), simulationErrorPaths: [".git/evals/secret.jsonl"], diagnostics }, async () => "captured")).rejects.toThrow(/not a regular file/);
    await expect(readdir(diagnostics)).rejects.toThrow();
    expect(await readdir(dir)).toEqual([]);
    await rm(dirname(outside), { recursive: true });
    await rm(dirname(diagnostics), { recursive: true });
  });

  test("refuses to replay on a Responses model", async () => {
    const { host } = fakeHost(async () => ({ exitCode: 0, stderr: "" }));
    await expect(runSession(host, { ...job(), replay: () => history }, async () => null)).rejects.toThrow(/only a Claude Agent session/);
    expect(await readdir(dir)).toEqual([]);
  });

  test("removes the session directory when the replay cannot be rendered", async () => {
    const { host } = fakeHost(async () => ({ exitCode: 0, stderr: "" }), session, record());
    await expect(runSession(host, { ...job(), replay: unrendered }, async () => null)).rejects.toThrow(/SKILL.md/);
    expect(await readdir(dir)).toEqual([]);
  });
});
