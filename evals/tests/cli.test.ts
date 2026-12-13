import { describe, expect, test } from "vitest";
import { fixedExecution, resolveRun } from "../src/cli.ts";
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
    model: { upstream: "https://example.invalid/openai/v1", providerID: "p", id: "m", variant: "high", providerSettings: {}, modelSettings: {} },
  },
  execution: {
    harness: { agent: "build", permissions: [] },
    fixture: { baseCommit: "a".repeat(40), changeCommit: "b".repeat(40), exclude: [], baseEdits: [] },
  },
  judgment: { harness: { agent: "build" } },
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
});

const search: SearchExecution = {
  prompt: "Review this change.",
  withheld: [],
  outcome: { kind: "response" },
  optimization: { editablePaths: ["REVIEW.md"], price: { inputUSDPerMillion: 2, outputUSDPerMillion: 10 }, maxProposals: 3, trialsPerProposal: 2 },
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

describe("fixedExecution", () => {
  test("runs the experiment on the selected change in the optimization's place", async () => {
    const selected = { description: "Generated by Ax GEPA", edits: [{ kind: "add" as const, path: "REVIEW.md", content: "- Name what to cut." }] };
    const fixed = await fixedExecution(search, async () => searched(selected), null);
    expect(fixed).toEqual({ prompt: search.prompt, withheld: [], outcome: { kind: "response" }, contextChange: selected });
  });

  test("gives a task that runs its definition's search that search's change, and runs nothing when it selected none", async () => {
    const selected = { description: "Generated by Ax GEPA", edits: [{ kind: "add" as const, path: "REVIEW.md", content: "- Name what to cut." }] };
    const shared = { prompt: "Review this change.", withheld: [], outcome: { kind: "response" as const } };
    expect(await fixedExecution(shared, noSearch, selected)).toEqual({ ...shared, contextChange: selected });
    expect(await fixedExecution(shared, noSearch, null)).toBeNull();
  });

  test("runs nothing when the search selected no change, and leaves a given change untouched", async () => {
    expect(await fixedExecution(search, async () => searched(null), null)).toBeNull();
    const given = task("review").execution;
    expect(await fixedExecution(given, () => Promise.reject(new Error("no search for a given change")), null)).toBe(given);
  });
});
