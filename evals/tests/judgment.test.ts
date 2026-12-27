import { describe, expect, test } from "vitest";
import { z } from "zod";
import { Secret } from "../src/credentials.ts";
import { judgeOutcome, judgePrompt, judgmentCostUSD, parseVerdict, requiredCheckScore, submissionOf, verdictSchema } from "../src/judgment.ts";
import type { JudgeModel } from "../src/judgment.ts";
import type { Judgment, Model, Outcome, Rubric, SessionReport } from "../src/models.ts";
import { bindResponses } from "../src/provider-auth.ts";

const rubric: Rubric = {
  task: "Grade the README.",
  materials: "The change.",
  checks: [
    { id: "good", question: "Is it good?", required: true },
    { id: "short", question: "Is it short?", required: false },
  ],
  example: "A good README.",
};

describe("judge", () => {
  test("the prompt holds every check and the submission but not the context change", () => {
    const prompt = judgePrompt(rubric, { files: { "README.md": "Final docs" }, response: "done" });
    expect(prompt).toContain("Final docs");
    expect(rubric.checks.every((check) => prompt.includes(check.question))).toBe(true);
    expect(prompt).not.toContain("Write for readers.");
  });
});

describe("submissionOf", () => {
  const session: SessionReport = {
    response: "Asked which deployment to use.",
    end: { kind: "asked", questions: [{ header: "Target", question: "Which deployment?", options: [{ label: "staging", description: "safe" }, { label: "production" }], multiple: false, custom: true }] },
    models: [],
    filesRead: [],
    costUSD: 0,
    tokens: { input: 0, output: 0, reasoning: 0 },
  };
  const outcome: Extract<Outcome, { kind: "captured" }> = { kind: "captured", trialId: "t", files: { "calls.log": "deploy --dry-run" }, session };

  test("shows the judge the question a session stopped at, the response and the captured files of a response outcome", () => {
    const prompt = judgePrompt(rubric, submissionOf({ kind: "response", paths: ["calls.log"] }, outcome));
    for (const shown of ["Which deployment?", "staging", "safe", "production", "Asked which deployment to use.", "deploy --dry-run"]) {
      expect(prompt).toContain(shown);
    }
  });

  test("shows no response for a files outcome", () => {
    const submission = submissionOf({ kind: "files", paths: ["calls.log"] }, { ...outcome, session: { ...session, end: { kind: "finished", outcome: "succeeded" } } });
    expect(submission).toEqual({ files: { "calls.log": "deploy --dry-run" } });
  });
});

type JsonSchema = { type?: string | undefined; properties?: Record<string, JsonSchema> | undefined; required?: Array<string> | undefined; additionalProperties?: boolean | undefined };
const JsonSchema: z.ZodType<JsonSchema> = z.lazy(() =>
  z.object({ type: z.string().optional(), properties: z.record(z.string(), JsonSchema).optional(), required: z.array(z.string()).optional(), additionalProperties: z.boolean().optional() }),
);

/** Every object schema in `schema`, itself included. */
const objectsOf = (schema: JsonSchema): Array<JsonSchema> =>
  schema.type === "object" ? [schema, ...Object.values(schema.properties ?? {}).flatMap(objectsOf)] : [];

describe("verdictSchema", () => {
  test("its JSON schema meets strict structured outputs: every object closed and every property required, one per check", () => {
    const schema = JsonSchema.parse(z.toJSONSchema(verdictSchema(rubric), { target: "draft-7" }));
    const objects = objectsOf(schema);
    expect(objects.length).toBe(4);
    expect(objects.every((object) => object.additionalProperties === false && JSON.stringify(object.required) === JSON.stringify(Object.keys(object.properties ?? {})))).toBe(true);
    expect(schema.properties?.checks?.required).toEqual(["good", "short"]);
  });
});

describe("parseVerdict", () => {
  const answer = { passed: true, reason: "r" };

  test("accepts a JSON verdict that answers exactly the rubric's checks", () => {
    const parsed = parseVerdict(rubric, JSON.stringify({ checks: { good: answer, short: { passed: false, reason: "r" } } }));
    expect(parsed.success && parsed.data.checks.good?.passed).toBe(true);
  });

  test("refuses a missing or unknown check and malformed JSON without throwing", () => {
    for (const reply of [
      JSON.stringify({ checks: { good: answer } }),
      JSON.stringify({ checks: { good: answer, short: answer, extra: answer } }),
      '{"checks": {"good": {"passed": true "reason": "r"}}}',
    ]) {
      expect(parseVerdict(rubric, reply).success).toBe(false);
    }
  });
});

/** A scored judgment with these check verdicts. */
const scored = (checks: Record<string, boolean>): Extract<Judgment, { kind: "scored" }> => ({
  kind: "scored",
  blindId: "b",
  checks: Object.fromEntries(Object.entries(checks).map(([id, passed]) => [id, { passed, reason: "r" }])),
  report: { response: "{}", model: { providerID: "azure", id: "model", variant: "high" }, costUSD: 0, tokens: { input: 0, output: 0, reasoning: 0 } },
});

describe("requiredCheckScore", () => {
  const threeRequired: Rubric = {
    ...rubric,
    checks: [...["a", "b", "c"].map((id) => ({ id, question: `${id}?`, required: true })), { id: "extra", question: "extra?", required: false }],
  };

  test("is the fraction of required checks passed, ignoring checks that are only reported", () => {
    expect(
      [
        { a: false, b: false, c: false, extra: true },
        { a: true, b: false, c: false, extra: true },
        { a: true, b: true, c: false, extra: false },
        { a: true, b: true, c: true, extra: false },
      ].map((checks) => requiredCheckScore(threeRequired, scored(checks))),
    ).toEqual([0, 1 / 3, 2 / 3, 1]);
  });

  test("is 1 when the rubric has no required check, as the judgment passes", () => {
    const optionalOnly: Rubric = { ...rubric, checks: [{ id: "short", question: "Is it short?", required: false }] };
    expect(requiredCheckScore(optionalOnly, scored({ short: false }))).toBe(1);
  });
});

const model: Model = {
  upstream: "https://elsewhere.example/v1",
  providerID: "azure",
  id: "model",
  variant: "high",
  providerSettings: {},
  modelSettings: {},
  price: { inputUSDPerMillion: 2, outputUSDPerMillion: 10 },
};
const valid = JSON.stringify({ checks: { good: { passed: true, reason: "r" }, short: { passed: true, reason: "r" } } });
const malformed = '{"checks": {"good": {"passed": true "reason": "r"}}}';

/** A scripted judge reply: answer text, a refusal, text cut off at the token limit, or an HTTP error status. */
type Reply = { text: string } | { refusal: string } | { truncated: string } | { status: number };

/** Each call costs 1,000 input and 100 output tokens, so $0.003 at the model's price. */
const replyBody = (reply: Exclude<Reply, { status: number }>) => ({
  ...("truncated" in reply ? { status: "incomplete", incomplete_details: { reason: "max_output_tokens" } } : { status: "completed", incomplete_details: null }),
  output: [
    { type: "reasoning", id: "rs", summary: [] },
    {
      type: "message",
      role: "assistant",
      content: ["refusal" in reply ? { type: "refusal", refusal: reply.refusal } : { type: "output_text", text: "text" in reply ? reply.text : reply.truncated, annotations: [] }],
    },
  ],
  usage: { input_tokens: 1000, output_tokens: 100, output_tokens_details: { reasoning_tokens: 40 } },
});

/** A judge model whose fetch answers each call with the next scripted reply, recording each request. */
async function scriptedJudge(replies: Array<Reply>, upstream = "http://127.0.0.1:1/v1") {
  const requests: Array<{ url: string; headers: Headers; body: unknown; signal: AbortSignal | null | undefined }> = [];
  const fetch: typeof globalThis.fetch = async (input, init) => {
    requests.push({ url: String(input), headers: new Headers(init?.headers), body: JSON.parse(String(init?.body)), signal: init?.signal });
    const reply = replies[requests.length - 1] ?? { status: 500 };
    if ("status" in reply) {
      return new Response(null, { status: reply.status });
    }
    return Response.json(replyBody(reply));
  };
  const transport = await bindResponses({ ...model, upstream }, async () => Secret.parse("azure-key"), fetch);
  const judgeModel: JudgeModel = { transport, model };
  const judge = (limits = { timeoutMs: 10_000, signal: new AbortController().signal }) =>
    judgeOutcome(judgeModel, rubric, "blind-1", { files: { "README.md": "Docs" }, response: "done" }, limits);
  return { judge, judgeModel, requests };
}

const RequestBody = z.object({
  model: z.string(),
  store: z.boolean(),
  reasoning: z.object({ effort: z.string() }),
  input: z.string(),
  text: z.object({ format: z.object({ type: z.string(), strict: z.boolean(), name: z.string(), schema: z.unknown() }) }),
});

describe("judgeOutcome", () => {
  test("posts the prompt to the model with its key and the verdict's strict JSON schema, and bills the call at the model's price", async () => {
    const { judge, requests } = await scriptedJudge([{ text: valid }]);
    const judgment = await judge();
    expect(judgment).toMatchObject({
      kind: "scored",
      blindId: "blind-1",
      checks: { good: { passed: true } },
      report: { response: valid, model: { providerID: "azure", id: "model", variant: "high" }, tokens: { input: 1000, output: 100, reasoning: 40 } },
    });
    expect("invalidReplies" in judgment).toBe(false);
    expect(judgmentCostUSD(judgment)).toBeCloseTo(0.003);
    expect(requests).toHaveLength(1);
    const [request] = requests;
    expect(request?.url).toBe("http://127.0.0.1:1/v1/responses");
    expect(request?.headers.get("api-key")).toBe("azure-key");
    expect(request?.headers.get("authorization")).toBeNull();
    const body = RequestBody.parse(request?.body);
    expect(body.model).toBe("model");
    expect(body.reasoning.effort).toBe("high");
    expect(body.store).toBe(false);
    expect(body.input).toContain("Docs");
    expect(body.input).not.toMatch(/baseline|candidate/);
    expect(body.text.format).toEqual({ type: "json_schema", strict: true, name: "verdict", schema: z.toJSONSchema(verdictSchema(rubric), { target: "draft-7" }) });
  });

  test("an invalid reply is judged once more with the same prompt, kept, and counted in the cost", async () => {
    const { judge, requests } = await scriptedJudge([{ text: malformed }, { text: valid }]);
    const judgment = await judge();
    expect(judgment).toMatchObject({ kind: "scored", checks: { good: { passed: true } }, invalidReplies: [{ report: { response: malformed } }] });
    expect(JSON.stringify(requests[1]?.body)).toBe(JSON.stringify(requests[0]?.body));
    expect(judgmentCostUSD(judgment)).toBeCloseTo(0.006);
  });

  test("a refusal is an invalid reply and is judged once more", async () => {
    const { judge } = await scriptedJudge([{ refusal: "I cannot grade this." }, { text: valid }]);
    const judgment = await judge();
    expect(judgment).toMatchObject({ kind: "scored", invalidReplies: [{ error: expect.stringMatching(/refused: I cannot grade this/), report: { response: "I cannot grade this." } }] });
  });

  test("a provider reply that echoes its key is not kept or scored", async () => {
    const { judge, requests } = await scriptedJudge([{ refusal: "request included azure-key" }]);
    expect(await judge()).toEqual({ kind: "error", blindId: "blind-1", error: "the model reply holds the model credential" });
    expect(requests).toHaveLength(1);
  });

  test("a response cut off at its token limit is not scored, even when its text is a valid verdict", async () => {
    const { judge } = await scriptedJudge([{ truncated: valid }, { text: valid }]);
    const judgment = await judge();
    expect(judgment).toMatchObject({ kind: "scored", invalidReplies: [{ error: expect.stringMatching(/incomplete: max_output_tokens/), report: { response: valid } }] });
    expect(judgmentCostUSD(judgment)).toBeCloseTo(0.006);
  });

  test("posts to the endpoint's responses path when the endpoint ends with a slash", async () => {
    const { judge, requests } = await scriptedJudge([{ text: valid }], "http://127.0.0.1:1/v1/");
    expect(await judge()).toMatchObject({ kind: "scored" });
    expect(requests.map((request) => request.url)).toEqual(["http://127.0.0.1:1/v1/responses"]);
  });

  test("a second invalid reply gives an error judgment with both replies, and no third call", async () => {
    const { judge, requests } = await scriptedJudge([{ text: malformed }, { text: "no JSON here" }, { text: valid }]);
    const judgment = await judge();
    expect(judgment).toMatchObject({ kind: "error", invalidReplies: [{ report: { response: malformed } }, { report: { response: "no JSON here" } }] });
    expect(requests).toHaveLength(2);
    expect(judgmentCostUSD(judgment)).toBeCloseTo(0.006);
  });

  test("a failed call is an error judgment that keeps earlier invalid replies and is not retried", async () => {
    const { judge, requests } = await scriptedJudge([{ text: malformed }, { status: 502 }, { text: valid }]);
    const judgment = await judge();
    expect(judgment).toMatchObject({ kind: "error", error: expect.stringMatching(/HTTP 502/), invalidReplies: [{ report: { response: malformed } }] });
    expect(requests).toHaveLength(2);
    expect(judgmentCostUSD(judgment)).toBeCloseTo(0.003);
  });

  test("the retry shares the judgment's time limit with the first call", async () => {
    const { judgeModel } = await scriptedJudge([]);
    const abortedAtStart: Array<boolean> = [];
    // The first call uses up the time limit, then still answers with an invalid reply.
    judgeModel.transport.fetch = async (_input, init) => {
      const signal = init?.signal ?? new AbortController().signal;
      abortedAtStart.push(signal.aborted);
      if (!signal.aborted) {
        await new Promise((resolve) => {
          signal.addEventListener("abort", resolve, { once: true });
        });
      }
      return Response.json(replyBody({ text: malformed }));
    };
    await judgeOutcome(judgeModel, rubric, "blind-1", { files: {}, response: "done" }, { timeoutMs: 50, signal: new AbortController().signal });
    expect(abortedAtStart).toEqual([false, true]);
  });

  test("stopping the run aborts the call and gives an error judgment", async () => {
    const { judgeModel } = await scriptedJudge([]);
    judgeModel.transport.fetch = async (_input, init) =>
      new Promise<Response>((_resolve, reject) => {
        init?.signal?.addEventListener("abort", () => reject(new Error("aborted")), { once: true });
      });
    const stop = new AbortController();
    const judging = judgeOutcome(judgeModel, rubric, "blind-1", { files: {}, response: "done" }, { timeoutMs: 10_000, signal: stop.signal });
    stop.abort();
    expect(await judging).toMatchObject({ kind: "error", error: "aborted" });
  });
});
