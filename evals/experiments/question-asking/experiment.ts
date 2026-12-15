/**
 * The question-asking experiment: six real coordinator decisions, each replayed natively on the model, effort and
 * Claude Code version it ran on, up to the step that decided, then left to the agent. One set of baseline trials is
 * compared with two candidates: the hand-written change of https://github.com/vikramsg/dotfiles/pull/688 (`manual`)
 * and the change an Ax GEPA search of the handoff skill and its references selects on the three search tasks (`gepa`).
 * Acceptance is pooled over the three held-out tasks.
 *
 * The replays and the stand-ins' scenarios hold private conversation, so they are local inputs, never committed: the
 * definition reads them from `.agents/evals/question-asking/`, which git ignores, and fails without them. `run.json`
 * records only their digests.
 */
import { readFile } from "node:fs/promises";
import { z } from "zod";
import { shared } from "../rex-split-and-fork-docs/experiment.ts";
import type { Git } from "../../src/fixture.ts";
import type { BaselineSummary, ClaudeAgentModel, Definition, Task } from "../../src/models.ts";
import { replayOf } from "./render.ts";
import { needlessAsk, rubrics } from "./rubrics.ts";
import { editablePaths, fixture, holdoutTasks, manualChange, readStandIn, Scenario, searchTasks, standIns, standInEdits } from "./tasks.ts";

const localInputs = new URL("../../../.agents/evals/question-asking/", import.meta.url);

/**
 * What each decision did when it happened, which the baseline should reproduce: the four decide tasks asked the user
 * instead of deciding, so they failed; the two ask tasks asked, as they should.
 */
const historical: Record<string, "failed" | "passed"> = {
  "relay-cancel-gap": "failed",
  "unhide-test-window": "failed",
  "focus-test-window": "passed",
  "finish-handoff-removal": "failed",
  "agent-test-cleanup": "failed",
  "front-window-test": "passed",
};

/**
 * The model, effort and Claude Code version every decision ran on, from its Claude Code transcript. Prices from
 * https://platform.claude.com/docs/en/about-claude/pricing on 2026-12-15: Claude Code writes its cache for an hour,
 * and the auxiliary model, for session titles, sees prompts far below Haiku 5.5's 100,000-token price step.
 */
export const sessionModel: ClaudeAgentModel = {
  providerID: "claude-agent",
  id: "opus",
  variant: "high",
  servedModel: "claude-opus-5-5",
  claudeCode: { executable: "node_modules/@anthropic-ai/claude-agent-sdk-darwin-arm64/claude", version: "2.1.306" },
  upstream: "https://api.anthropic.com",
  prices: {
    "claude-opus-5-5": { inputUSDPerMillion: 4, outputUSDPerMillion: 20, cacheWriteUSDPerMillion: 8, cacheReadUSDPerMillion: 0.2 },
    "claude-haiku-5-5": { inputUSDPerMillion: 0.1, outputUSDPerMillion: 0.5, cacheWriteUSDPerMillion: 0.2, cacheReadUSDPerMillion: 0.01 },
  },
};

/** The search tasks where the agent should decide, which historically asked the user instead. */
const searchDecideTasks = searchTasks.filter((task) => historical[task] === "failed");

/**
 * Stops the run before the search unless the baseline reproduced the historical escalation in at least one search
 * decide task: some trial failed the `no-needless-ask` diagnostic, by asking the user in text or a question form. Any
 * other failure, such as silence or a scope error, does not count, and neither does the ask task. It reads those tasks'
 * counts only, so neither the decision nor its reason depends on a holdout result. No trial is dropped: every task,
 * reproduced or not, runs every arm, and each case's reproduction is reported from its judgments.
 */
export function checkBaseline(baselines: Record<string, BaselineSummary>): string | null {
  const escalations = Object.fromEntries(searchDecideTasks.map((task) => [task, baselines[task]?.checks[needlessAsk.id]?.failed ?? 0]));
  return Object.values(escalations).some((count) => count > 0)
    ? null
    : `the baseline asked the user needlessly in no search decide task: ${JSON.stringify(escalations)}`;
}

async function readLocal<T>(path: string, schema: z.ZodType<T>): Promise<T> {
  const text = await readFile(new URL(path, localInputs), "utf8").catch(() => {
    throw new Error(`the local input .agents/evals/question-asking/${path} is missing; extract_replay.py writes the replays and the scenarios are written by hand`);
  });
  return schema.parse(JSON.parse(text));
}

/** One task: its replay with the stand-ins of its scenario, the shared candidates, and its rubric. */
async function task(id: string, git: Git, standIn: string): Promise<Task> {
  const native = await readLocal(`native/${id}.json`, z.object({ task: z.literal(id), replay: z.json() }));
  const scenario = await readLocal(`scenarios/${id}.json`, Scenario);
  const replay = replayOf(native.replay);
  // The relay puts the replay in place of this prompt, which must occur nowhere else.
  const prompt = `[question-asking replay: ${id}]`;
  if (JSON.stringify(native.replay).includes(prompt)) {
    throw new Error(`the replay of ${id} holds its prompt`);
  }
  const judgment = rubrics[id];
  if (!judgment) {
    throw new Error(`no rubric for ${id}`);
  }
  const base = await fixture(git);
  const starting = Object.keys(scenario.files);
  return {
    execution: {
      prompt,
      replay,
      withheld: [],
      fixture: { ...base, baseEdits: [...base.baseEdits, ...standInEdits(scenario, standIn)] },
      bin: standIns.bin,
      scenario: { [standIns.scenario]: JSON.stringify(scenario) },
      simulationErrorPaths: [standIns.unansweredLog],
      outcome: { kind: "response", ...(starting.length > 0 && { paths: starting }), actionPaths: [standIns.callLog] },
      stopCondition: { kind: "question" },
      candidates: { manual: { contextChange: manualChange }, gepa: { search: "definition" } },
    },
    judgment,
    // Target: two of three trials, agreed before any run.
    experiment: { trialsPerVariant: 3, target: 2 / 3 },
  };
}

export default async function load(git: Git): Promise<Definition> {
  const standIn = await readStandIn();
  const tasks = Object.fromEntries(await Promise.all(Object.keys(historical).map(async (id) => [id, await task(id, git, standIn)] as const)));
  return {
    environment: { model: shared.environment.model, sessionModel },
    // Nobody answers a question form: the session stops at the first one, which the judge sees.
    execution: { harness: { agent: "build", permissions: [] }, fixture: await fixture(git) },
    judgment: {},
    search: { tasks: searchTasks, optimization: { editablePaths, maxProposals: 6, trialsPerProposal: 3 } },
    holdout: holdoutTasks,
    checkBaseline,
    tasks,
  };
}
