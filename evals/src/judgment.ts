/**
 * Blind judging of one outcome, and whether a judgment passes. The judge is a fresh sandboxed session with an empty,
 * read-only workspace and every tool denied; its prompt holds the rubric, the task materials, the judge-only example and
 * the outcome, and nothing about the variant, the context or the session that produced the outcome.
 */
import { z } from "zod";
import { runSession } from "./environment.ts";
import type { SessionHost } from "./environment.ts";
import type { Judgment, JudgmentHarness, Outcome, Rubric } from "./models.ts";

/** What the judge sees of an outcome: no trial ID, variant or session details. */
export type Submission = { files: Extract<Outcome, { kind: "captured" }>["files"]; response: string };

/** The outcome as the judge sees it: final file contents for a writing task, the final response otherwise. */
function renderSubmission(submission: Submission): string {
  const files = Object.entries(submission.files);
  if (files.length === 0) {
    return `## Submitted response\n\n${submission.response}`;
  }
  return files
    .map(([path, content]) => `## Submitted \`${path}\`\n\n${content === null ? "(the file does not exist)" : "````markdown\n" + content + "\n````"}`)
    .join("\n\n");
}

export function judgePrompt(rubric: Rubric, submission: Submission): string {
  const checks = rubric.checks.map((check) => `- \`${check.id}\`: ${check.question}`).join("\n");
  const shape = `{"checks": {${rubric.checks.map((check) => `"${check.id}": {"passed": true|false, "reason": "<one sentence>"}`).join(", ")}}}`;
  return [
    `You are grading one submission for this task: ${rubric.task}`,
    "Answer every check from the material below only. Do not use tools.",
    `# Checks\n\n${checks}`,
    `# Task materials\n\n${rubric.materials}`,
    `# Example of a good outcome\n\nThis is one acceptable outcome, for reference only. A submission does not need to match its wording or structure.\n\n${rubric.example}`,
    `# Submission\n\n${renderSubmission(submission)}`,
    `# Answer\n\nReply with only this JSON object and no other text:\n\n${shape}`,
  ].join("\n\n");
}

const Verdict = z.object({ checks: z.record(z.string(), z.object({ passed: z.boolean(), reason: z.string() })) });

/** Parses the judge's reply. Fails unless it is one JSON object that answers exactly the rubric's checks. */
export function parseVerdict(rubric: Rubric, reply: string): z.infer<typeof Verdict>["checks"] {
  const json = reply.slice(reply.indexOf("{"), reply.lastIndexOf("}") + 1);
  const { checks } = Verdict.parse(JSON.parse(json));
  const expected = rubric.checks.map((check) => check.id).sort();
  if (JSON.stringify(Object.keys(checks).sort()) !== JSON.stringify(expected)) {
    throw new Error(`the verdict answers ${Object.keys(checks).join(", ")}, not ${expected.join(", ")}`);
  }
  return checks;
}

/** Whether a scored judgment passes: every required check of the rubric passed. Other checks are only reported. */
export function passes(rubric: Rubric, judgment: Extract<Judgment, { kind: "scored" }>): boolean {
  return rubric.checks.every((check) => !check.required || judgment.checks[check.id]?.passed === true);
}

/** Judges one blinded submission in a fresh session with every tool denied. A session or parse failure becomes an `error` judgment. */
export async function judgeOutcome(
  host: SessionHost,
  judge: JudgmentHarness,
  rubric: Rubric,
  blindId: string,
  submission: Submission,
  limits: { timeoutMs: number; signal: AbortSignal },
): Promise<Judgment> {
  try {
    return await runSession(
      host,
      { agent: judge.agent, permissions: [{ action: "*", resource: "*", effect: "deny" }], prompt: judgePrompt(rubric, submission), stopCondition: { kind: "completion" }, writableWorkspace: false, prepare: async () => {}, ...limits },
      async (_workspace, session) => ({ kind: "scored", blindId, checks: parseVerdict(rubric, session.response), session }),
    );
  } catch (error) {
    return { kind: "error", blindId, error: error instanceof Error ? error.message : String(error) };
  }
}
