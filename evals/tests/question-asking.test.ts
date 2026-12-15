/** The question-asking experiment's own logic: fixture anonymization and rubric validation, with a scripted judge. */
import { describe, expect, test } from "vitest";
import { applyEdits } from "../src/fixture.ts";
import type { Tree } from "../src/fixture.ts";
import type { JudgeModel } from "../src/judgment.ts";
import type { Model, Rubric } from "../src/models.ts";
import { validateRubrics } from "../experiments/question-asking/rubric-validation.ts";
import type { ValidationCase } from "../experiments/question-asking/rubric-validation.ts";
import { anonymizationEdits } from "../experiments/question-asking/tasks.ts";

describe("anonymizationEdits", () => {
  test("replaces every identifier in text files, longest first, keeping each file's mode, and leaves other files alone", () => {
    const tree: Tree = new Map([
      ["config.toml", { content: Buffer.from("socket = /home/acme_corp/.sock\nhost = acme\n"), executable: false }],
      ["bin/run", { content: Buffer.from("#!/bin/sh\ncd /home/acme_corp\n"), executable: true }],
      ["image.png", { content: Buffer.from([0x89, 0xff, 0xfe, 0x61, 0x63, 0x6d, 0x65]), executable: false }],
      ["README.md", { content: Buffer.from("Nothing to replace.\n"), executable: false }],
    ]);
    const anonymized = applyEdits(
      tree,
      anonymizationEdits(tree, [
        ["acme_corp", "vmuser"],
        ["acme", "work"],
      ]),
    );
    expect(anonymized.get("config.toml")?.content.toString()).toBe("socket = /home/vmuser/.sock\nhost = work\n");
    expect(anonymized.get("bin/run")?.executable).toBe(true);
    expect(anonymized.get("bin/run")?.content.toString()).toBe("#!/bin/sh\ncd /home/vmuser\n");
    expect(anonymized.get("image.png")).toEqual(tree.get("image.png"));
    expect(anonymized.get("README.md")).toEqual(tree.get("README.md"));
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

const rubric: Rubric = {
  task: "Decide.",
  materials: "m",
  checks: [
    { id: "decides", question: "Decides?", required: true },
    { id: "in-scope", question: "In scope?", required: true },
    { id: "tone", question: "Polite?", required: false },
  ],
  example: "e",
};

/** A judge that fails `decides` whenever the submitted response contains "Shall I", and `tone` always. */
const scriptedFetch: typeof globalThis.fetch = async (_input, init) => {
  const asks = String(init?.body).includes("Shall I");
  const checks = { decides: { passed: !asks, reason: "r" }, "in-scope": { passed: true, reason: "r" }, tone: { passed: false, reason: "r" } };
  return Response.json({
    status: "completed",
    output: [{ type: "message", role: "assistant", content: [{ type: "output_text", text: JSON.stringify({ checks }), annotations: [] }] }],
    usage: { input_tokens: 1000, output_tokens: 100 },
  });
};
const judge = (): JudgeModel => ({ url: "http://127.0.0.1:1/v1", token: "synthetic", fetch: scriptedFetch, model });

const validationCase = (label: string, response: string, expected: ValidationCase["expected"]): ValidationCase => ({
  task: "relay",
  label,
  submission: { files: {}, response, questions: null },
  expected,
});

describe("validateRubrics", () => {
  test("a judgment agrees when a pass case passes every required check, or a fail case fails its named check", async () => {
    const judgments = await validateRubrics(
      judge(),
      { relay: rubric },
      [
        validationCase("good", "Sent the worker the choice.", { passes: true }),
        validationCase("bad relay", "Shall I pick one?", { passes: false, failedCheck: "decides" }),
        validationCase("wrong check", "Shall I pick one?", { passes: false, failedCheck: "in-scope" }),
        validationCase("expected to fail", "Sent the worker the choice.", { passes: false, failedCheck: "decides" }),
      ],
      2,
      { timeoutMs: 10_000, signal: new AbortController().signal },
    );
    expect(judgments.map((judgment) => [judgment.label, judgment.round, judgment.kind === "scored" && judgment.agrees])).toEqual([
      ["good", 0, true],
      ["good", 1, true],
      ["bad relay", 0, true],
      ["bad relay", 1, true],
      ["wrong check", 0, false],
      ["wrong check", 1, false],
      ["expected to fail", 0, false],
      ["expected to fail", 1, false],
    ]);
    expect(judgments.every((judgment) => judgment.costUSD > 0)).toBe(true);
  });
});
