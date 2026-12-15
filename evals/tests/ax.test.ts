import { describe, expect, test } from "vitest";
import { z } from "zod";
import { optimizeContext } from "../src/ax.ts";
import { startRelay } from "../src/relay.ts";
import { startFakeUpstream } from "./real/fake-upstream.ts";
import type { SearchDeps } from "../src/ax.ts";
import type { ContextOptimization, ContextScore, Model, Proposal } from "../src/models.ts";

const model: Pick<Model, "id" | "variant" | "price"> = { id: "gpt-6.2-sol", variant: "high", price: { inputUSDPerMillion: 2, outputUSDPerMillion: 10 } };
const search = { tasks: [{ id: "review", prompt: "Review this change." }], model };
const optimization: ContextOptimization = {
  editablePaths: ["REVIEW.md"],
  maxProposals: 2,
  trialsPerProposal: 2,
};
const contexts = [{ path: "REVIEW.md", content: "- Coding\n" }];

/**
 * A fake optimizer model answering with the JSON object Ax asks for: feedback summaries, and proposals from `proposals`
 * in order. Each call reports 1,000 input and 100 output tokens. `status` gives a call's HTTP status by call number.
 */
function fakeModel(proposals: Array<string>, status: (call: number) => number = () => 200) {
  const calls: Array<string> = [];
  const fetch: typeof globalThis.fetch = async (_input, init) => {
    const body = String(init?.body);
    calls.push(body);
    const text = JSON.stringify(body.includes("`newValue`") ? { newValue: proposals.shift() ?? "- Coding\n" } : { feedbackSummary: "Reviews miss the point." });
    const response = { id: "r", object: "response", created_at: 1, model: "gpt-6.2-sol", status: "completed", output: [{ type: "message", id: "m", role: "assistant", status: "completed", content: [{ type: "output_text", text, annotations: [] }] }], usage: { input_tokens: 1000, output_tokens: 100 } };
    return new Response(JSON.stringify(response), { status: status(calls.length), headers: { "content-type": "application/json" } });
  };
  return { calls, fetch };
}

/** Search deps whose trials pass when `passes` says so, recording every evaluation and every billed cost. */
function fakeDeps(model: ReturnType<typeof fakeModel>, passes: (proposal: Proposal | null, slot: number) => boolean, overrides: Partial<SearchDeps> = {}) {
  const seen = { evaluated: [] as Array<{ id: string; slots: Array<number>; tasks: Array<string> }>, spent: [] as Array<number> };
  const deps: SearchDeps = {
    model: { url: "http://relay.invalid/v1", token: "token", fetch: model.fetch },
    admit: () => true,
    spend: (costUSD) => seen.spent.push(costUSD),
    taskPaths: ["bin/tool"],
    evaluate: async (proposal, examples): Promise<ContextScore> => {
      seen.evaluated.push({ id: proposal?.id ?? "starting", slots: examples.map(({ slot }) => slot), tasks: examples.map(({ task }) => task) });
      const feedback = examples.map(({ task, slot }) => ({ trialId: `${task}-${slot}`, passed: passes(proposal, slot), response: "A review.", reasons: passes(proposal, slot) ? [] : ["It missed the point."] }));
      return { kind: "scored", feedback, costUSD: 0.5 };
    },
    ...overrides,
  };
  return { deps, seen };
}

/** The answer format an optimizer model request asks for. */
const AnswerFormat = z.object({ text: z.object({ format: z.object({ type: z.string() }) }) });

const textOf = (proposal: Proposal | null) => (proposal?.contextChange.edits[0]?.kind === "modify" ? proposal.contextChange.edits[0].replace : "");

describe("optimizeContext", () => {
  test("runs each distinct text once per slot and selects the best generated edit that beats the starting text, first on ties", async () => {
    const model = fakeModel(["- Coding\n- Name what to cut.\n", "- Coding\n- Ask who reads it.\n"]);
    const { deps, seen } = fakeDeps(model, (proposal, slot) => proposal !== null && slot === 0);
    const result = await optimizeContext(optimization, search, contexts, deps);

    expect(seen.evaluated.map(({ id, slots }) => ({ id, slots }))).toEqual([
      { id: "starting", slots: [0, 1] },
      { id: "p1", slots: [0, 1] },
      { id: "p2", slots: [0, 1] },
    ]);
    expect(result.starting.score).toBe(0);
    expect(result.proposals.map(({ proposal, score }) => [proposal.id, textOf(proposal), score])).toEqual([
      // Ax trims the text it generates.
      ["p1", "- Coding\n- Name what to cut.", 0.5],
      ["p2", "- Coding\n- Ask who reads it.", 0.5],
    ]);
    expect(result.selectedChange).toEqual(result.proposals[0]?.proposal.contextChange);
    expect(result.cost).toEqual({ searchUSD: 1.5, optimizerUSD: model.calls.length * 0.003, trials: 6, optimizerCalls: model.calls.length });
    expect(seen.spent.every((cost) => cost === 0.003)).toBe(true);
  });

  test("selects nothing when no proposal scores strictly higher than the starting text", async () => {
    const model = fakeModel(["- Coding\n- Name what to cut.\n", "- Coding\n- Ask who reads it.\n"]);
    const { deps } = fakeDeps(model, (_proposal, slot) => slot === 0);
    const result = await optimizeContext(optimization, search, contexts, deps);

    expect(result.starting.score).toBe(0.5);
    expect(result.proposals.map(({ score }) => score)).toEqual([0.5, 0.5]);
    expect(result.selectedChange).toBeNull();
  });

  test("stops at the first proposal that passes every search trial: no trial or optimizer model call starts after it", async () => {
    const model = fakeModel(["- Coding\n- Name what to cut.\n", "- Coding\n- Ask who reads it.\n"]);
    const { deps, seen } = fakeDeps(model, (proposal) => proposal !== null);
    const result = await optimizeContext({ ...optimization, maxProposals: 4 }, search, contexts, deps);

    expect(seen.evaluated.map(({ id }) => id)).toEqual(["starting", "p1"]);
    // The feedback summary and the proposal that produced p1.
    expect(model.calls.length).toBe(2);
    expect(result.cost.optimizerCalls).toBe(2);
    expect(result.selectedChange).toEqual(result.proposals[0]?.proposal.contextChange);
  });

  test("proposes nothing when the starting text passes every search trial", async () => {
    const model = fakeModel(["- Coding\n- Name what to cut.\n"]);
    const { deps, seen } = fakeDeps(model, () => true);
    const result = await optimizeContext(optimization, search, contexts, deps);

    expect(seen.evaluated.map(({ id }) => id)).toEqual(["starting"]);
    expect(model.calls.length).toBe(0);
    expect(result).toMatchObject({ starting: { score: 1 }, proposals: [], selectedChange: null });
  });

  test("searches several tasks at once: each task's trial slot is one example, run once per distinct text", async () => {
    const model = fakeModel(["- Coding\n- Name what to cut.\n"]);
    const { deps, seen } = fakeDeps(model, (proposal) => proposal !== null);
    const tasks = [
      { id: "a", prompt: "Review a." },
      { id: "b", prompt: "Review b." },
      { id: "c", prompt: "Review c." },
    ];
    const result = await optimizeContext({ ...optimization, maxProposals: 1, trialsPerProposal: 1 }, { tasks, model: search.model }, contexts, deps);

    expect(seen.evaluated.map(({ id, tasks: evaluated, slots }) => ({ id, tasks: evaluated, slots }))).toEqual([
      { id: "starting", tasks: ["a", "b", "c"], slots: [0, 0, 0] },
      { id: "p1", tasks: ["a", "b", "c"], slots: [0, 0, 0] },
    ]);
    expect(result.proposals.map(({ score }) => score)).toEqual([1]);
    expect(result.starting.feedback.map(({ trialId }) => trialId)).toEqual(["a-0", "b-0", "c-0"]);
  });

  test("refuses a proposal that names a file of the task's change and selects nothing when no valid edit is left", async () => {
    const model = fakeModel(Array.from({ length: 4 }, () => "- Coding\n- Check bin/tool/README.md.\n"));
    const { deps, seen } = fakeDeps(model, () => false);
    const result = await optimizeContext(optimization, search, contexts, deps);

    expect(seen.evaluated.map(({ id }) => id)).toEqual(["starting"]);
    expect(result.rejected.length).toBeGreaterThan(0);
    expect(result).toMatchObject({ proposals: [], selectedChange: null });
  });

  test("asks the optimizer model for a JSON object under a strict schema, so a multi-line proposal keeps its line breaks", async () => {
    const model = fakeModel(["- Coding\n- Name what to cut.\n"]);
    const { deps } = fakeDeps(model, () => false);
    const result = await optimizeContext({ ...optimization, maxProposals: 1 }, search, contexts, deps);

    expect(model.calls.every((body) => AnswerFormat.parse(JSON.parse(body)).text.format.type === "json_schema")).toBe(true);
    expect(result.proposals.map(({ proposal }) => textOf(proposal))).toEqual(["- Coding\n- Name what to cut."]);
  });

  test("stops at an incomplete search score: no trial or model call starts after it, and the search fails", async () => {
    const model = fakeModel(["- Coding\n- Name what to cut.\n", "- Coding\n- Ask who reads it.\n"]);
    const { deps, seen } = fakeDeps(model, () => false, {
      evaluate: async (proposal, examples) => {
        seen.evaluated.push({ id: proposal?.id ?? "starting", slots: examples.map(({ slot }) => slot), tasks: [] });
        return proposal ? { kind: "incomplete", errors: ["t1: the judge failed"], costUSD: 0.5 } : { kind: "scored", costUSD: 0.5, feedback: examples.map(({ slot }) => ({ trialId: `t${slot}`, passed: false, response: "r", reasons: [] })) };
      },
    });
    await expect(optimizeContext(optimization, search, contexts, deps)).rejects.toThrow(/incomplete: t1: the judge failed/);
    // The feedback summary and the proposal that produced p1; nothing after p1's incomplete score.
    expect(seen.evaluated.map(({ id }) => id)).toEqual(["starting", "p1"]);
    expect(model.calls.length).toBe(2);
  });

  test("fails when evaluating a proposal rejects or an optimizer call throws, without starting more work", async () => {
    const model = fakeModel(["- Coding\n- Name what to cut.\n", "- Coding\n- Ask who reads it.\n"]);
    const rejecting = fakeDeps(model, () => false, {
      evaluate: async (proposal, examples) => {
        rejecting.seen.evaluated.push({ id: proposal?.id ?? "starting", slots: examples.map(({ slot }) => slot), tasks: [] });
        if (proposal) {
          throw new Error("could not write judgments.json");
        }
        return { kind: "scored", costUSD: 0.5, feedback: examples.map(({ slot }) => ({ trialId: `t${slot}`, passed: false, response: "r", reasons: [] })) };
      },
    });
    await expect(optimizeContext(optimization, search, contexts, rejecting.deps)).rejects.toThrow(/could not write judgments.json/);
    expect(rejecting.seen.evaluated.map(({ id }) => id)).toEqual(["starting", "p1"]);
    expect(model.calls.length).toBe(2);

    let calls = 0;
    const throwing = fakeDeps(fakeModel([]), () => false, {
      model: {
        url: "http://relay.invalid/v1",
        token: "token",
        fetch: async () => {
          calls += 1;
          throw new Error("connection reset");
        },
      },
    });
    await expect(optimizeContext(optimization, search, contexts, throwing.deps)).rejects.toThrow(/connection reset/);
    expect(calls).toBe(1);
    expect(throwing.seen.evaluated.map(({ id }) => id)).toEqual(["starting"]);
  });

  test("fails on a failed optimizer model call and on a spent budget, without starting more work", async () => {
    const failing = fakeModel(["- Coding\n- Name what to cut.\n"], (call) => (call === 1 ? 500 : 200));
    const failed = fakeDeps(failing, () => false);
    await expect(optimizeContext(optimization, search, contexts, failed.deps)).rejects.toThrow(/HTTP 500/);
    expect(failing.calls.length).toBe(1);
    expect(failed.seen.evaluated.map(({ id }) => id)).toEqual(["starting"]);

    let spent = 0;
    const budgeted = fakeModel(["- Coding\n- Name what to cut.\n"]);
    const overBudget = fakeDeps(budgeted, () => false, { admit: () => spent < 0.005, spend: (costUSD) => void (spent += costUSD) });
    await expect(optimizeContext(optimization, search, contexts, overBudget.deps)).rejects.toThrow(/budget was spent/);
    // Two calls are admitted under the threshold; the third would start past it.
    expect(budgeted.calls.length).toBe(2);
    expect(overBudget.seen.evaluated.map(({ id }) => id)).toEqual(["starting"]);
  });

  test("optimizer model calls reach the model through the relay with the real key, a parsed answer and no sampling settings", async () => {
    await using upstream = await startFakeUpstream(model.id);
    await using relay = await startRelay({ responses: { upstream: upstream.url, model: model.id, apiKey: "real-key" }, maxRequestsPerToken: 10 });
    upstream.setScript([{ text: JSON.stringify({ feedbackSummary: "Reviews miss the point." }) }, { text: JSON.stringify({ newValue: "- Coding\n- Name what to cut." }) }]);
    const { deps } = fakeDeps(fakeModel([]), () => false, { model: { url: relay.url, token: relay.issueToken(), fetch } });
    const result = await optimizeContext({ ...optimization, maxProposals: 1 }, search, contexts, deps);

    expect(result.proposals.map(({ proposal }) => textOf(proposal))).toEqual(["- Coding\n- Name what to cut."]);
    expect(upstream.requests.length).toBe(2);
    for (const request of upstream.requests) {
      expect(request.headers["api-key"]).toBe("real-key");
      expect(request.headers.authorization).toBeUndefined();
      expect(request.body).toMatchObject({ model: model.id, stream: false, reasoning: { effort: "high" } });
      expect(request.body).not.toHaveProperty("temperature");
      expect(request.body).not.toHaveProperty("top_p");
    }
  });
});
