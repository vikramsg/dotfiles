import { describe, expect, test } from "vitest";
import { z } from "zod";
import { judgeOutcome, judgePrompt, judgmentCostUSD, parseVerdict, submissionOf, verdictSchema } from "../src/judgment.ts";
import type { JudgeModel } from "../src/judgment.ts";
import type { Model, Outcome, Rubric } from "../src/models.ts";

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
    const prompt = judgePrompt(rubric, { files: { "README.md": "Final docs" }, response: null, questions: null });
    expect(prompt).toContain("Final docs");
    expect(rubric.checks.every((check) => prompt.includes(check.question))).toBe(true);
    expect(prompt).not.toContain("Write for readers.");
  });

  test("a response outcome shows the response, every question and option of the form it stopped at, and its files", () => {
    const questions = [{ header: "Pick", question: "Which way?", options: [{ label: "Left (Recommended)", description: "Shorter" }, { label: "Right", description: "Longer" }] }];
    const asked = judgePrompt(rubric, { files: { "log.jsonl": "{\"call\":1}" }, response: "I asked.", questions });
    const shown = ["I asked.", "Which way?", "Pick", "Left (Recommended)", "Shorter", "Right", "Longer", "{\"call\":1}"];
    expect(shown.every((text) => asked.includes(text))).toBe(true);
  });

  test("a files outcome gives the judge the files but not the agent's response", () => {
    const outcome: Extract<Outcome, { kind: "captured" }> = {
      kind: "captured",
      trialId: "t",
      files: { "README.md": "Final docs" },
      session: { response: "I wrote the docs.", end: { kind: "finished", outcome: "succeeded" }, models: [], agents: [], filesRead: [], costUSD: 0, tokens: { input: 0, output: 0, reasoning: 0 } },
    };
    const prompt = judgePrompt(rubric, submissionOf({ kind: "files", paths: ["README.md"] }, outcome));
    expect(prompt).toContain("Final docs");
    expect(prompt).not.toContain("I wrote the docs.");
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
function scriptedJudge(replies: Array<Reply>) {
  const requests: Array<{ url: string; headers: Headers; body: unknown; signal: AbortSignal | null | undefined }> = [];
  const fetch: typeof globalThis.fetch = async (input, init) => {
    requests.push({ url: String(input), headers: new Headers(init?.headers), body: JSON.parse(String(init?.body)), signal: init?.signal });
    const reply = replies[requests.length - 1] ?? { status: 500 };
    if ("status" in reply) {
      return new Response(null, { status: reply.status });
    }
    return Response.json(replyBody(reply));
  };
  const judgeModel: JudgeModel = { url: "http://127.0.0.1:1/v1", token: "synthetic", fetch, model };
  const judge = (limits = { timeoutMs: 10_000, signal: new AbortController().signal }) =>
    judgeOutcome(judgeModel, rubric, "blind-1", { files: { "README.md": "Docs" }, response: null, questions: null }, limits);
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
  test("posts the prompt to the relay with the verdict's strict JSON schema and bills the call at the model's price", async () => {
    const { judge, requests } = scriptedJudge([{ text: valid }]);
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
    expect(request?.headers.get("authorization")).toBe("Bearer synthetic");
    const body = RequestBody.parse(request?.body);
    expect(body.model).toBe("model");
    expect(body.reasoning.effort).toBe("high");
    expect(body.store).toBe(false);
    expect(body.input).toContain("Docs");
    expect(body.input).not.toMatch(/baseline|candidate/);
    expect(body.text.format).toEqual({ type: "json_schema", strict: true, name: "verdict", schema: z.toJSONSchema(verdictSchema(rubric), { target: "draft-7" }) });
  });

  test("an invalid reply is judged once more with the same prompt, kept, and counted in the cost", async () => {
    const { judge, requests } = scriptedJudge([{ text: malformed }, { text: valid }]);
    const judgment = await judge();
    expect(judgment).toMatchObject({ kind: "scored", checks: { good: { passed: true } }, invalidReplies: [{ report: { response: malformed } }] });
    expect(JSON.stringify(requests[1]?.body)).toBe(JSON.stringify(requests[0]?.body));
    expect(judgmentCostUSD(judgment)).toBeCloseTo(0.006);
  });

  test("a refusal is an invalid reply and is judged once more", async () => {
    const { judge } = scriptedJudge([{ refusal: "I cannot grade this." }, { text: valid }]);
    const judgment = await judge();
    expect(judgment).toMatchObject({ kind: "scored", invalidReplies: [{ error: expect.stringMatching(/refused: I cannot grade this/), report: { response: "I cannot grade this." } }] });
  });

  test("a response cut off at its token limit is not scored, even when its text is a valid verdict", async () => {
    const { judge } = scriptedJudge([{ truncated: valid }, { text: valid }]);
    const judgment = await judge();
    expect(judgment).toMatchObject({ kind: "scored", invalidReplies: [{ error: expect.stringMatching(/incomplete: max_output_tokens/), report: { response: valid } }] });
    expect(judgmentCostUSD(judgment)).toBeCloseTo(0.006);
  });

  test("a second invalid reply gives an error judgment with both replies, and no third call", async () => {
    const { judge, requests } = scriptedJudge([{ text: malformed }, { text: "no JSON here" }, { text: valid }]);
    const judgment = await judge();
    expect(judgment).toMatchObject({ kind: "error", invalidReplies: [{ report: { response: malformed } }, { report: { response: "no JSON here" } }] });
    expect(requests).toHaveLength(2);
    expect(judgmentCostUSD(judgment)).toBeCloseTo(0.006);
  });

  test("a failed call is an error judgment that keeps earlier invalid replies and is not retried", async () => {
    const { judge, requests } = scriptedJudge([{ text: malformed }, { status: 502 }, { text: valid }]);
    const judgment = await judge();
    expect(judgment).toMatchObject({ kind: "error", error: expect.stringMatching(/HTTP 502/), invalidReplies: [{ report: { response: malformed } }] });
    expect(requests).toHaveLength(2);
    expect(judgmentCostUSD(judgment)).toBeCloseTo(0.003);
  });

  test("the retry shares the judgment's time limit with the first call", async () => {
    const { judgeModel } = scriptedJudge([]);
    const abortedAtStart: Array<boolean> = [];
    // The first call uses up the time limit, then still answers with an invalid reply.
    judgeModel.fetch = async (_input, init) => {
      const signal = init?.signal ?? new AbortController().signal;
      abortedAtStart.push(signal.aborted);
      if (!signal.aborted) {
        await new Promise((resolve) => {
          signal.addEventListener("abort", resolve, { once: true });
        });
      }
      return Response.json(replyBody({ text: malformed }));
    };
    await judgeOutcome(judgeModel, rubric, "blind-1", { files: {}, response: "done", questions: null }, { timeoutMs: 50, signal: new AbortController().signal });
    expect(abortedAtStart).toEqual([false, true]);
  });

  test("stopping the run aborts the call and gives an error judgment", async () => {
    const { judgeModel } = scriptedJudge([]);
    judgeModel.fetch = async (_input, init) =>
      new Promise<Response>((_resolve, reject) => {
        init?.signal?.addEventListener("abort", () => reject(new Error("aborted")), { once: true });
      });
    const stop = new AbortController();
    const judging = judgeOutcome(judgeModel, rubric, "blind-1", { files: {}, response: "done", questions: null }, { timeoutMs: 10_000, signal: stop.signal });
    stop.abort();
    expect(await judging).toMatchObject({ kind: "error", error: "aborted" });
  });
});
