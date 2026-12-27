import { describe, expect, test } from "vitest";
import { candidateChange, resolveRun } from "../src/run.ts";
import type { CandidateSelection } from "../src/models.ts";
import type { ContextOptimization, Definition, OptimizationResult, Task } from "../src/models.ts";

const contextChange = { description: "guidance", edits: [{ kind: "add" as const, path: "GUIDE.md", content: "Write for readers." }] };
const optimization: ContextOptimization = { editablePaths: ["REVIEW.md"], maxProposals: 3, trialsPerProposal: 2 };

const task = (id: string): Task => ({
  execution: {
    prompt: `Do ${id}.`,
    candidates: { manual: { contextChange }, gepa: { optimization } },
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
const model = { upstream: "https://example.invalid/openai/v1", providerID: "azure" as const, id: "m", variant: "high" as const, providerSettings: {}, modelSettings: {}, price: { inputUSDPerMillion: 2, outputUSDPerMillion: 10 } };
const definition: Definition = {
  environment: { model },
  execution: {
    harness: { agent: "build", permissions: [] },
    fixture: { baseCommit: "a".repeat(40), changeCommit: "b".repeat(40), exclude: [], baseEdits: [] },
  },
  judgment: {},
  tasks: { writing: task("writing"), review: task("review") },
};
const context = { started: new Date("2026-12-12T17:05:44.587Z"), runtime: { platform: "darwin", node: "26.8.1" } };
const all: CandidateSelection = { kind: "all" };
const options = { definitionPath: "experiments/demo/experiment.ts", budgetUSD: 5, only: undefined, trials: undefined, candidates: all, concurrency: undefined };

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
    const { tasks } = resolveRun(definition, options, context);
    expect(Object.values(tasks).map((selected) => selected.experiment.trialsPerVariant)).toEqual([3, 3]);
    expect(() => resolveRun(definition, { ...options, only: "missing" }, context)).toThrow(/writing, review/);
  });

  test("runs and records only the named candidates, none for a baseline-only run, and refuses a name no task has", () => {
    const named = resolveRun(definition, { ...options, candidates: { kind: "named", names: ["manual"] } }, context);
    expect(Object.values(named.tasks).map((selected) => Object.keys(selected.execution.candidates))).toEqual([["manual"], ["manual"]]);
    expect(Object.keys(named.configuration.tasks.review?.execution.candidates ?? {})).toEqual(["manual"]);
    const baseline = resolveRun(definition, { ...options, candidates: { kind: "baseline-only" } }, context);
    expect(Object.values(baseline.tasks).map((selected) => selected.execution.candidates)).toEqual([{}, {}]);
    expect(() => resolveRun(definition, { ...options, candidates: { kind: "named", names: ["other"] } }, context)).toThrow(/none of the candidates other/);
  });

  test("runs sessions on the definition's model unless it names a session model, two at a time on a Claude subscription by default", () => {
    const { configuration } = resolveRun(definition, options, context);
    expect(configuration.environment.session.model).toEqual({ upstream: model.upstream, providerID: "azure", id: "m", variant: "high", providerSettings: {}, modelSettings: {} });
    expect(configuration.experiment.orchestration.concurrency).toBe(3);
    const claude = resolveRun({ ...definition, environment: { model, sessionModel: { providerID: "claude-agent", id: "opus", variant: "medium" } } }, options, context);
    expect(claude.configuration.environment).toMatchObject({ model, session: { model: { providerID: "claude-agent", id: "opus", variant: "medium" }, maxStepsPerSession: 200 } });
    expect(claude.configuration.experiment.orchestration.concurrency).toBe(2);
    expect(resolveRun(definition, { ...options, concurrency: 1 }, context).configuration.experiment.orchestration.concurrency).toBe(1);
  });
});

const sharedTask = (id: string): Task => ({ ...task(id), execution: { prompt: `Do ${id}.`, withheld: [], outcome: { kind: "response" }, candidates: { gepa: { search: "definition" }, manual: { contextChange } } } });

describe("resolveRun with a definition search", () => {
  const searching: Definition = {
    ...definition,
    search: { tasks: ["a", "b"], optimization: { ...optimization, trialsPerProposal: 1 } },
    holdout: ["c"],
    tasks: { a: sharedTask("a"), b: sharedTask("b"), c: sharedTask("c") },
  };

  test("records the search and the holdout, and refuses one task whose candidates need the search", () => {
    const { configuration } = resolveRun(searching, options, context);
    expect(configuration.experiment).toMatchObject({ search: searching.search, holdout: ["c"] });
    expect(() => resolveRun(searching, { ...options, only: "c" }, context)).toThrow(/needs the definition's search, which runs on a, b/);
  });

  test("runs one task whose selected candidates need no search, and records the holdout only when all its tasks run", () => {
    for (const candidates of [{ kind: "named", names: ["manual"] }, { kind: "baseline-only" }] as const) {
      const one = resolveRun(searching, { ...options, only: "a", candidates }, context);
      expect(Object.keys(one.tasks)).toEqual(["a"]);
      expect(one.configuration.experiment.search).toBeUndefined();
      expect(one.configuration.experiment.holdout).toBeUndefined();
    }
    expect(resolveRun(searching, { ...options, only: "c", candidates: { kind: "baseline-only" } }, context).configuration.experiment.holdout).toEqual(["c"]);
  });

  test("runs no search when no selected candidate uses it", () => {
    for (const candidates of [{ kind: "named", names: ["manual"] }, { kind: "baseline-only" }] as const) {
      expect(resolveRun(searching, { ...options, candidates }, context).configuration.experiment.search).toBeUndefined();
    }
  });
});

const searched = (selectedChange: OptimizationResult["selectedChange"]): OptimizationResult => ({
  starting: { score: 0, feedback: [] },
  proposals: [],
  rejected: [],
  selectedChange,
  cost: { searchUSD: 0, optimizerUSD: 0, trials: 0, optimizerCalls: 0 },
});
const noSearch = () => Promise.reject(new Error("no search of its own"));

describe("candidateChange", () => {
  const selected = { description: "Generated by Ax GEPA", edits: [{ kind: "add" as const, path: "REVIEW.md", content: "- Name what to cut." }] };

  test("compares an optimization's selected change, and nothing when it selected none", async () => {
    expect(await candidateChange({ optimization }, async () => searched(selected), null)).toEqual(selected);
    expect(await candidateChange({ optimization }, async () => searched(null), null)).toBeNull();
  });

  test("gives a candidate that runs its definition's search that search's change, and leaves a given change untouched", async () => {
    expect(await candidateChange({ search: "definition" }, noSearch, selected)).toEqual(selected);
    expect(await candidateChange({ search: "definition" }, noSearch, null)).toBeNull();
    expect(await candidateChange({ contextChange }, noSearch, null)).toBe(contextChange);
  });
});
