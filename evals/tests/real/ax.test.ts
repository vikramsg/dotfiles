/**
 * Opt-in check that Ax's optimizer model calls go through the real relay, against a fake model endpoint so no paid
 * model is called.
 */
import { afterAll, beforeAll, expect, test } from "vitest";
import { optimizeContext } from "../../src/ax.ts";
import type { Optimization } from "../../src/models.ts";
import { fakeRealKey, harness, startRealHost } from "./host.ts";

let real: Awaited<ReturnType<typeof startRealHost>>;
beforeAll(async () => {
  real = await startRealHost();
});
afterAll(async () => {
  await real?.[Symbol.asyncDispose]();
});

const optimization: Optimization = {
  task: {
    id: "demo",
    prompt: "Review this change.",
    fixture: { baseCommit: "a".repeat(40), changeCommit: "b".repeat(40), exclude: [], baseEdits: [], withheld: [] },
    outcome: { kind: "response" },
    harness,
    judge: harness,
    rubric: { task: "Grade the review.", materials: "The change.", checks: [{ id: "c", question: "Is it right?", required: true }], example: "A review." },
  },
  editablePaths: ["REVIEW.md"],
  model: harness.model,
  price: { inputUSDPerMillion: 2, outputUSDPerMillion: 10 },
  maxProposals: 1,
  trialsPerProposal: 2,
};

test("optimizer model calls reach the model through the relay with the real key, a parsed answer and no sampling settings", async () => {
  const { host, upstream } = real;
  upstream.setScript([{ text: "feedbackSummary: Reviews miss the point." }, { text: "newValue: - Coding\n- Name what to cut." }]);
  const before = upstream.requests.length;
  const result = await optimizeContext(optimization, [{ path: "REVIEW.md", content: "- Coding\n" }], {
    model: { url: host.relay.url, token: host.relay.issueToken(), fetch },
    admit: () => true,
    spend: () => {},
    taskPaths: [],
    evaluate: async (_proposal, slots) => ({ kind: "scored", passes: 0, trials: slots.length, costUSD: 0, feedback: slots.map((slot) => ({ trialId: `t${slot}`, passed: false, response: "A review.", reasons: ["It missed the point."] })) }),
  });

  expect(result.proposals.map(({ proposal }) => proposal.contextChange.edits)).toEqual([[{ kind: "modify", path: "REVIEW.md", find: "- Coding\n", replace: "- Coding\n- Name what to cut." }]]);
  expect(result.cost.optimizerCalls).toBe(2);
  const requests = upstream.requests.slice(before);
  expect(requests.length).toBe(2);
  for (const request of requests) {
    expect(request.headers["api-key"]).toBe(fakeRealKey);
    expect(request.headers.authorization).toBeUndefined();
    expect(request.body).toMatchObject({ model: harness.model.id, stream: false, reasoning: { effort: "high" } });
    expect(request.body).not.toHaveProperty("temperature");
    expect(request.body).not.toHaveProperty("top_p");
  }
});
