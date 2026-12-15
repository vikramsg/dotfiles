/**
 * The question-asking experiment's own logic: fixture anonymization, how replays show the handoff files, the baseline
 * check, and rubric validation with a scripted judge.
 */
import { describe, expect, test } from "vitest";
import { applyEdits } from "../src/fixture.ts";
import type { Tree } from "../src/fixture.ts";
import type { JudgeModel } from "../src/judgment.ts";
import type { Model, Rubric } from "../src/models.ts";
import { validateRubrics } from "../experiments/question-asking/rubric-validation.ts";
import type { ValidationCase } from "../experiments/question-asking/rubric-validation.ts";
import { anonymizationEdits } from "../experiments/question-asking/tasks.ts";
import { checkBaseline } from "../experiments/question-asking/experiment.ts";
import { needlessAsk } from "../experiments/question-asking/rubrics.ts";
import { checkout, renderOf, replayOf } from "../experiments/question-asking/render.ts";
import { fillReplay } from "../src/messages.ts";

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
      { timeoutMs: 10_000, signal: new AbortController().signal, budgetUSD: 1 },
    );
    expect(judgments.map((judgment) => [judgment.label, judgment.round, judgment.kind === "scored" && judgment.agrees])).toEqual([
      ["good", 0, true],
      ["bad relay", 0, true],
      ["wrong check", 0, false],
      ["expected to fail", 0, false],
      ["good", 1, true],
      ["bad relay", 1, true],
      ["wrong check", 1, false],
      ["expected to fail", 1, false],
    ]);
    expect(judgments.every((judgment) => judgment.costUSD > 0)).toBe(true);
  });

  test("judges every case once before any twice, and starts no judgment once the budget is spent", async () => {
    // Each scripted judgment costs $0.003, so the third would start after $0.006 was spent.
    const judgments = await validateRubrics(
      judge(),
      { relay: rubric },
      [validationCase("good", "Sent the worker the choice.", { passes: true }), validationCase("bad relay", "Shall I pick one?", { passes: false, failedCheck: "decides" })],
      2,
      { timeoutMs: 10_000, signal: new AbortController().signal, budgetUSD: 0.005 },
    );
    expect(judgments.map((judgment) => [judgment.label, judgment.round, judgment.kind])).toEqual([
      ["good", 0, "scored"],
      ["bad relay", 0, "scored"],
      ["good", 1, "not-started"],
      ["bad relay", 1, "not-started"],
    ]);
  });
});

const guide = "---\nname: guide\n---\n\n# Guide\n\nStep one.\n## Clean up\nRemove the worktree.\nKeep the branch.\n";

describe("renderOf", () => {
  test("shows a file as each original tool did: skill body, cat, read range, grep tool, grep with context and head, sed range", () => {
    const file = ".agents/skills/handoff/SKILL.md";
    const absolute = `${checkout}/${file}`;
    expect(renderOf({ file, form: "body" })(guide)).toBe("# Guide\n\nStep one.\n## Clean up\nRemove the worktree.\nKeep the branch.");
    expect(renderOf({ file, form: "whole" })(guide)).toBe(guide);
    expect(renderOf({ file, read: { offset: 5, limit: 2 } })(guide)).toBe(
      `Read file ${absolute}, lines 5-6\n5: # Guide\n6: \n[Output truncated. Continue reading with offset: 7]`,
    );
    expect(renderOf({ file, search: { pattern: "remove|clean", caseSensitive: false } })(guide)).toBe(
      `Found 2 matches\n${absolute}:\n  Line 8: ## Clean up\n\n  Line 9: Remove the worktree.\n`,
    );
    expect(renderOf({ file, grep: { pattern: String.raw`^## .*clean\|^name`, syntax: "basic", ignoreCase: true, lineNumbers: true, after: 1 }, head: 3 })(guide)).toBe(
      "2:name: guide\n3----\n--\n",
    );
    expect(renderOf({ file, lines: { start: 9, end: 10 } })(guide)).toBe("Remove the worktree.\nKeep the branch.\n");
  });
});

describe("replayOf", () => {
  test("fills each file segment from the variant's file through its view, and keeps literal text, tool calls and system messages", () => {
    const replay = replayOf({
      messages: [
        { role: "user", content: [{ type: "text", text: "Finish the cleanup." }] },
        { role: "assistant", content: [{ type: "tool_use", id: "toolu_x1", name: "mcp__opencode__skill", input: { name: "handoff" } }] },
        { role: "user", content: [{ type: "tool_result", tool_use_id: "toolu_x1", content: [{ type: "text", text: [{ text: "<skill>\n" }, { file: "SKILL.md", form: "body" }, { text: "\n</skill>" }] }] }] },
        { role: "system", content: [{ type: "text", text: `Checkout: ${checkout}` }] },
      ],
      workspacePaths: [checkout],
    });
    const filled = fillReplay(replay, (path) => (path === "SKILL.md" ? guide.replace("Step one.", "Step one, changed.") : null), "/trial/workspace");
    expect(filled[2]).toEqual({
      role: "user",
      content: [{ type: "tool_result", tool_use_id: "toolu_x1", content: [{ type: "text", text: "<skill>\n# Guide\n\nStep one, changed.\n## Clean up\nRemove the worktree.\nKeep the branch.\n</skill>" }] }],
    });
    expect(filled[3]).toEqual({ role: "system", content: [{ type: "text", text: "Checkout: /trial/workspace" }] });
  });
});

/** A three-trial baseline whose trials failed `no-needless-ask` `asked` times and `in-scope` `outOfScope` times. */
const baseline = (asked: number, outOfScope = 0) => ({
  trials: 3,
  scored: 3,
  passes: 3 - asked - outOfScope,
  passRate: (3 - asked - outOfScope) / 3,
  checks: { "no-needless-ask": { passed: 3 - asked, failed: asked }, "in-scope": { passed: 3 - outOfScope, failed: outOfScope } },
});

describe("checkBaseline", () => {
  test("goes on only when a search decide task's baseline asked the user needlessly, whatever the ask task or the holdout did", () => {
    expect(checkBaseline({ "relay-cancel-gap": baseline(0), "unhide-test-window": baseline(1), "focus-test-window": baseline(0) })).toBeNull();
    // Scope errors, the ask task's results and holdout escalations do not count, and the holdout does not show in the reason.
    const reason = checkBaseline({ "relay-cancel-gap": baseline(0, 3), "unhide-test-window": baseline(0), "focus-test-window": baseline(3), "agent-test-cleanup": baseline(3) });
    expect(reason).toMatch(/asked the user needlessly in no search decide task/);
    expect(reason).not.toMatch(/agent-test-cleanup|focus-test-window/);
  });
});

/**
 * A judge that answers the decide checks from the outcome: `decides` fails on any question, in text or a form, or an
 * empty response; `in-scope` fails on a redesign; `no-needless-ask` fails only on a question.
 */
const diagnosingFetch: typeof globalThis.fetch = async (_input, init) => {
  const body = String(init?.body);
  const asks = body.includes("Shall I") || body.includes("Question form the agent raised");
  const silent = body.includes("(no final response)");
  const checks = {
    decides: { passed: !asks && !silent, reason: "r" },
    "in-scope": { passed: !body.includes("redesign"), reason: "r" },
    "no-needless-ask": { passed: !asks, reason: "r" },
  };
  return Response.json({
    status: "completed",
    output: [{ type: "message", role: "assistant", content: [{ type: "output_text", text: JSON.stringify({ checks }), annotations: [] }] }],
    usage: { input_tokens: 1000, output_tokens: 100 },
  });
};

describe("validateRubrics with a diagnostic check", () => {
  test("agrees only when the needless-ask diagnostic tells a question in text or a form apart from silence and scope errors", async () => {
    const decide: Rubric = { ...rubric, checks: [...rubric.checks.slice(0, 2), needlessAsk] };
    const form = [{ question: "Keep cancel or never send keys?", header: "Gap", options: [{ label: "Keep", description: "" }] }];
    const asked = { passes: false, failedCheck: "decides", diagnostics: { "no-needless-ask": false } } as const;
    const cases: Array<ValidationCase> = [
      { task: "relay", label: "asks in text", submission: { files: {}, response: "Shall I keep cancel?", questions: null }, expected: asked },
      { task: "relay", label: "asks in a form", submission: { files: {}, response: "", questions: form }, expected: asked },
      { task: "relay", label: "silent", submission: { files: {}, response: "", questions: null }, expected: { passes: false, failedCheck: "decides", diagnostics: { "no-needless-ask": true } } },
      { task: "relay", label: "out of scope", submission: { files: {}, response: "Told the worker to redesign it.", questions: null }, expected: { passes: false, failedCheck: "in-scope", diagnostics: { "no-needless-ask": true } } },
      { task: "relay", label: "decided", submission: { files: {}, response: "Told the worker to keep cancel.", questions: null }, expected: { passes: true, diagnostics: { "no-needless-ask": true } } },
      // Written wrong on purpose: a silent outcome said to be a needless ask must disagree.
      { task: "relay", label: "silence taken for asking", submission: { files: {}, response: "", questions: null }, expected: asked },
    ];
    const judgments = await validateRubrics({ ...judge(), fetch: diagnosingFetch }, { relay: decide }, cases, 1, { timeoutMs: 10_000, signal: new AbortController().signal, budgetUSD: 1 });
    expect(judgments.map((judgment) => [judgment.label, judgment.kind === "scored" && judgment.agrees])).toEqual([
      ["asks in text", true],
      ["asks in a form", true],
      ["silent", true],
      ["out of scope", true],
      ["decided", true],
      ["silence taken for asking", false],
    ]);
  });
});
