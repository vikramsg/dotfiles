import { describe, expect, test } from "vitest";
import { z } from "zod";
import { optimizeContext } from "../src/ax.ts";
import { Secret } from "../src/credentials.ts";
import { applyEdits } from "../src/fixture.ts";
import { startFakeUpstream } from "./real/fake-upstream.ts";
import type { SearchDeps } from "../src/ax.ts";
import { ContextChange, ContextOptimization } from "../src/models.ts";
import type { ContextScore, Model, Proposal } from "../src/models.ts";
import { bindResponses } from "../src/provider-auth.ts";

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
  return fakeResponses(
    (body) => body.includes("`newValue`") ? { newValue: proposals.shift() ?? "- Coding\n" } : { feedbackSummary: "Reviews miss the point." },
    status,
  );
}

function fakeResponses(reply: (body: string) => object, status: (call: number) => number = () => 200, responseFields: object = {}) {
  const calls: Array<string> = [];
  const fetch: typeof globalThis.fetch = async (_input, init) => {
    const body = String(init?.body);
    calls.push(body);
    const text = JSON.stringify(reply(body));
    const response = { id: "r", object: "response", created_at: 1, model: "gpt-6.2-sol", status: "completed", output: [{ type: "message", id: "m", role: "assistant", status: "completed", content: [{ type: "output_text", text, annotations: [] }] }], usage: { input_tokens: 1000, output_tokens: 100 }, ...responseFields };
    return new Response(JSON.stringify(response), { status: status(calls.length), headers: { "content-type": "application/json" } });
  };
  return { calls, fetch };
}

/**
 * Search deps whose trials pass the fraction of required checks `score` gives, `true` for all and `false` for none,
 * recording every evaluation and every billed cost. A trial passes only when it passes all of them.
 */
function fakeDeps(model: ReturnType<typeof fakeModel>, score: (proposal: Proposal | null, slot: number) => number | boolean, overrides: Partial<SearchDeps> = {}) {
  const seen = { evaluated: [] as Array<{ id: string; slots: Array<number>; tasks: Array<string> }>, spent: [] as Array<number> };
  const deps: SearchDeps = {
    model: { url: "http://azure.invalid/v1", fetch: model.fetch },
    admit: () => true,
    spend: (costUSD) => seen.spent.push(costUSD),
    taskPaths: ["bin/tool"],
    evaluate: async (proposal, examples): Promise<ContextScore> => {
      seen.evaluated.push({ id: proposal?.id ?? "starting", slots: examples.map(({ slot }) => slot), tasks: examples.map(({ task }) => task) });
      const feedback = examples.map(({ task, slot }) => {
        const trialScore = Number(score(proposal, slot));
        return { trialId: `${task}-${slot}`, passed: trialScore === 1, score: trialScore, response: "A review.", reasons: trialScore === 1 ? [] : ["It missed the point."] };
      });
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

  test("updates an empty editable file while preserving its executable bit", async () => {
    const model = fakeModel(["- Name what to cut.\n"]);
    const { deps } = fakeDeps(model, (proposal, slot) => proposal !== null && slot === 0);
    const result = await optimizeContext({ ...optimization, maxProposals: 1 }, search, [{ path: "REVIEW.md", content: "" }], deps);

    const change = ContextChange.parse(result.selectedChange);
    const changed = applyEdits(new Map([["REVIEW.md", { content: Buffer.from(""), executable: true }]]), change.edits);
    expect(changed.get("REVIEW.md")?.content.toString()).toBe("- Name what to cut.");
    expect(changed.get("REVIEW.md")?.executable).toBe(true);
  });

  test("selects nothing when no proposal scores strictly higher than the starting text", async () => {
    const model = fakeModel(["- Coding\n- Name what to cut.\n", "- Coding\n- Ask who reads it.\n"]);
    const { deps } = fakeDeps(model, (_proposal, slot) => slot === 0);
    const result = await optimizeContext(optimization, search, contexts, deps);

    expect(result.starting.score).toBe(0.5);
    expect(result.proposals.map(({ score }) => score)).toEqual([0.5, 0.5]);
    expect(result.selectedChange).toBeNull();
  });

  test("shows GEPA the fraction of required checks each trial passed and selects the proposal that passes the most, though no trial passes them all", async () => {
    const model = fakeModel(["- Coding\n- Name what to cut.\n", "- Coding\n- Ask who reads it.\n"]);
    // Required checks passed out of three, by slot.
    const { deps, seen } = fakeDeps(model, (proposal, slot) => ((textOf(proposal).includes("cut") ? [1, 2] : textOf(proposal).includes("reads") ? [2, 2] : [0, 1])[slot] ?? 0) / 3);
    const result = await optimizeContext(optimization, search, contexts, deps);

    expect(seen.evaluated.map(({ id }) => id)).toEqual(["starting", "p1", "p2"]);
    expect(result.starting.score).toBe(1 / 6);
    expect(result.proposals.map(({ proposal, score }) => [proposal.id, score])).toEqual([["p1", 0.5], ["p2", 2 / 3]]);
    expect([...result.starting.feedback, ...result.proposals.flatMap(({ feedback }) => feedback)].some((trial) => trial.passed)).toBe(false);
    expect(result.selectedChange).toEqual(result.proposals[1]?.proposal.contextChange);
    // The feedback summary and the proposal both see the starting text's scores of 0 and 1/3.
    expect(model.calls[0]).toContain(`\\"score\\": ${1 / 3}`);
    expect(model.calls[1]).toContain(`\\"score\\": ${1 / 3}`);
  });

  test.each([
    { name: "keeps the first of tied proposals", starting: [0, 0, 0], selected: 0 },
    { name: "selects nothing when proposals tie with the starting text", starting: [3, 2, 1], selected: undefined },
  ])("$name, though their fractional means differ after summation", async ({ starting, selected }) => {
    const model = fakeModel(["- Coding\n- Name what to cut.\n", "- Coding\n- Ask who reads it.\n"]);
    // Required checks passed out of ten, by slot: every context averages 0.2 except a starting text of zeros.
    const { deps } = fakeDeps(model, (proposal, slot) => ((textOf(proposal).includes("cut") ? [3, 2, 1] : textOf(proposal).includes("reads") ? [1, 2, 3] : starting)[slot] ?? 0) / 10);
    const result = await optimizeContext({ ...optimization, trialsPerProposal: 3 }, search, contexts, deps);

    expect(result.proposals.map(({ proposal }) => proposal.id)).toEqual(["p1", "p2"]);
    expect(result.selectedChange).toEqual(selected === undefined ? null : result.proposals[selected]?.proposal.contextChange);
  });

  test("does not stop at a proposal that passes some required checks of every trial, only once every trial passes them all", async () => {
    const model = fakeModel(["- Coding\n- Name what to cut.\n", "- Coding\n- Ask who reads it.\n", "- Coding\n- Unneeded.\n"]);
    // Required checks passed out of three, by slot.
    const { deps, seen } = fakeDeps(model, (proposal, slot) => ((textOf(proposal).includes("cut") ? [3, 2] : textOf(proposal).includes("reads") ? [3, 3] : [2, 2])[slot] ?? 0) / 3);
    const result = await optimizeContext({ ...optimization, maxProposals: 4 }, search, contexts, deps);

    expect(seen.evaluated.map(({ id }) => id)).toEqual(["starting", "p1", "p2"]);
    expect(result.proposals.map(({ proposal }) => proposal.id)).toEqual(["p1", "p2"]);
    expect(result.proposals[0]?.score).toBeCloseTo(5 / 6);
    expect(result.proposals[1]?.score).toBe(1);
    expect(result.selectedChange).toEqual(result.proposals[1]?.proposal.contextChange);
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
        return proposal ? { kind: "incomplete", errors: ["t1: the judge failed"], costUSD: 0.5 } : { kind: "scored", costUSD: 0.5, feedback: examples.map(({ slot }) => ({ trialId: `t${slot}`, passed: false, score: 0, response: "r", reasons: [] })) };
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
        return { kind: "scored", costUSD: 0.5, feedback: examples.map(({ slot }) => ({ trialId: `t${slot}`, passed: false, score: 0, response: "r", reasons: [] })) };
      },
    });
    await expect(optimizeContext(optimization, search, contexts, rejecting.deps)).rejects.toThrow(/could not write judgments.json/);
    expect(rejecting.seen.evaluated.map(({ id }) => id)).toEqual(["starting", "p1"]);
    expect(model.calls.length).toBe(2);

    let calls = 0;
    const throwing = fakeDeps(fakeModel([]), () => false, {
      model: {
        url: "http://azure.invalid/v1",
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

  test("optimizer model calls reach the model with its key in `api-key`, a parsed answer and no sampling settings", async () => {
    await using upstream = await startFakeUpstream(model.id);
    upstream.setScript([{ text: JSON.stringify({ feedbackSummary: "Reviews miss the point." }) }, { text: JSON.stringify({ newValue: "- Coding\n- Name what to cut." }) }]);
    const transport = await bindResponses(
      { ...model, providerID: "azure", upstream: upstream.url.href, providerSettings: {}, modelSettings: {} },
      async () => Secret.parse("real-key"),
      fetch,
    );
    const { deps } = fakeDeps(fakeModel([]), () => false, { model: transport });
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

const addBullet = (content: string, section = "Guidelines") => ({ type: "ADD", section, content });

function fakeAce(deltas: Array<unknown>, status?: (call: number) => number) {
  return fakeResponses((body) => {
    if (body.includes("`errorIdentification`")) {
      return {
        reasoning: "Compare the review with external feedback.",
        errorIdentification: "The review misses a useful point.",
        rootCauseAnalysis: "The guidance is too broad.",
        correctApproach: "Make reviews actionable.",
        keyInsight: "Point out concrete improvements.",
        bulletTags: "[]",
      };
    }
    expect(body).toContain("`operations`");
    return { reasoning: "Keep feedback actionable.", operations: JSON.stringify(deltas.shift() ?? []) };
  }, status);
}

describe("optimizeContext with ACE", () => {
  const ace = { maxEpochs: 1, maxReflectorRounds: 1 };
  const config = ContextOptimization.parse({ ...optimization, optimizer: "ace", ace });
  test("feeds the exact blind feedback to the reflector and scores the final newly curated playbook", async () => {
    const first = "Name the reader.";
    const final = "Point out what the reader can do.";
    const optimizer = fakeAce([[addBullet(first)], [{ type: "UPDATE", section: "Guidelines", content: final }]]);
    const { deps, seen } = fakeDeps(optimizer, (proposal, slot) => textOf(proposal).includes(final) || (textOf(proposal).includes(first) && slot === 1));
    const result = await optimizeContext(config, search, contexts, deps);

    expect(seen.evaluated.map(({ id, slots }) => [id, slots])).toEqual([["starting", [0, 1]], ["p1", [0, 1]], ["p2", [0, 1]]]);
    expect(optimizer.calls).toHaveLength(4);
    expect(optimizer.calls[0]).toContain("A review.");
    expect(optimizer.calls[0]).toContain("It missed the point.");
    expect(optimizer.calls[0]).toContain("Metric score: 0");
    expect(optimizer.calls[2]).toContain("Metric score: 1");
    expect(result.proposals.map(({ proposal, score }) => [textOf(proposal), score])).toEqual([
      [`- Coding\n\n## Learned guidance\n\n### Guidelines\n\n- ${first}\n`, 0.5],
      [`- Coding\n\n## Learned guidance\n\n### Guidelines\n\n- ${final}\n`, 1],
    ]);
    expect(result.selectedChange).toEqual(result.proposals[1]?.proposal.contextChange);
    expect(result.cost).toEqual({ searchUSD: 1.5, optimizerUSD: 0.012, trials: 6, optimizerCalls: 4 });
    expect(seen.spent).toEqual([0.003, 0.003, 0.003, 0.003]);
  });

  test("gives the reflector the fraction of required checks each trial passed and selects the proposal that passes the most, though no trial passes them all", async () => {
    const first = "Name the reader.";
    const final = "Point out what the reader can do.";
    const optimizer = fakeAce([[addBullet(first)], [{ type: "UPDATE", section: "Guidelines", content: final }]]);
    // Required checks passed out of three, by slot.
    const checks = (proposal: Proposal | null) => (textOf(proposal).includes(final) ? [1, 2] : textOf(proposal).includes(first) ? [2, 2] : [1, 1]);
    const { deps, seen } = fakeDeps(optimizer, (proposal, slot) => (checks(proposal)[slot] ?? 0) / 3);
    const result = await optimizeContext(config, search, contexts, deps);

    expect(seen.evaluated.map(({ id }) => id)).toEqual(["starting", "p1", "p2"]);
    // The reflector sees the starting text's first trial, then the first proposal's second trial.
    expect(optimizer.calls[0]).toContain(`Metric score: ${1 / 3}`);
    expect(optimizer.calls[2]).toContain(`Metric score: ${2 / 3}`);
    expect(result.starting.score).toBe(1 / 3);
    expect(result.proposals.map(({ proposal, score }) => [proposal.id, score])).toEqual([["p1", 2 / 3], ["p2", 0.5]]);
    expect(result.selectedChange).toEqual(result.proposals[0]?.proposal.contextChange);
  });

  test("shows each task's actual prompt and the starting guidance to both ACE teachers", async () => {
    const reviewTests = { id: "review-tests", prompt: "Review the change for test coverage." };
    const reviewDocs = { id: "review-docs", prompt: "Review the change for missing documentation." };
    const startingText = "# Review checklist\n\nCheck whether the change meets its stated requirements.\n";
    const optimizer = fakeAce([[addBullet("Name the reader.")]]);
    const { deps } = fakeDeps(optimizer, () => false);
    const result = await optimizeContext(
      { ...config, trialsPerProposal: 1 },
      { ...search, tasks: [reviewTests, reviewDocs] },
      [{ path: "REVIEW.md", content: startingText }],
      deps,
    );

    expect(optimizer.calls).toHaveLength(4);
    for (const [index, call] of optimizer.calls.entries()) {
      const [task, other] = index < 2 ? [reviewTests, reviewDocs] as const : [reviewDocs, reviewTests] as const;
      expect(call).toContain(task.prompt);
      expect(call).not.toContain(other.prompt);
      expect(call).toContain("# Review checklist");
      expect(call).toContain("Check whether the change meets its stated requirements.");
    }
    expect(result.proposals.map(({ proposal }) => textOf(proposal))).toEqual([
      `${startingText}\n## Learned guidance\n\n### Guidelines\n\n- Name the reader.\n`,
    ]);
  });

  test.each([false, true])("halts before further model calls at the proposal cap or a perfect score (perfect: %s)", async (perfect) => {
    const optimizer = fakeAce([[addBullet("Name the reader.")], [addBullet("An unneeded follow-up.")]]);
    const { deps, seen } = fakeDeps(optimizer, (proposal, slot) => proposal !== null && (perfect || slot === 0));
    const result = await optimizeContext({ ...config, maxProposals: perfect ? 2 : 1 }, search, contexts, deps);

    expect(seen.evaluated.map(({ id }) => id)).toEqual(["starting", "p1"]);
    expect(optimizer.calls).toHaveLength(2);
    expect(result.proposals.map(({ score }) => score)).toEqual([perfect ? 1 : 0.5]);
  });

  test("uses cached feedback from the previous valid text when a curated playbook names a forbidden path", async () => {
    const first = "Name the reader.";
    const forbidden = "Check bin/tool/README.md.";
    const optimizer = fakeAce([[addBullet(first)], [addBullet(forbidden)], [{ type: "REMOVE", section: "Guidelines" }]]);
    const { deps, seen } = fakeDeps(optimizer, (proposal, slot) => proposal !== null && slot === 0);
    const result = await optimizeContext(ContextOptimization.parse({ ...config, ace: { ...ace, maxEpochs: 2 } }), search, contexts, deps);

    expect(optimizer.calls[4]).toContain("Metric score: 1");
    expect(optimizer.calls[4]).toContain(first);
    expect(optimizer.calls[4]).not.toContain(forbidden);
    expect(optimizer.calls[5]).not.toContain(forbidden);
    expect(optimizer.calls[6]).toContain("Metric score: 0");
    expect(result.rejected).toEqual([`- Coding\n\n## Learned guidance\n\n### Guidelines\n\n- ${first}\n- ${forbidden}\n`]);
    expect(seen.evaluated.map(({ id }) => id)).toEqual(["starting", "p1"]);
    expect(result.selectedChange).toEqual(result.proposals[0]?.proposal.contextChange);
  });

  test.each([false, true])("prunes full sections and preserves scoped Markdown when dynamic sections are enabled (%s)", async (allowDynamicSections) => {
    const example = "Use a concrete example:\n\n```python\nif ready:\n    proceed()\n```";
    const optimizer = fakeAce([[addBullet("Name the reader."), addBullet(example, "Examples")], [addBullet("Make the next step clear.")]]);
    const { deps } = fakeDeps(optimizer, () => false);
    const result = await optimizeContext(ContextOptimization.parse({ ...config, ace: { ...ace, maxSectionSize: 1, allowDynamicSections } }), search, contexts, deps);

    const extra = allowDynamicSections ? "\n### Examples\n\n- Use a concrete example:\n\n  ```python\n  if ready:\n      proceed()\n  ```\n" : "";
    expect(result.proposals.map(({ proposal }) => textOf(proposal))).toEqual([
      `- Coding\n\n## Learned guidance\n\n### Guidelines\n\n- Name the reader.\n${extra}`,
      `- Coding\n\n## Learned guidance\n\n### Guidelines\n\n- Make the next step clear.\n${extra}`,
    ]);
    expect(result.selectedChange).toBeNull();
  });

  test("does not start optimizer calls when the starting context passes every search trial", async () => {
    const optimizer = fakeAce([]);
    const { deps } = fakeDeps(optimizer, () => true);
    const result = await optimizeContext(config, search, contexts, deps);

    expect(optimizer.calls).toHaveLength(0);
    expect(result).toMatchObject({ starting: { score: 1 }, proposals: [], selectedChange: null });
  });

  test("surfaces an optimizer call failure and starts no more paid work", async () => {
    const optimizer = fakeAce([], () => 500);
    const { deps, seen } = fakeDeps(optimizer, () => false);
    await expect(optimizeContext(config, search, contexts, deps)).rejects.toThrow(/HTTP 500/);

    expect(optimizer.calls).toHaveLength(1);
    expect(seen.evaluated.map(({ id }) => id)).toEqual(["starting"]);
  });

  test.each([
    { name: "incomplete", fields: { status: "incomplete", incomplete_details: { reason: "max_output_tokens" }, output: [] }, error: /incomplete: max_output_tokens/ },
    { name: "failed", fields: { status: "failed" }, error: /status is failed/ },
    { name: "empty output", fields: { output: [] }, error: /no output/ },
    { name: "missing output", fields: { output: undefined }, error: /no output/ },
    { name: "reasoning only", fields: { output: [{ id: "reasoning", type: "reasoning", summary: [] }] }, error: /no output with answer text/ },
  ])("stops after one HTTP 200 teacher reply with $name and bills its usage", async ({ fields, error }) => {
    const optimizer = fakeResponses(() => ({}), undefined, fields);
    const { deps, seen } = fakeDeps(optimizer, () => false);
    await expect(optimizeContext(config, search, contexts, deps)).rejects.toThrow(error);

    expect(optimizer.calls).toHaveLength(1);
    expect(seen.evaluated.map(({ id }) => id)).toEqual(["starting"]);
    expect(seen.spent).toEqual([0.003]);
  });

  test.each([
    { name: "an operations object", operations: { invalid: "not an array" } },
    { name: "an unknown operation type", operations: [{ type: "REPLACE", section: "Guidelines", content: "Name the reader." }] },
    { name: "an operation without a section", operations: [{ type: "ADD", content: "Name the reader." }] },
    { name: "an update without content", operations: [{ type: "UPDATE", section: "Guidelines" }] },
  ])("stops on a curator reply with $name before running any proposals", async ({ operations }) => {
    const optimizer = fakeAce([operations]);
    const { deps, seen } = fakeDeps(optimizer, () => false);
    await expect(optimizeContext(config, search, contexts, deps)).rejects.toThrow(/invalid ACE Curator operations/);

    expect(optimizer.calls).toHaveLength(2);
    expect(seen.evaluated.map(({ id }) => id)).toEqual(["starting"]);
    expect(seen.spent).toEqual([0.003, 0.003]);
  });

  test("stops on an invalid teacher reply instead of paying for Ax's retries", async () => {
    const optimizer = fakeResponses(() => ({}));
    const { deps, seen } = fakeDeps(optimizer, () => false);
    await expect(optimizeContext(config, search, contexts, deps)).rejects.toThrow(/optimizer model reply failed/);

    expect(optimizer.calls).toHaveLength(1);
    expect(seen.evaluated.map(({ id }) => id)).toEqual(["starting"]);
  });
});
