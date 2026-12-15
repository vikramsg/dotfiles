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

const summary = (passes: number) => ({ trials: 3, scored: 3, passes, passRate: passes / 3 });

describe("checkBaseline", () => {
  test("goes on when a search task's baseline reproduces its historical decision, and stops when none does, whatever the holdout did", () => {
    const reproducing = { "relay-cancel-gap": summary(2), "unhide-test-window": summary(3), "focus-test-window": summary(0) };
    expect(checkBaseline(reproducing)).toBeNull();
    // Holdout results neither change the decision nor show in its reason.
    const none = { "relay-cancel-gap": summary(3), "unhide-test-window": summary(3), "focus-test-window": summary(0), "agent-test-cleanup": summary(0) };
    const reason = checkBaseline(none);
    expect(reason).toMatch(/reproduces no search task/);
    expect(reason).not.toMatch(/agent-test-cleanup/);
  });
});
