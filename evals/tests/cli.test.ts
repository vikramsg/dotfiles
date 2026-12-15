import { describe, expect, test } from "vitest";
import { baselineStopReason, candidateChanges, resolveRun } from "../src/cli.ts";
import type { Definition, OptimizationResult, SearchExecution, Task } from "../src/models.ts";

const task = (id: string): Task => ({
  execution: {
    prompt: `Do ${id}.`,
    contextChange: { description: "guidance", edits: [{ kind: "add", path: "GUIDE.md", content: "Write for readers." }] },
    withheld: [],
    outcome: { kind: "response" },
  },
  judgment: {
    task: "Grade it.",
    materials: `materials of ${id}`,
    checks: [
      { id: "good", question: "Is it good?", required: true, kind: "recall" },
      { id: "short", question: "Is it short?", required: false, kind: "precision" },
      { id: "kind", question: "Is it kind?", required: false },
    ],
    example: `example of ${id}`,
  },
  experiment: { trialsPerVariant: 3, target: 2 / 3 },
});
const definition: Definition = {
  environment: {
    model: { upstream: "https://example.invalid/openai/v1", providerID: "p", id: "m", variant: "high", providerSettings: {}, modelSettings: {}, price: { inputUSDPerMillion: 2, outputUSDPerMillion: 10 } },
  },
  execution: {
    harness: { agent: "build", permissions: [] },
    fixture: { baseCommit: "a".repeat(40), changeCommit: "b".repeat(40), exclude: [], baseEdits: [] },
  },
  judgment: {},
  tasks: { writing: task("writing"), review: task("review") },
};
const context = { started: new Date("2026-12-12T17:05:44.587Z"), runtime: { platform: "darwin", node: "26.8.1" } };
const options = { definitionPath: "evals/experiments/demo/experiment.ts", budgetUSD: 5 };

describe("resolveRun", () => {
  test("runs and records only the selected task, with the trials override, its checks and no judge materials", () => {
    const { tasks, configuration } = resolveRun(definition, { ...options, only: "review", trials: 1 }, context);
    expect(Object.keys(tasks)).toEqual(["review"]);
    expect(tasks.review?.experiment.trialsPerVariant).toBe(1);
    expect(tasks.review?.judgment.materials).toBe("materials of review");
    expect(configuration.run.id).toBe("2026-12-12T170544Z");
    expect(Object.keys(configuration.tasks)).toEqual(["review"]);
    expect(configuration.tasks.review?.experiment.trialsPerVariant).toBe(1);
    expect(configuration.tasks.review?.judgment.checks).toEqual({ required: ["good"], reported: ["short", "kind"], precision: ["short"], recall: ["good"] });
    expect(JSON.stringify(configuration)).not.toMatch(/materials of|example of/);
  });

  test("runs every task with its own trials when none is selected, and refuses an unknown task", () => {
    const { tasks } = resolveRun(definition, { ...options, only: undefined, trials: undefined }, context);
    expect(Object.values(tasks).map((selected) => selected.experiment.trialsPerVariant)).toEqual([3, 3]);
    expect(() => resolveRun(definition, { ...options, only: "missing", trials: undefined }, context)).toThrow(/writing, review/);
  });
  test("records a task's replay and scenario by hash only, never their content", () => {
    const pixel = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII=";
    const replay = {
      workspacePaths: ["/Users/someone/private-checkout"],
      messages: [{ role: "user" as const, content: [{ type: "text" as const, text: "private question" }, { type: "image" as const, source: { type: "base64" as const, media_type: "image/png" as const, data: pixel } }] }],
    };
    const replaying = { ...task("writing"), execution: { ...task("writing").execution, replay, scenario: { "results.json": "private result" } } };
    const { configuration } = resolveRun({ ...definition, tasks: { writing: replaying } }, { ...options, only: undefined, trials: undefined }, context);

    expect(configuration.tasks.writing).toMatchObject({ replay: { messages: 1, sha256: expect.stringMatching(/^[0-9a-f]{64}$/) }, scenario: { "results.json": expect.stringMatching(/^[0-9a-f]{64}$/) } });
    expect(JSON.stringify(configuration)).not.toMatch(/private|iVBOR/);
  });
});

const search: SearchExecution = {
  prompt: "Review this change.",
  withheld: [],
  outcome: { kind: "response" },
  optimization: { editablePaths: ["REVIEW.md"], maxProposals: 3, trialsPerProposal: 2 },
};
const searched = (selectedChange: OptimizationResult["selectedChange"]): OptimizationResult => ({
  starting: { score: 0, feedback: [] },
  proposals: [],
  rejected: [],
  selectedChange,
  cost: { searchUSD: 0, optimizerUSD: 0, trials: 0, optimizerCalls: 0 },
});

describe("resolveRun with an optimization", () => {
  test("records the task's optimization settings and no context change", () => {
    const searching: Definition = { ...definition, tasks: { review: { ...task("review"), execution: search } } };
    const { configuration } = resolveRun(searching, { ...options, only: undefined, trials: undefined }, context);
    expect(configuration.tasks.review?.execution).toEqual(search);
    expect(configuration.tasks.review?.execution).not.toHaveProperty("contextChange");
  });
});

const sharedTask = (id: string): Task => ({ ...task(id), execution: { prompt: `Do ${id}.`, withheld: [], outcome: { kind: "response" } } });
const noSearch = () => Promise.reject(new Error("no search of its own"));

describe("resolveRun with a definition search", () => {
  const searching: Definition = {
    ...definition,
    search: { tasks: ["a", "b"], optimization: { ...search.optimization, trialsPerProposal: 1 } },
    holdout: ["c"],
    tasks: { a: sharedTask("a"), b: sharedTask("b"), c: sharedTask("c") },
  };

  test("records the search and the holdout, and refuses to run one task of it", () => {
    const { configuration } = resolveRun(searching, { ...options, only: undefined, trials: undefined }, context);
    expect(configuration.experiment).toMatchObject({ search: searching.search, holdout: ["c"] });
    expect(() => resolveRun(searching, { ...options, only: "c", trials: undefined }, context)).toThrow(/runs whole/);
  });
});

describe("baselineStopReason", () => {
  const complete = { trials: 3, scored: 3, passes: 0, passRate: 0, checks: { asks: { passed: 0, failed: 3 } } };

  test("stops a searching or checking run on an incomplete baseline without consulting the check, and otherwise returns the check's verdict", () => {
    const consulted: Array<object> = [];
    const check = (baselines: object) => (consulted.push(baselines), "does not reproduce");
    const incomplete = { a: complete, b: { ...complete, scored: 2, passRate: null } };
    expect(baselineStopReason(incomplete, check, false)).not.toBeNull();
    expect(baselineStopReason(incomplete, undefined, true)).not.toBeNull();
    expect(consulted).toEqual([]);
    expect(baselineStopReason({ a: complete }, check, true)).toBe("does not reproduce");
    expect(baselineStopReason({ a: complete }, undefined, true)).toBeNull();
  });

  test("lets a run that neither searches nor checks go on, so its other tasks still compare", () => {
    expect(baselineStopReason({ a: complete, b: { ...complete, scored: 2, passRate: null } }, undefined, false)).toBeNull();
  });
});

describe("candidateChanges", () => {
  const selected = { description: "Generated by Ax GEPA", edits: [{ kind: "add" as const, path: "REVIEW.md", content: "- Name what to cut." }] };

  test("names the one change of a task without candidates `candidate`: a given change, its own search's or the definition's", async () => {
    expect(await candidateChanges(search, async () => searched(selected), null)).toEqual({ candidate: selected });
    expect(await candidateChanges(search, async () => searched(null), null)).toEqual({ candidate: null });
    const shared = { prompt: "Review this change.", withheld: [], outcome: { kind: "response" as const } };
    expect(await candidateChanges(shared, noSearch, selected)).toEqual({ candidate: selected });
    const given = task("review").execution;
    expect(await candidateChanges(given, noSearch, null)).toEqual({ candidate: "contextChange" in given && given.contextChange });
  });

  test("keeps a given candidate when the definition's search selected no change", async () => {
    const manual = { description: "Manual", edits: [{ kind: "add" as const, path: "REVIEW.md", content: "- Ask once." }] };
    const execution = { prompt: "Review this change.", withheld: [], outcome: { kind: "response" as const }, candidates: { manual: { contextChange: manual }, gepa: { search: "definition" as const } } };
    expect(await candidateChanges(execution, noSearch, null)).toEqual({ manual, gepa: null });
    expect(await candidateChanges(execution, noSearch, selected)).toEqual({ manual, gepa: selected });
  });
});
