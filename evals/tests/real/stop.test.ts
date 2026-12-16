/**
 * Opt-in checks that a file-created or question stop condition ends a real sandboxed session, against a fake model
 * endpoint so no paid model is called. The fixture is synthetic: one instruction file and a uv-backed script that
 * publishes the stop file, so a fixture's own uv scripts are shown to run in the sandbox too.
 */
import { resolve } from "node:path";
import { afterAll, beforeAll, describe, expect, test } from "vitest";
import { runTrial } from "../../src/execution.ts";
import { hostGit } from "../../src/fixture.ts";
import type { FixturePlan } from "../../src/fixture.ts";
import type { StopCondition, Trial } from "../../src/models.ts";
import { harness, startRealHost } from "./host.ts";

let real: Awaited<ReturnType<typeof startRealHost>>;
beforeAll(async () => {
  real = await startRealHost();
});
afterAll(async () => {
  await real?.[Symbol.asyncDispose]();
});

const sent = "out/sent.md";
const publish = `#!/usr/bin/env -S uv run --no-project --script
# /// script
# requires-python = ">=3.12"
# dependencies = []
# ///
"""Publishes ${sent} complete, in one step."""

import os
from pathlib import Path

out = Path(__file__).resolve().parent / "out"
out.mkdir(exist_ok=True)
staged = out / ".staged"
staged.write_text("Published\\n")
os.link(staged, out / "sent.md")
staged.unlink()
`;
const plan: FixturePlan = {
  committed: new Map([
    ["AGENTS.md", { content: Buffer.from("Run ./publish.py when asked to publish.\n"), executable: false }],
    ["publish.py", { content: Buffer.from(publish), executable: true }],
  ]),
  uncommitted: new Map(),
};
const stopCondition: StopCondition = { kind: "file-created", path: sent };
const git = hostGit(resolve(import.meta.dirname, "../.."));
const trial: Trial = { id: "t-stop", experimentId: "real", variant: "baseline", index: 0 };
const run = () =>
  runTrial(
    real.host,
    git,
    trial,
    { prompt: "Publish the note.", stopCondition, harness, outcome: { kind: "files", paths: [sent] }, plan, timeoutMs: 120_000 },
    AbortSignal.timeout(150_000),
  );

describe("file-created stop condition", () => {
  test("interrupts the session once the file is published, and captures the file", async () => {
    real.upstream.setScript([
      { tool: "shell", arguments: { command: "./publish.py", description: "Publish the note" } },
      // The next model step never answers, so only the interrupt can end the session.
      { hold: true },
    ]);
    const outcome = await run();

    expect(outcome).toMatchObject({ kind: "captured", files: { [sent]: "Published\n" }, session: { end: { kind: "stopped", path: sent } } });
  });

  test("a session that finishes without the file is captured with it missing", async () => {
    real.upstream.setScript([{ text: "Nothing to publish." }]);
    const outcome = await run();

    expect(outcome).toMatchObject({ kind: "captured", files: { [sent]: null }, session: { end: { kind: "finished", outcome: "succeeded" } } });
  });
});

describe("question stop condition", () => {
  test("interrupts the session at the agent's first question and captures its questions and options", async () => {
    const question = {
      question: "Deploy to staging or production?",
      header: "Target",
      options: [
        { label: "Staging", description: "Safe to try" },
        { label: "Production", description: "Real users" },
      ],
    };
    // The question tool waits for the user's answer, so only the interrupt can end the session.
    real.upstream.setScript([{ tool: "question", arguments: { questions: [question] } }]);
    const asking = { ...harness, permissions: [{ action: "question", resource: "*", effect: "allow" as const }] };
    const outcome = await runTrial(
      real.host,
      git,
      { ...trial, id: "t-question" },
      { prompt: "Deploy the change.", stopCondition: { kind: "question" }, harness: asking, outcome: { kind: "response" }, plan, timeoutMs: 120_000 },
      AbortSignal.timeout(150_000),
    );

    expect(outcome).toMatchObject({
      kind: "captured",
      session: { end: { kind: "asked", questions: [{ header: "Target", question: question.question, options: question.options, multiple: false }] } },
    });
  });
});
