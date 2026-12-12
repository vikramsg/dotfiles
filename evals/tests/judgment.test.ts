import { describe, expect, test } from "vitest";
import { judgePrompt, parseVerdict } from "../src/judgment.ts";
import type { Rubric } from "../src/models.ts";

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

  test("accepts a verdict that answers exactly the rubric's checks", () => {
    const reply = 'Here: {"checks": {"good": {"passed": true, "reason": "r"}, "short": {"passed": false, "reason": "r"}}}';
    expect(parseVerdict(rubric, reply).good?.passed).toBe(true);
    expect(() => parseVerdict(rubric, '{"checks": {"good": {"passed": true, "reason": "r"}}}')).toThrow(/not good, short/);
  });
});
