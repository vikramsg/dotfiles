import { mkdir, mkdtemp, readdir, rm, symlink, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterEach, beforeEach, describe, expect, test } from "vitest";
import { captureFiles, runSession } from "../src/environment.ts";
import type { SessionHost, SessionJob } from "../src/environment.ts";
import type { Model, SessionReport } from "../src/models.ts";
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
  filesRead: [],
  costUSD: 0,
  tokens: { input: 1, output: 1, reasoning: 0 },
};

/** A sandbox that runs the session in-process: `behave` sees the request and returns the exit result. */
function fakeHost(behave: (request: SessionRequest) => Promise<SandboxRun>, hostModel: Model = model) {
  const tokens = { issued: [] as Array<string>, revoked: [] as Array<string> };
  const sandbox: Sandbox = {
    async run(_policy, argv) {
      const { readFile } = await import("node:fs/promises");
      return behave(SessionRequest.parse(JSON.parse(await readFile(argv.at(-1)!, "utf8"))));
    },
    async [Symbol.asyncDispose]() {},
  };
  const host: SessionHost = {
    model: hostModel,
    sandbox,
    relay: {
      url: "http://127.0.0.1:1/v1",
      issueToken: () => (tokens.issued.push(`t${tokens.issued.length}`), tokens.issued.at(-1)!),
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
      { ...model, providerSettings: { baseURL: "https://elsewhere", apiKey: "k" } },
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
