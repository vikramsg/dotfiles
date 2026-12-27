import { access, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { afterEach, beforeEach, expect, test } from "vitest";
import { Secret } from "../src/credentials.ts";
import { ExperimentResult, RunRecord, SessionRequest } from "../src/models.ts";
import type { ContextChange, ContextOptimization, ContextScore, DefinitionInput, OptimizationResult, Task, TrialFeedback } from "../src/models.ts";
import { prepareSessionLaunch } from "../src/provider-auth.ts";
import { run } from "../src/run.ts";
import type { RunEffects, RunOptions } from "../src/run.ts";
import { evaluateSearchBatch } from "../src/search.ts";

const date = "2026-12-27T12:00:00.000Z";
const id = "2026-12-27T120000Z";
const fixture = { baseCommit: "a".repeat(40), changeCommit: "b".repeat(40), exclude: [], baseEdits: [] };
const model = {
  providerID: "azure", id: "model", variant: "low", upstream: "https://model.invalid/v1", providerSettings: {}, modelSettings: {},
  price: { inputUSDPerMillion: 0, outputUSDPerMillion: 0 },
} as const;
const change: ContextChange = { description: "Change the guidance", edits: [{ kind: "modify", path: "AGENTS.md", find: "base", replace: "new" }] };
const optimization: ContextOptimization = { editablePaths: ["AGENTS.md"], trialsPerProposal: 2, maxProposals: 1 };
const task: Task = {
  execution: { prompt: "Do it", withheld: [], outcome: { kind: "response" }, candidates: { manual: { contextChange: change } } },
  judgment: { task: "Do it", materials: "", example: "", checks: [{ id: "done", kind: "recall", question: "Is it done?", required: true }] },
  experiment: { trialsPerVariant: 1, target: 1 },
};

let root: string;
beforeEach(async () => {
  root = await mkdtemp(join(tmpdir(), "evals-workflow-"));
});
afterEach(async () => {
  await rm(root, { recursive: true, force: true });
});

function definition(tasks: DefinitionInput["tasks"]): DefinitionInput {
  return { tasks, environment: { model }, execution: { fixture, harness: { agent: "build", permissions: [] } }, judgment: {} };
}

function optimized(selectedChange: ContextChange | null): OptimizationResult {
  return {
    starting: { score: 0, feedback: [] }, proposals: [], rejected: [], selectedChange,
    cost: { searchUSD: 0, optimizerUSD: 0, trials: 0, optimizerCalls: 0 },
  };
}

const noChange = async () => optimized(null);

async function fakeRun(
  label: string,
  authored: DefinitionInput,
  optimize: RunEffects["optimize"],
  onSession: (request: SessionRequest, signal: AbortSignal, count: number) => number | Promise<number> = () => 0,
) {
  const file = join(root, `${label}.mjs`);
  await writeFile(file, `export default async () => (${JSON.stringify(authored)});`);
  const runsDir = join(root, label);
  const out = join(runsDir, id);
  const seen = { signals: [] as Array<AbortSignal>, removed: false, disposed: false, interrupt: () => {} };
  const effects: RunEffects = {
    now: () => new Date(date),
    random: () => 0.99,
    optimize,
    progress: { write: () => {} },
    onInterrupt: (interrupt) => {
      seen.interrupt = interrupt;
      return () => { seen.removed = true; };
    },
    sessionRuntime: async (entrypoint, repository, runs) => ({ node: "/node", entrypoint, repository, runs, dependencies: [] }),
    openSandbox: async () => ({
      async run(_policy, argv, _env, signal) {
        const request = SessionRequest.parse(JSON.parse(await readFile(argv.at(-1) ?? "", "utf8")));
        seen.signals.push(signal);
        const costUSD = await onSession(request, signal, seen.signals.length);
        await writeFile(join(request.state, "report.json"), JSON.stringify({
          response: "Done", end: { kind: "finished", outcome: "succeeded" }, models: [], filesRead: [], costUSD,
          tokens: { input: 1, output: 1, reasoning: 0 },
        }));
        return { exitCode: 0, stderr: "" };
      },
      async [Symbol.asyncDispose]() { seen.disposed = true; },
    }),
  };
  const options: RunOptions = {
    repository: root, runsDir, definition: file, budgetUSD: 1, candidates: { kind: "all" },
    git: async ([command]) => {
      switch (command) {
        case "ls-tree": return Buffer.from("100644 blob 1111\tAGENTS.md\0");
        case "cat-file": return Buffer.from("1111 blob 4\nbase\n");
        default: return Buffer.alloc(0);
      }
    },
  };
  return {
    out, seen,
    start: (overrides: Partial<RunOptions> = {}) => run({ ...options, ...overrides }, {
      session: (model) => prepareSessionLaunch(model, async () => Secret.parse("session-key")),
      responses: async (model) => ({
        url: model.upstream,
        fetch: async () => Response.json({
          status: "completed", usage: { input_tokens: 1, output_tokens: 1 },
          output: [{ type: "message", content: [{ type: "output_text", text: '{"checks":{"done":{"passed":true,"reason":"done"}}}' }] }],
        }),
      }),
    }, "/evals/cli.js", () => {}, effects),
    record: async () => RunRecord.parse(JSON.parse(await readFile(join(out, "run.json"), "utf8"))),
    result: async (task: string) => ExperimentResult.parse(JSON.parse(await readFile(join(out, task, "result.json"), "utf8"))),
  };
}

test("a mismatched holdout consumer stops shared search before spend and still finalizes the run", async () => {
  const consumer = { ...task, execution: { ...task.execution, candidates: { chosen: { search: "definition" as const } } } };
  const different = { ...consumer, execution: { ...consumer.execution, fixture: { ...fixture, baseEdits: change.edits } } };
  const work = await fakeRun("mismatch", {
    ...definition({ study: consumer, holdout: different }), search: { tasks: ["study"], optimization }, holdout: ["holdout"],
  }, async () => { throw new Error("optimizer called"); });
  await expect(work.start()).rejects.toThrow(/editable files must start the same/);
  expect(work.seen).toMatchObject({ signals: [], removed: true, disposed: true });
  expect((await work.record()).totals.spentUSD).toBe(0);
  await expect(access(join(work.out, "holdout", "result.json"))).rejects.toMatchObject({ code: "ENOENT" });
});

test("shared and local optimizations are frozen before any comparison uses their changes", async () => {
  const searcher = { ...task, execution: { ...task.execution, candidates: { chosen: { search: "definition" as const }, local: { optimization } } } };
  let checked = 0;
  const work = await fakeRun("frozen", {
    ...definition({ study: searcher }), search: { tasks: ["study"], optimization },
  }, async () => optimized(change), async () => {
    for (const file of ["shared-search/optimization.json", "study/local/optimization.json"]) {
      expect(JSON.parse(await readFile(join(work.out, file), "utf8"))).toMatchObject({ selectedChange: change });
    }
    checked += 1;
    return 0;
  });
  await work.start();
  expect(checked).toBe(3);
  expect(Object.keys((await work.result("study")).candidates)).toEqual(["chosen", "local"]);
});

test("a baseline-only run still runs trials when an unselected search would skip the entire comparison", async () => {
  const searcher = { ...task, execution: { ...task.execution, candidates: { local: { optimization } } } };
  const input = definition({ study: searcher });
  const skipped = await fakeRun("skipped", input, noChange);
  const baseline = await fakeRun("baseline", input, noChange);

  await skipped.start();
  await baseline.start({ candidates: { kind: "baseline-only" } });
  expect(skipped.seen.signals).toHaveLength(0);
  expect((await skipped.result("study")).candidates.local?.decision).toBe("not-accepted");
  expect(baseline.seen.signals).toHaveLength(1);
  expect((await baseline.result("study")).candidates).toEqual({});
});

test("spending the budget stops new work without aborting sessions already started", async () => {
  const secondStarted = Promise.withResolvers<void>();
  const work = await fakeRun("budget", definition({ study: task }), async () => optimized(null), async (_request, _signal, count) => {
    if (count === 2) {
      secondStarted.resolve();
    }
    await secondStarted.promise;
    return 2;
  });
  await work.start({ concurrency: 2, trials: 3, candidates: { kind: "baseline-only" } });
  expect(work.seen.signals.map((signal) => signal.aborted)).toEqual([false, false]);
  expect((await work.record()).totals).toMatchObject({ spentUSD: 4, overBudget: true, stopped: false });
});

test("SIGINT cancels active work, cleans up the session and records a stopped run", async () => {
  let sessionRoot = "";
  const work = await fakeRun("interrupt", definition({ study: task }), async () => optimized(null), (request, signal) => {
    sessionRoot = dirname(dirname(request.state));
    work.seen.interrupt();
    signal.throwIfAborted();
    return 0;
  });
  await work.start({ concurrency: 1 });
  expect(work.seen.signals.map((signal) => signal.aborted)).toEqual([true]);
  expect(work.seen).toMatchObject({ removed: true, disposed: true });
  expect((await work.record()).totals.stopped).toBe(true);
  await expect(access(sessionRoot)).rejects.toMatchObject({ code: "ENOENT" });
});

const feedback = (task: string, slot: number): TrialFeedback => ({
  trialId: `${task}-${slot}`, passed: true, score: 1, response: "", reasons: [],
});
const searchTasks = ["a", "b", "c"].map((id) => ({ task: { id } }));

test("search batch feedback follows the input example order, not the task execution order", async () => {
  const order: Array<string> = [];
  const scored = await evaluateSearchBatch(searchTasks, [{ task: "b", slot: 3 }, { task: "a", slot: 2 }, { task: "b", slot: 1 }], async ({ task }, slots) => {
    order.push(task.id);
    return { kind: "scored", feedback: slots.map((slot) => feedback(task.id, slot)), costUSD: 1 };
  });
  expect(order).toEqual(["a", "b"]);
  expect(scored).toEqual({ kind: "scored", feedback: [feedback("b", 3), feedback("a", 2), feedback("b", 1)], costUSD: 2 });
});

test("an incomplete search batch preserves incurred cost and never starts later tasks", async () => {
  const order: Array<string> = [];
  const scored = await evaluateSearchBatch(searchTasks, ["c", "b", "a"].map((task) => ({ task, slot: 0 })), async ({ task }): Promise<ContextScore> => {
    order.push(task.id);
    return task.id === "b" ? { kind: "incomplete", costUSD: 2, errors: ["failed"] } : { kind: "scored", costUSD: 1, feedback: [feedback(task.id, 0)] };
  });
  expect(order).toEqual(["a", "b"]);
  expect(scored).toEqual({ kind: "incomplete", errors: ["failed"], costUSD: 3 });
});
