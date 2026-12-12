import { describe, expect, test } from "vitest";
import { resolveRun } from "../src/cli.ts";
import type { Definition, Task } from "../src/models.ts";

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
      { id: "good", question: "Is it good?", required: true },
      { id: "short", question: "Is it short?", required: false },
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
    expect(configuration.tasks.review?.judgment.checks).toEqual({ required: ["good"], reported: ["short"] });
    expect(JSON.stringify(configuration)).not.toMatch(/materials of|example of/);
  });

  test("runs every task with its own trials when none is selected, and refuses an unknown task", () => {
    const { tasks } = resolveRun(definition, { ...options, only: undefined, trials: undefined }, context);
    expect(Object.values(tasks).map((selected) => selected.experiment.trialsPerVariant)).toEqual([3, 3]);
    expect(() => resolveRun(definition, { ...options, only: "missing", trials: undefined }, context)).toThrow(/writing, review/);
  });
});
