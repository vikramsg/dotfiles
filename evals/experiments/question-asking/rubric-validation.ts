/**
 * Checks the rubrics before they are frozen. Each validation case is an outcome, such as the historical answer or a
 * written good or bad one, with the verdict it must get: a pass, or a fail on a named required check. The cases hold
 * private conversation, so they are a local file, never committed. Every case is judged `rounds` times through the
 * experiment's judge, and the rubrics are valid only when every judgment agrees.
 */
import { z } from "zod";
import { judgeOutcome, judgmentCostUSD, passes } from "../../src/judgment.ts";
import type { JudgeModel } from "../../src/judgment.ts";
import { QuestionPrompt } from "../../src/models.ts";
import type { Rubric } from "../../src/models.ts";

export const ValidationCase = z.strictObject({
  task: z.string(),
  label: z.string(),
  submission: z.strictObject({ files: z.record(z.string(), z.string().nullable()), response: z.string().nullable(), questions: z.array(QuestionPrompt).nullable() }),
  expected: z.discriminatedUnion("passes", [z.strictObject({ passes: z.literal(true) }), z.strictObject({ passes: z.literal(false), failedCheck: z.string() })]),
});
export type ValidationCase = z.infer<typeof ValidationCase>;

/** One judgment of one case: whether it agrees with the expected verdict, the required checks that failed, or the judge's error. */
export type CaseJudgment = { task: string; label: string; round: number; costUSD: number } & (
  | { kind: "scored"; agrees: boolean; failed: Array<string> }
  | { kind: "error"; error: string }
);

export async function validateRubrics(
  judge: JudgeModel,
  rubrics: Readonly<Record<string, Rubric>>,
  cases: ReadonlyArray<ValidationCase>,
  rounds: number,
  limits: { timeoutMs: number; signal: AbortSignal },
): Promise<Array<CaseJudgment>> {
  const judgments: Array<CaseJudgment> = [];
  for (const [index, validationCase] of cases.entries()) {
    const rubric = rubrics[validationCase.task];
    if (!rubric) {
      throw new Error(`validation case ${validationCase.label} names unknown task ${validationCase.task}`);
    }
    for (let round = 0; round < rounds; round += 1) {
      const judgment = await judgeOutcome(judge, rubric, `case-${index}-${round}`, validationCase.submission, limits);
      const common = { task: validationCase.task, label: validationCase.label, round, costUSD: judgmentCostUSD(judgment) };
      if (judgment.kind === "error") {
        judgments.push({ ...common, kind: "error", error: judgment.error });
        continue;
      }
      const failed = rubric.checks.filter((check) => check.required && judgment.checks[check.id]?.passed !== true).map((check) => check.id);
      const { expected } = validationCase;
      const agrees = expected.passes ? passes(rubric, judgment) : failed.includes(expected.failedCheck);
      judgments.push({ ...common, kind: "scored", agrees, failed });
    }
  }
  return judgments;
}
