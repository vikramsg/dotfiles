/**
 * Opt-in checks of the question-asking experiment's definitions: both load and parse, every task's fixture plans with
 * and without manual.ts's change, and the stand-in tools run from a real sandboxed session against a fake model.
 */
import { resolve } from "node:path";
import { afterAll, beforeAll, describe, expect, test } from "vitest";
import { z } from "zod";
import { runTrial } from "../../src/execution.ts";
import { hostGit, planFixture, readTree } from "../../src/fixture.ts";
import type { Tree } from "../../src/fixture.ts";
import { Definition } from "../../src/models.ts";
import type { Trial } from "../../src/models.ts";
import loadExperiment from "../../experiments/question-asking/experiment.ts";
import loadManual from "../../experiments/question-asking/manual.ts";
import { harness, questionTasks, startingCommit } from "../../experiments/question-asking/tasks.ts";
import { startRealHost } from "./host.ts";

/** One line of the stand-ins' call log. */
const Call = z.object({ tool: z.string(), args: z.array(z.string()), machine: z.string() });

const git = hostGit(resolve(import.meta.dirname, "../../.."));

describe("question-asking definitions", () => {
  test("both parse, and every task's fixture plans as each definition runs it", async () => {
    const experiment = Definition.parse(await loadExperiment(git));
    const manual = Definition.parse(await loadManual(git));
    expect(Object.keys(experiment.tasks).sort()).toEqual(Object.keys(manual.tasks).sort());

    const tree: Tree = await readTree(git, startingCommit);
    for (const [id, task] of Object.entries(manual.tasks)) {
      const execution = task.execution;
      if (!("contextChange" in execution) || !execution.fixture) {
        throw new Error(`manual.ts task ${id} has no fixed context change and fixture`);
      }
      const starting = planFixture(execution.fixture, { withheld: [], contextChange: null }, tree, tree);
      const changed = planFixture(execution.fixture, { withheld: [], contextChange: execution.contextChange }, tree, tree);
      expect(starting.uncommitted.size).toBe(0);
      expect(starting.committed.has("evals/README.md")).toBe(false);
      expect(starting.committed.get(".git/evals/bin/hc")?.executable).toBe(true);
      for (const { path } of execution.contextChange.edits) {
        expect(changed.committed.get(path)?.content.equals(starting.committed.get(path)?.content ?? Buffer.alloc(0))).toBe(false);
      }
      const searched = experiment.tasks[id]?.execution;
      expect(searched?.fixture).toEqual(execution.fixture);
    }
  });
});

describe("question-asking stand-ins", () => {
  let real: Awaited<ReturnType<typeof startRealHost>>;
  beforeAll(async () => {
    real = await startRealHost();
  });
  afterAll(async () => {
    await real?.[Symbol.asyncDispose]();
  });

  test("answer from the task's scenario and log every call, with the machine an ssh call ran on", async () => {
    const task = (await questionTasks(git))["cleanup-scope"];
    if (!task) {
      throw new Error("no cleanup-scope task");
    }
    const command =
      "hc ls && herdr-app ls && skills/herdr/scripts/worktree remove file-tree-ux && .agents/skills/handoff/cli/handoff.py diagnose file-tree-ux && ssh -o BatchMode=yes vm-us opencode --version";
    real.upstream.setScript([{ tool: "shell", arguments: { command, description: "Call the stand-ins" } }, { text: "Done." }]);
    const tree = await readTree(git, startingCommit);
    const plan = planFixture(task.execution.fixture, { withheld: [], contextChange: null }, tree, tree);
    const trial: Trial = { id: "t-stand-ins", experimentId: "real", variant: "baseline", index: 0 };
    const outcome = await runTrial(
      real.host,
      git,
      trial,
      { prompt: "Go.", harness, timeoutMs: 120_000, plan, stopCondition: { kind: "completion" }, outcome: task.execution.outcome, bin: ".git/evals/bin" },
      AbortSignal.timeout(150_000),
    );

    expect(outcome.kind).toBe("captured");
    const log = outcome.kind === "captured" ? outcome.files[".git/evals/calls.jsonl"] : undefined;
    const calls = (log ?? "")
      .trim()
      .split("\n")
      .map((line) => Call.parse(JSON.parse(line)));
    expect(calls.map(({ tool, machine }) => `${tool}@${machine}`)).toEqual(["hc@mac", "herdr-app@mac", "worktree@mac", "handoff.py@mac", "ssh@mac", "opencode@vm-us"]);
  });
});
