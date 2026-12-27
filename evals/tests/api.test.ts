import { mkdir, mkdtemp, rm, symlink, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { afterEach, beforeEach, expect, test } from "vitest";
import { api } from "../src/api.ts";
import type { ApiContext } from "../src/api.ts";
import { Secret } from "../src/credentials.ts";
import { RunRecord } from "../src/models.ts";
import { bindResponses } from "../src/provider-auth.ts";

const id = "2026-12-26T120000Z";
const task = {
  execution: { prompt: "Write a note.", withheld: [], outcome: { kind: "response" }, candidates: {} },
  judgment: { checks: { required: [], reported: [], precision: [], recall: [] } },
  experiment: { trialsPerVariant: 1, target: 1 },
} as const;
const model = {
  upstream: "https://example.invalid/v1", providerID: "azure", id: "model", variant: "high",
  providerSettings: {}, modelSettings: {}, price: { inputUSDPerMillion: 1, outputUSDPerMillion: 1 },
} as const;
const record = RunRecord.parse({
  run: { id, started: "2026-12-26T12:00:00.000Z", finished: "2026-12-26T12:00:30.000Z", definition: { path: "experiment.ts" } },
  environment: { runtime: { platform: "linux", node: "26.8.1" }, model, session: { model, maxStepsPerSession: 200 } },
  execution: {
    harness: { agent: "build", permissions: [], sessionTimeoutMinutes: 30 },
    fixture: { baseCommit: "a".repeat(40), changeCommit: "b".repeat(40), exclude: [], baseEdits: [] },
  },
  judgment: { judgmentTimeoutMinutes: 15, judgmentsPerOutcome: 1 },
  experiment: { orchestration: { concurrency: 1, order: "shuffled", budgetUSD: 1 }, acceptance: "higher-than-baseline-and-at-least-target" },
  tasks: { first: task, second: task },
  totals: { spentUSD: 0.25, stopped: true, overBudget: false, searches: { shared: { searchUSD: 0.15, optimizerUSD: 0.1, trials: 1, optimizerCalls: 1, selected: false } } },
});

let cwd: string;
beforeEach(async () => {
  cwd = await mkdtemp(join(tmpdir(), "evals-api-"));
});
afterEach(async () => {
  await rm(cwd, { recursive: true, force: true });
});

async function unexpected(): Promise<never> {
  throw new Error("unexpected effect");
}

function context(overrides: Partial<ApiContext> = {}): ApiContext {
  return {
    cwd,
    runsDir: async (out) => join(cwd, out ?? "default"),
    readStdin: unexpected,
    readDataFile: unexpected,
    judgeTransport: unexpected,
    ...overrides,
  };
}

function request(path: string, out?: string) {
  return api({ method: "GET", path, out }, new AbortController().signal, context());
}

async function artifact(path: string, value: unknown) {
  const file = join(cwd, path);
  await mkdir(dirname(file), { recursive: true });
  await writeFile(file, JSON.stringify(value));
}

test("documents all registered methods, paths, and their generated schemas without resolving the runs directory", async () => {
  const document = await api({ method: "GET", path: "/api/doc" }, new AbortController().signal, context({ runsDir: unexpected }));
  expect(document).toMatchObject([
    { method: "GET", path: "/api/doc", output: { type: "array" } },
    { method: "GET", path: "/api/run", output: { type: "array" } },
    { method: "GET", path: "/api/run/:id", parameters: { required: ["id"] }, output: { type: "object", properties: { environment: {} } } },
    { method: "GET", path: "/api/run/:id/result", output: { type: "object", properties: { tasks: {}, holdout: {} } } },
    {
      method: "POST", path: "/api/judge",
      body: { required: ["model", "rubric", "submission"], properties: { timeoutMinutes: { default: 15 } } },
      output: { oneOf: expect.arrayContaining([expect.objectContaining({ properties: expect.objectContaining({ checks: expect.anything(), report: expect.anything() }) })]) },
    },
  ]);
});

test("lists finalized runs newest first in the default runs directory and omits an unfinished run", async () => {
  const older = "2026-12-25T120000Z";
  const olderRun = { ...record, run: { ...record.run, id: older, started: "2026-12-25T12:00:00.000Z" } };
  await artifact(`default/${older}/run.json`, olderRun);
  await artifact(`default/${id}/run.json`, record);
  await artifact("default/2026-12-27T120000Z/first/result.json", {});
  expect(await request("/api/run")).toEqual([record.run, olderRun.run]);
});

test("a missing or empty runs directory lists no runs", async () => {
  expect(await request("/api/run", "custom")).toEqual([]);
  await mkdir(join(cwd, "custom"));
  expect(await request("/api/run", "custom")).toEqual([]);
});

test("a concrete path selects the recorded environment and totals in an explicit runs directory", async () => {
  await artifact(`custom=path/${id}/run.json`, record);
  expect(await request(`/api/run/${id}`, "custom=path")).toEqual(record);
});

test("returns only recorded tasks and the holdout if present", async () => {
  await artifact(`custom/${id}/run.json`, record);
  const result = { experimentId: "first", target: 1, baseline: { trials: 1, scored: 1, passes: 1, passRate: 1 }, candidates: {} };
  await artifact(`custom/${id}/first/result.json`, result);
  const get = () => request(`/api/run/${id}/result`, "custom");
  expect(await get()).toEqual({ tasks: { first: result }, holdout: null });
  const holdout = { tasks: ["first"], baseline: { trials: 1, passes: 1 }, candidates: {} };
  await artifact(`custom/${id}/holdout.json`, holdout);
  expect(await get()).toEqual({ tasks: { first: result }, holdout });
});

test("rejects an unknown path or a method that does not apply to it", async () => {
  await expect(request("/api/unknown")).rejects.toThrow(/unknown API route/);
  await expect(api({ method: "POST", path: "/api/doc" }, new AbortController().signal, context())).rejects.toThrow(/unknown API route/);
});

test("rejects --out on routes that do not read runs", async () => {
  await expect(request("/api/doc", "custom")).rejects.toThrow(/does not accept --out/);
});

test("rejects an ID that is not a run identifier", async () => {
  await expect(request("/api/run/not-a-run-id")).rejects.toThrow(/id/);
});

test("rejects a linked artifact outside the selected runs directory", async () => {
  await artifact("outside.json", record);
  await mkdir(join(cwd, "custom", id), { recursive: true });
  await symlink(join(cwd, "outside.json"), join(cwd, "custom", id, "run.json"));
  await expect(request(`/api/run/${id}`, "custom")).rejects.toThrow(/outside the runs directory/);
});

test("a missing recorded run fails", async () => {
  await mkdir(join(cwd, "custom"));
  await expect(request(`/api/run/${id}`, "custom")).rejects.toThrow(/no recorded run/);
});

test("an invalid run artifact fails instead of appearing in the list", async () => {
  await artifact(`custom/${id}/run.json`, { run: record.run });
  await expect(request("/api/run", "custom")).rejects.toThrow(/environment/);
});

const calibration = {
  model,
  rubric: { task: "Write a note.", materials: "Task material.", example: "Example note.", checks: [{ id: "clear", question: "Is the note clear?", required: true }] },
  submission: { files: { "note.md": "The known note." }, response: "Done." },
};
const checks = { clear: { passed: true, reason: "The note is clear." } };
const judge = { method: "POST", path: "/api/judge" } as const;
const inline = (text: string) => ({ kind: "inline", text }) as const;
const testTransport = (fetchModel: typeof fetch, key = "fake"): ApiContext["judgeTransport"] =>
  (model, signal) => bindResponses(model, async () => Secret.parse(key), fetchModel, signal);

function modelReply(reply: string) {
  return Response.json({
    status: "completed",
    output: [{ type: "message", content: [{ type: "output_text", text: reply }] }],
    usage: { input_tokens: 200, output_tokens: 50, output_tokens_details: { reasoning_tokens: 10 } },
  });
}

test("judge sends the blind submission as structured output and returns the scored judgment and usage", async () => {
  const key = "fake-key";
  const response = await api(
    { ...judge, data: inline(JSON.stringify({ ...calibration, blindId: "calibration", timeoutMinutes: 1 })) },
    new AbortController().signal,
    context({
      judgeTransport: testTransport(async (url, init) => {
        expect(url).toBe(`${model.upstream}/responses`);
        expect(new Headers(init?.headers).get("api-key")).toBe(key);
        expect(JSON.parse(String(init?.body))).toMatchObject({
          model: model.id, reasoning: { effort: model.variant }, store: false,
          input: expect.stringContaining(calibration.submission.files["note.md"]),
          text: { format: { type: "json_schema", strict: true } },
        });
        expect(String(init?.body)).not.toContain("calibration");
        return modelReply(JSON.stringify({ checks }));
      }, key),
    }),
  );
  expect(response).toMatchObject({ kind: "scored", blindId: "calibration", checks, report: { tokens: { input: 200, output: 50, reasoning: 10 }, costUSD: 0.00025 } });
});

test("judge resolves the data file relative to the caller and generates an ID", async () => {
  const judgment = await api(
    { ...judge, data: { kind: "file", path: "nested/judge.json" } },
    new AbortController().signal,
    context({
      readDataFile: async (path) => {
        expect(path).toBe(join(cwd, "nested", "judge.json"));
        return JSON.stringify(calibration);
      },
      judgeTransport: testTransport(async () => modelReply(JSON.stringify({ checks }))),
    }),
  );
  expect(judgment).toMatchObject({ kind: "scored", blindId: expect.stringMatching(/^[0-9a-f]{12}$/) });
});

test("judge reads calibration data from stdin", async () => {
  const judgment = await api(
    { ...judge, data: { kind: "stdin" } },
    new AbortController().signal,
    context({
      readStdin: async () => JSON.stringify(calibration),
      judgeTransport: testTransport(async () => modelReply(JSON.stringify({ checks }))),
    }),
  );
  expect(judgment).toMatchObject({ kind: "scored", checks });
});

test("judge returns each invalid reply after one retry", async () => {
  const judgment = await api(
    { ...judge, data: inline(JSON.stringify(calibration)) },
    new AbortController().signal,
    context({ judgeTransport: testTransport(async () => modelReply("not a verdict")) }),
  );
  expect(judgment).toMatchObject({
    kind: "error",
    invalidReplies: [{ report: { response: "not a verdict" } }, { report: { response: "not a verdict" } }],
  });
});

test("invalid or missing data fails before resolving credentials", async () => {
  const signal = new AbortController().signal;
  await expect(api(judge, signal, context())).rejects.toThrow(/requires --data/);
  await expect(api({ ...judge, data: inline("not JSON") }, signal, context())).rejects.toThrow(/valid JSON/);
  await expect(api({ ...judge, data: inline(JSON.stringify({ ...calibration, submission: { files: {}, trialId: "would unblind" } })) }, signal, context()))
    .rejects.toThrow(/trialId/);
});

test("GET rejects data before reading the file", async () => {
  await expect(api({ method: "GET", path: "/api/doc", data: { kind: "file", path: "file" } }, new AbortController().signal, context()))
    .rejects.toThrow(/does not accept --data/);
});

test("cancellation aborts an in-flight judge request", async () => {
  const stop = new AbortController();
  const started = Promise.withResolvers<void>();
  const judgment = api(
    { ...judge, data: inline(JSON.stringify(calibration)) },
    stop.signal,
    context({
      judgeTransport: testTransport(async (_url, init) => {
        started.resolve();
        return new Promise<Response>((_resolve, reject) => {
          init?.signal?.addEventListener("abort", () => reject(new Error("cancelled request")), { once: true });
        });
      }),
    }),
  );
  await started.promise;
  stop.abort();
  expect(await judgment).toMatchObject({ kind: "error", error: "cancelled request" });
});
