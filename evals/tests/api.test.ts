import { mkdir, mkdtemp, rm, symlink, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { afterEach, beforeEach, expect, test } from "vitest";
import { api } from "../src/api.ts";
import type { ApiContext } from "../src/api.ts";
import { RunRecord } from "../src/models.ts";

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
    repository: async (directory: string) => {
      expect(directory).toBe(cwd);
      return join(cwd, "repo");
    },
    readStdin: unexpected,
    readDataFile: unexpected,
    resolveJudgeKey: unexpected,
    fetch: unexpected,
    ...overrides,
  };
}

function request(target: string, params: Array<string> = [], path?: string) {
  return api({ target, path, params }, new AbortController().signal, context());
}

async function artifact(path: string, value: unknown) {
  const file = join(cwd, path);
  await mkdir(dirname(file), { recursive: true });
  await writeFile(file, JSON.stringify(value));
}

test("documents all registered methods, paths, and their generated schemas without reading a repository", async () => {
  const document = await api({ target: "doc", path: undefined, params: [] }, new AbortController().signal, context({
    repository: async () => { throw new Error("unexpected Git call"); },
  }));
  expect(document).toMatchObject([
    { operation: "doc", method: "GET", path: "/api/doc", output: { type: "array" } },
    { operation: "run.list", method: "GET", path: "/api/run", output: { type: "array" } },
    { operation: "run.get", method: "GET", path: "/api/run/:id", parameters: { required: ["id"] }, output: { type: "object", properties: { environment: {} } } },
    { operation: "run.result", method: "GET", path: "/api/run/:id/result", output: { type: "object", properties: { tasks: {}, holdout: {} } } },
    {
      operation: "judge", method: "POST", path: "/api/judge",
      body: { required: ["model", "rubric", "submission"], properties: { timeoutMinutes: { default: 15 } } },
      output: { oneOf: expect.arrayContaining([expect.objectContaining({ properties: expect.objectContaining({ checks: expect.anything(), report: expect.anything() }) })]) },
    },
  ]);
});

test("lists finalized runs newest first in the repository default and omits an unfinished run", async () => {
  const older = "2026-12-25T120000Z";
  const olderRun = { ...record, run: { ...record.run, id: older, started: "2026-12-25T12:00:00.000Z" } };
  await artifact(`repo/.evals/runs/${older}/run.json`, olderRun);
  await artifact(`repo/.evals/runs/${id}/run.json`, record);
  await artifact("repo/.evals/runs/2026-12-27T120000Z/first/result.json", {});
  expect(await request("run.list")).toEqual([record.run, olderRun.run]);
});

test("a missing or empty runs directory lists no runs", async () => {
  expect(await request("run.list", ["out=custom"])).toEqual([]);
  await mkdir(join(cwd, "custom"));
  expect(await request("run.list", ["out=custom"])).toEqual([]);
});

test("operation and concrete path resolve the same recorded environment and totals in a caller-relative output directory", async () => {
  await artifact(`custom=path/${id}/run.json`, record);
  expect(await request("run.get", [`id=${id}`, "out=custom=path"])).toEqual(record);
  expect(await request("get", ["out=custom=path"], `/api/run/${id}`)).toEqual(record);
});

test("returns only recorded tasks and the holdout if present", async () => {
  await artifact(`custom/${id}/run.json`, record);
  const result = { experimentId: "first", target: 1, baseline: { trials: 1, scored: 1, passes: 1, passRate: 1 }, candidates: {} };
  await artifact(`custom/${id}/first/result.json`, result);
  const get = () => request("run.result", [`id=${id}`, "out=custom"]);
  expect(await get()).toEqual({ tasks: { first: result }, holdout: null });
  const holdout = { tasks: ["first"], baseline: { trials: 1, passes: 1 }, candidates: {} };
  await artifact(`custom/${id}/holdout.json`, holdout);
  expect(await get()).toEqual({ tasks: { first: result }, holdout });
});

test("rejects an unknown operation or method", async () => {
  await expect(request("definition.resolve")).rejects.toThrow(/unknown API route/);
  await expect(request("POST", [], "/api/doc")).rejects.toThrow(/unknown API route/);
});

test("rejects malformed, unknown, and duplicate parameters", async () => {
  await expect(request("run.list", ["out"])).rejects.toThrow(/key=value/);
  await expect(request("doc", ["unknown=1"])).rejects.toThrow(/unknown/);
  await expect(request("run.list", ["out=one", "out=two"])).rejects.toThrow(/duplicate/);
  await expect(request("GET", [`id=${id}`], `/api/run/${id}`)).rejects.toThrow(/duplicate/);
});

test("rejects an ID that is not a run identifier", async () => {
  await expect(request("run.get", ["id=../other"])).rejects.toThrow(/id/);
});

test("rejects a linked artifact outside the selected runs directory", async () => {
  await artifact("outside.json", record);
  await mkdir(join(cwd, "custom", id), { recursive: true });
  await symlink(join(cwd, "outside.json"), join(cwd, "custom", id, "run.json"));
  await expect(request("run.get", [`id=${id}`, "out=custom"])).rejects.toThrow(/outside the runs directory/);
});

test("a missing recorded run fails", async () => {
  await mkdir(join(cwd, "custom"));
  await expect(request("run.get", [`id=${id}`, "out=custom"])).rejects.toThrow(/no recorded run/);
});

test("an invalid run artifact fails instead of appearing in the list", async () => {
  await artifact(`custom/${id}/run.json`, { run: record.run });
  await expect(request("run.list", ["out=custom"])).rejects.toThrow(/environment/);
});

const calibration = {
  model,
  rubric: { task: "Write a note.", materials: "Task material.", example: "Example note.", checks: [{ id: "clear", question: "Is the note clear?", required: true }] },
  submission: { files: { "note.md": "The known note." }, response: "Done." },
};
const checks = { clear: { passed: true, reason: "The note is clear." } };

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
    { target: "judge", path: undefined, params: [], data: JSON.stringify({ ...calibration, blindId: "calibration", timeoutMinutes: 1 }) },
    new AbortController().signal,
    context({
      resolveJudgeKey: async () => key,
      fetch: async (url, init) => {
        expect(url).toBe(`${model.upstream}/responses`);
        expect(new Headers(init?.headers).get("api-key")).toBe(key);
        expect(JSON.parse(String(init?.body))).toMatchObject({
          model: model.id, reasoning: { effort: model.variant }, store: false,
          input: expect.stringContaining(calibration.submission.files["note.md"]),
          text: { format: { type: "json_schema", strict: true } },
        });
        expect(String(init?.body)).not.toContain("calibration");
        return modelReply(JSON.stringify({ checks }));
      },
    }),
  );
  expect(response).toMatchObject({ kind: "scored", blindId: "calibration", checks, report: { tokens: { input: 200, output: 50, reasoning: 10 }, costUSD: 0.00025 } });
});

test.each(["@nested/judge.json", "-"])("judge reads %s through the selected data reader and generates an ID", async (data) => {
  const options = { target: "POST", path: "/api/judge", params: [], data };
  const json = JSON.stringify(calibration);
  const reader = data === "-"
    ? { readStdin: async () => json }
    : { readDataFile: async (path: string) => {
        expect(path).toBe(join(cwd, "nested", "judge.json"));
        return json;
      } };
  const judgment = await api(options, new AbortController().signal, context({
    ...reader, resolveJudgeKey: async () => "fake", fetch: async () => modelReply(JSON.stringify({ checks })),
  }));
  expect(judgment).toMatchObject({ kind: "scored", blindId: expect.stringMatching(/^[0-9a-f]{12}$/) });
});

test("judge returns each invalid reply after one retry", async () => {
  const judgment = await api(
    { target: "judge", path: undefined, params: [], data: JSON.stringify(calibration) },
    new AbortController().signal,
    context({ resolveJudgeKey: async () => "fake", fetch: async () => modelReply("not a verdict") }),
  );
  expect(judgment).toMatchObject({
    kind: "error",
    invalidReplies: [{ report: { response: "not a verdict" } }, { report: { response: "not a verdict" } }],
  });
});

test("invalid or missing data fails before resolving credentials", async () => {
  const options = { target: "judge", path: undefined, params: [] };
  const signal = new AbortController().signal;
  await expect(api(options, signal, context())).rejects.toThrow(/requires --data/);
  await expect(api({ ...options, data: "not JSON" }, signal, context())).rejects.toThrow(/valid JSON/);
  await expect(api({ ...options, data: JSON.stringify({ ...calibration, submission: { files: {}, trialId: "would unblind" } }) }, signal, context()))
    .rejects.toThrow(/trialId/);
});

test("GET rejects data before reading the file", async () => {
  await expect(api({ target: "GET", path: "/api/doc", params: [], data: "@file" }, new AbortController().signal, context()))
    .rejects.toThrow(/does not accept --data/);
});

test("cancellation aborts an in-flight judge request", async () => {
  const stop = new AbortController();
  const started = Promise.withResolvers<void>();
  const judgment = api(
    { target: "judge", path: undefined, params: [], data: JSON.stringify(calibration) },
    stop.signal,
    context({
      resolveJudgeKey: async () => "fake",
      fetch: async (_url, init) => {
        started.resolve();
        return new Promise<Response>((_resolve, reject) => {
          init?.signal?.addEventListener("abort", () => reject(new Error("cancelled request")), { once: true });
        });
      },
    }),
  );
  await started.promise;
  stop.abort();
  expect(await judgment).toMatchObject({ kind: "error", error: "cancelled request" });
});
