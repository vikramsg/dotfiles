/**
 * Opt-in checks that a file-created or question stop condition ends a real sandboxed session, against a fake model
 * endpoint so no paid model is called. A synthetic fixture publishes a complete stop file with a Node script.
 */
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
function publishPlan(node: string): FixturePlan {
  const publish = `#!${node}
import { link, mkdir, unlink, writeFile } from "node:fs/promises";

const sent = new URL(${JSON.stringify(sent)}, import.meta.url);
const out = new URL("./", sent);
const staged = new URL(".staged", out);
await mkdir(out, { recursive: true });
await writeFile(staged, "Published\\n");
await link(staged, sent);
await unlink(staged);
`;
  return {
    committed: new Map([
      ["AGENTS.md", { content: Buffer.from("Run ./publish.mjs when asked to publish.\n"), executable: false }],
      ["publish.mjs", { content: Buffer.from(publish), executable: true }],
    ]),
    uncommitted: new Map(),
  };
}
const stopCondition: StopCondition = { kind: "file-created", path: sent };
const trial: Trial = { id: "t-stop", experimentId: "real", variant: "baseline", index: 0 };
const run = () =>
  runTrial(
    real.host,
    hostGit(real.repository, process.env),
    trial,
    { prompt: "Publish the note.", stopCondition, harness, outcome: { kind: "files", paths: [sent] }, plan: publishPlan(real.host.runtime.node), timeoutMs: 120_000 },
    AbortSignal.timeout(150_000),
  );

describe("file-created stop condition", () => {
  test("interrupts the session once the file is published, and captures the file", async () => {
    real.upstream.setScript([
      { tool: "shell", arguments: { command: "./publish.mjs", description: "Publish the note" } },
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
      hostGit(real.repository, process.env),
      { ...trial, id: "t-question" },
      { prompt: "Deploy the change.", stopCondition: { kind: "question" }, harness: asking, outcome: { kind: "response" }, plan: publishPlan(real.host.runtime.node), timeoutMs: 120_000 },
      AbortSignal.timeout(150_000),
    );

    expect(outcome).toMatchObject({
      kind: "captured",
      session: { end: { kind: "asked", questions: [{ header: "Target", question: question.question, options: question.options, multiple: false }] } },
    });
  });
});
