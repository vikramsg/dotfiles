/**
 * Blind judging of one outcome, and whether a judgment passes. The judge is one Responses API call from the host to the
 * Azure model, with no tools, whose answer must match a strict JSON schema of the rubric's checks. Its prompt holds the
 * rubric, the task materials, the judge-only example and the outcome, and nothing about the variant, the context or the
 * session that produced the outcome.
 */
import { z } from "zod";
import type { AskedQuestion, InvalidReply, Judgment, Model, ModelReport, Outcome, OutcomeSpec, Rubric } from "./models.ts";

/**
 * What the judge sees of an outcome: no trial ID, variant or session details. `response` is present for a response
 * outcome, `questions` when the session stopped at a question to the user.
 */
export type Submission = { files: Extract<Outcome, { kind: "captured" }>["files"]; response?: string; questions?: Array<AskedQuestion> };

/** What the judge is shown of a captured outcome, for a task whose outcome is `spec`. */
export function submissionOf(spec: OutcomeSpec, outcome: Pick<Extract<Outcome, { kind: "captured" }>, "files" | "session">): Submission {
  const { end, response } = outcome.session;
  return { files: outcome.files, ...(spec.kind === "response" && { response }), ...(end.kind === "asked" && { questions: end.questions }) };
}

/** The judge model's Responses API root, its API key, the fetch to call it with, and the model and its price. */
export type JudgeModel = { url: string; apiKey: string; fetch: typeof fetch; model: Model };

const renderQuestion = (question: AskedQuestion) =>
  [
    `### ${question.header || "Question"}`,
    question.question,
    ...question.options.map((option) => `- ${option.label}${option.description ? `: ${option.description}` : ""}`),
    `${question.multiple ? "Several options may be chosen." : "One option may be chosen."}${question.custom ? " The user may also type their own answer." : ""}`,
  ].join("\n\n");

/** The outcome as the judge sees it: the question the session stopped at, the final response and the captured files. */
function renderSubmission(submission: Submission): string {
  return [
    ...(submission.questions ? [`## Question raised to the user\n\nThe session stopped here, waiting for the user's answer.\n\n${submission.questions.map(renderQuestion).join("\n\n")}`] : []),
    ...(submission.response === undefined ? [] : [`## Submitted response\n\n${submission.response}`]),
    ...Object.entries(submission.files).map(([path, content]) => `## Submitted \`${path}\`\n\n${content === null ? "(the file does not exist)" : "````markdown\n" + content + "\n````"}`),
  ].join("\n\n");
}

export function judgePrompt(rubric: Rubric, submission: Submission): string {
  const checks = rubric.checks.map((check) => `- \`${check.id}\`: ${check.question}`).join("\n");
  return [
    `You are grading one submission for this task: ${rubric.task}`,
    "Answer every check from the material below only, each with a one-sentence reason.",
    `# Checks\n\n${checks}`,
    `# Task materials\n\n${rubric.materials}`,
    `# Example of a good outcome\n\nThis is one acceptable outcome, for reference only. A submission does not need to match its wording or structure.\n\n${rubric.example}`,
    `# Submission\n\n${renderSubmission(submission)}`,
  ].join("\n\n");
}

const CheckAnswer = z.strictObject({ passed: z.boolean(), reason: z.string() });

/** The verdict for `rubric`: an answer to exactly its checks. Strict objects, so its JSON schema meets strict structured outputs. */
export function verdictSchema(rubric: Rubric) {
  return z.strictObject({ checks: z.strictObject(Object.fromEntries(rubric.checks.map((check) => [check.id, CheckAnswer]))) });
}

/** A JSON string decoded into its value; malformed JSON is a validation issue, not a thrown `SyntaxError`. */
const JsonString = z.codec(z.string(), z.unknown(), {
  decode: (text, context) => {
    try {
      const parsed: unknown = JSON.parse(text);
      return parsed;
    } catch (error) {
      context.issues.push({ code: "invalid_format", format: "json", input: text, message: message(error) });
      return z.NEVER;
    }
  },
  encode: (value) => JSON.stringify(value),
});

/** Parses the judge's reply. Fails unless it is one JSON object that answers exactly the rubric's checks. */
export function parseVerdict(rubric: Rubric, reply: string) {
  return JsonString.pipe(verdictSchema(rubric)).safeDecode(reply);
}

/** Whether a scored judgment passes: every required check of the rubric passed. Other checks are only reported. */
export function passes(rubric: Rubric, judgment: Extract<Judgment, { kind: "scored" }>): boolean {
  return rubric.checks.every((check) => !check.required || judgment.checks[check.id]?.passed === true);
}

/**
 * The fraction of the rubric's required checks a scored judgment passed, in [0, 1]; 1 when the rubric has no required
 * check, as {@link passes} passes it. Only the search learns from it; comparisons count passes.
 */
export function requiredCheckScore(rubric: Rubric, judgment: Extract<Judgment, { kind: "scored" }>): number {
  const required = rubric.checks.filter((check) => check.required);
  if (required.length === 0) {
    return 1;
  }
  return required.filter((check) => judgment.checks[check.id]?.passed === true).length / required.length;
}

/** What a judgment cost: its scored call, if any, and every judge call whose reply was not a valid verdict. */
export function judgmentCostUSD(judgment: Judgment): number {
  const invalid = (judgment.invalidReplies ?? []).reduce((sum, reply) => sum + reply.report.costUSD, 0);
  switch (judgment.kind) {
    case "scored":
      return invalid + judgment.report.costUSD;
    case "error":
      return invalid;
    default:
      return judgment satisfies never;
  }
}

const message = (error: unknown) => (error instanceof Error ? error.message : String(error));

/** The parts of a Responses API reply the judge reads: whether it completed, its output items and its usage. */
const JudgeResponse = z.object({
  status: z.string(),
  incomplete_details: z.object({ reason: z.string() }).nullish(),
  output: z.array(z.looseObject({ type: z.string() })),
  usage: z.object({ input_tokens: z.int(), output_tokens: z.int(), output_tokens_details: z.object({ reasoning_tokens: z.int() }).optional() }),
});

/** An output item of type `message`: the answer text, or the model's refusal. Other items, such as reasoning, are skipped. */
const Message = z.object({
  content: z.array(z.discriminatedUnion("type", [z.object({ type: z.literal("output_text"), text: z.string() }), z.object({ type: z.literal("refusal"), refusal: z.string() })])),
});

/**
 * One judge call's answer with what it cost: `answered` when the response completed with text, `unanswered` with why
 * when it did not complete, such as at its token limit, or the model refused.
 */
type JudgeReply = { kind: "answered"; report: ModelReport } | { kind: "unanswered"; reason: string; report: ModelReport };

/**
 * Calls the judge model once and bills the call at the model's price. Rejects when the call fails, returns an HTTP
 * error, or its reply has no usage to bill.
 */
async function callJudge(judgeModel: JudgeModel, rubric: Rubric, prompt: string, signal: AbortSignal): Promise<JudgeReply> {
  const { model } = judgeModel;
  // The endpoint may be written with a trailing slash, which would otherwise make the path `//responses`.
  const response = await judgeModel.fetch(`${judgeModel.url.replace(/\/+$/, "")}/responses`, {
    method: "POST",
    headers: { "content-type": "application/json", "api-key": judgeModel.apiKey },
    body: JSON.stringify({
      model: model.id,
      reasoning: { effort: model.variant },
      // Judge prompts hold the rubric, its reference material and the outcome; the provider keeps none of them.
      store: false,
      input: prompt,
      text: { format: { type: "json_schema", strict: true, name: "verdict", schema: z.toJSONSchema(verdictSchema(rubric), { target: "draft-7" }) } },
    }),
    signal,
  });
  if (!response.ok) {
    // Releases the connection the unread body holds.
    await response.body?.cancel();
    throw new Error(`the judge model call failed with HTTP ${response.status}`);
  }
  const { status, incomplete_details: incomplete, output, usage } = JudgeResponse.parse(await response.json());
  const content = output.flatMap((item) => (item.type === "message" ? Message.parse(item).content : []));
  const refusal = content.flatMap((part) => (part.type === "refusal" ? [part.refusal] : []));
  const text = content.flatMap((part) => (part.type === "output_text" ? [part.text] : []));
  const report: ModelReport = {
    response: (refusal.length > 0 ? refusal : text).join(""),
    model: { providerID: model.providerID, id: model.id, variant: model.variant },
    costUSD: (usage.input_tokens * model.price.inputUSDPerMillion + usage.output_tokens * model.price.outputUSDPerMillion) / 1e6,
    tokens: { input: usage.input_tokens, output: usage.output_tokens, reasoning: usage.output_tokens_details?.reasoning_tokens ?? 0 },
  };
  // A response cut off at its token limit can still end in a valid verdict, so only a completed one is scored.
  if (status !== "completed") {
    return { kind: "unanswered", reason: `the judge's response is ${status}${incomplete ? `: ${incomplete.reason}` : ""}`, report };
  }
  if (refusal.length > 0) {
    return { kind: "unanswered", reason: `the judge refused: ${report.response}`, report };
  }
  return { kind: "answered", report };
}

/** A reply as a scored judgment, or why it is not a valid verdict. */
function verdictOf(rubric: Rubric, blindId: string, reply: JudgeReply): Extract<Judgment, { kind: "scored" }> | InvalidReply {
  if (reply.kind === "unanswered") {
    return { error: reply.reason, report: reply.report };
  }
  const verdict = parseVerdict(rubric, reply.report.response);
  if (!verdict.success) {
    return { error: z.prettifyError(verdict.error), report: reply.report };
  }
  return { kind: "scored", blindId, checks: verdict.data.checks, report: reply.report };
}

/**
 * Judges one blinded submission. When the response is unanswered or is not a valid verdict, a second call judges the same
 * prompt once more; each invalid reply is kept in `invalidReplies`. A failed call, or a second invalid reply, becomes an
 * `error` judgment. Failed calls are not retried. `limits.timeoutMs` bounds the whole judgment, retry included.
 */
export async function judgeOutcome(
  judgeModel: JudgeModel,
  rubric: Rubric,
  blindId: string,
  submission: Submission,
  limits: { timeoutMs: number; signal: AbortSignal },
): Promise<Judgment> {
  /** Judge calls per judgment: one, and one more when the first is unanswered or is not a valid verdict. */
  const maxCalls = 2;
  const deadline = AbortSignal.any([limits.signal, AbortSignal.timeout(limits.timeoutMs)]);
  const prompt = judgePrompt(rubric, submission);
  const invalidReplies: Array<InvalidReply> = [];
  const withInvalid = () => (invalidReplies.length > 0 ? { invalidReplies } : {});
  for (let call = 0; call < maxCalls; call += 1) {
    let reply: JudgeReply;
    try {
      reply = await callJudge(judgeModel, rubric, prompt, deadline);
    } catch (error) {
      return { kind: "error", blindId, error: message(error), ...withInvalid() };
    }
    const verdict = verdictOf(rubric, blindId, reply);
    if ("kind" in verdict) {
      return { ...verdict, ...withInvalid() };
    }
    invalidReplies.push(verdict);
  }
  return { kind: "error", blindId, error: invalidReplies.at(-1)?.error ?? "the judge gave no reply", invalidReplies };
}
