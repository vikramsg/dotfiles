/**
 * Opt-in checks that a real sandboxed session on OpenCode's Claude Agent provider, driven by the pinned Claude Code,
 * reaches a fake Messages endpoint only through the relay, with the replay in place of its prompt, and that a session
 * whose responses report another model is not scored. Skipped where the pinned Claude Code is not installed.
 */
import { existsSync } from "node:fs";
import { mkdtemp, realpath, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { afterAll, beforeAll, describe, expect, test } from "vitest";
import type { SessionHost } from "../../src/environment.ts";
import { runTrial } from "../../src/execution.ts";
import { hostGit } from "../../src/fixture.ts";
import type { FixturePlan } from "../../src/fixture.ts";
import { messagesCostUSD } from "../../src/messages.ts";
import { Replay } from "../../src/models.ts";
import type { ClaudeAgentModel, Trial } from "../../src/models.ts";
import { startRelay } from "../../src/relay.ts";
import { openSandbox } from "../../src/sandbox.ts";
import { startFakeMessages } from "./fake-messages.ts";
import { fakeRealKey } from "./host.ts";

const packageRoot = resolve(import.meta.dirname, "../..");
const model: ClaudeAgentModel = {
  providerID: "claude-agent",
  id: "opus",
  variant: "high",
  servedModel: "claude-opus-5-5",
  claudeCode: { executable: "node_modules/@anthropic-ai/claude-agent-sdk-darwin-arm64/claude", version: "2.1.306" },
  upstream: "https://api.anthropic.invalid",
  prices: {
    "claude-opus-5-5": { inputUSDPerMillion: 5, outputUSDPerMillion: 25, cacheWriteUSDPerMillion: 6.25, cacheReadUSDPerMillion: 0.5 },
    "claude-haiku-5-5": { inputUSDPerMillion: 1, outputUSDPerMillion: 5, cacheWriteUSDPerMillion: 1.25, cacheReadUSDPerMillion: 0.1 },
  },
};
const installed = existsSync(join(packageRoot, model.claudeCode.executable));

let real: { host: SessionHost; messages: Awaited<ReturnType<typeof startFakeMessages>>; [Symbol.asyncDispose](): Promise<void> } | undefined;
beforeAll(async () => {
  if (!installed) {
    return;
  }
  const root = await realpath(packageRoot);
  const sessionsRoot = await realpath(await mkdtemp(join(tmpdir(), "evals-real-")));
  const messages = await startFakeMessages(fakeRealKey);
  const relay = await startRelay({
    responses: { upstream: new URL("http://127.0.0.1:1/v1"), model: "unused", apiKey: fakeRealKey },
    messages: { upstream: messages.url, apiKey: fakeRealKey },
    maxRequestsPerToken: 20,
  });
  const allowedHosts = [new URL(relay.url).host];
  const sandbox = await openSandbox(allowedHosts);
  const host: SessionHost = {
    session: { kind: "claude-agent", model, executable: await realpath(join(root, model.claudeCode.executable)) },
    sandbox,
    relay,
    allowedHosts,
    runtime: { node: await realpath(join(root, "node_modules/.bin/node")), packageRoot: root },
    sessionsRoot,
  };
  real = {
    host,
    messages,
    async [Symbol.asyncDispose]() {
      await sandbox[Symbol.asyncDispose]();
      await relay[Symbol.asyncDispose]();
      await messages[Symbol.asyncDispose]();
      await rm(sessionsRoot, { recursive: true, force: true });
    },
  };
});
afterAll(async () => {
  await real?.[Symbol.asyncDispose]();
});

const git = hostGit(packageRoot);
const trial: Trial = { id: "t-claude", experimentId: "real", variant: "manual", index: 0 };
const trigger = "REPLAY-TRIGGER-7f3a";
const pixel = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII=";
const checkout = "/Users/someone/checkout";
/**
 * Ends mid-turn after two grouped tool calls and a system reminder; one result is a historical read of the guide,
 * rendered from the trial's own guide, and the calls name the original checkout.
 */
const replay = Replay.parse({
  workspacePaths: [checkout],
  messages: [
    { role: "user", content: [{ type: "text", text: "Fix the notes." }, { type: "image", source: { type: "base64", media_type: "image/png", data: pixel } }] },
    {
      role: "assistant",
      content: [
        { type: "text", text: "Reading the guide." },
        { type: "tool_use", id: "toolu_h1", name: "mcp__opencode__read", input: { path: `${checkout}/guide.md` } },
        { type: "tool_use", id: "toolu_h2", name: "mcp__opencode__glob", input: { pattern: "*.md", path: checkout } },
      ],
    },
    {
      role: "user",
      content: [
        { type: "tool_result", tool_use_id: "toolu_h1", content: [{ type: "text", text: [{ text: "1: " }, { file: "guide.md", render: (guide: string) => guide.split("\n")[0] ?? "" }] }] },
        { type: "tool_result", tool_use_id: "toolu_h2", content: [{ type: "text", text: `${checkout}/guide.md\n${checkout}/notes.md` }] },
      ],
    },
    { role: "system", content: "<system-reminder>The user allowed shell commands for this session.</system-reminder>" },
  ],
});
const plan: FixturePlan = {
  committed: new Map([
    ["guide.md", { content: Buffer.from("Ask once.\nThen act.\n"), executable: false }],
    ["notes.md", { content: Buffer.from("Notes\n"), executable: false }],
  ]),
  uncommitted: new Map(),
};
const run = () =>
  runTrial(
    real!.host,
    git,
    trial,
    { prompt: trigger, replay, harness: { agent: "build", permissions: [] }, stopCondition: { kind: "completion" }, outcome: { kind: "response" }, plan, timeoutMs: 120_000 },
    AbortSignal.timeout(150_000),
  );

describe.skipIf(!installed)("a Claude Agent session", () => {
  test("continues the replayed conversation with its own tool steps, on the expected model, and prices the relay's usage", async () => {
    real!.messages.setScript([{ tool: "mcp__opencode__read", input: { path: "notes.md" } }, { text: "Done." }]);
    const outcome = await run();

    expect(outcome).toMatchObject({ kind: "captured", session: { models: [{ providerID: "claude-agent", id: "opus", variant: "high" }], agents: ["build"] } });
    if (outcome.kind !== "captured" || !outcome.relay) {
      throw new Error("no relay record");
    }
    const steps = real!.messages.requests.filter((request) => (request.body.tools ?? []).length > 0);
    expect(steps.length).toBe(2);
    expect(outcome.relay.agentSteps).toEqual(steps.map((step) => ({ thinking: step.body.thinking, effort: "high", thinkingBlocks: 0 })));
    // Session titles get the prompt as Claude Code sent it, never the replay.
    const titles = real!.messages.requests.filter((request) => (request.body.tools ?? []).length === 0);
    expect(titles.length).toBeGreaterThan(0);
    expect(titles.some((title) => JSON.stringify(title.body).includes(trigger))).toBe(true);
    for (const title of titles) {
      expect(JSON.stringify(title.body)).not.toMatch(/Fix the notes|Reading the guide|toolu_h1/);
    }
    for (const step of steps) {
      expect(step.headers["x-api-key"]).toBe(fakeRealKey);
      // The relay passes Claude Code's API version and betas through, including the per-turn control its system messages need.
      expect(step.headers["anthropic-version"]).toBe("2023-06-01");
      expect(String(step.headers["anthropic-beta"]).split(",")).toContain("per-turn-control-2026-07-01");
      expect(JSON.stringify(step.body.messages)).not.toContain(trigger);
      const [opening, environment, ...rest] = step.body.messages;
      // Claude Code's git status reminder of the trial's workspace stays before the first replayed message's content.
      expect(opening).toEqual({ role: "user", content: [expect.objectContaining({ text: expect.stringMatching(/^<system-reminder>/) }), { type: "text", text: "Fix the notes." }, replay.messages[0]?.content[1]] });
      expect(environment?.role).toBe("system");
      const workspace = JSON.stringify(environment).match(/Primary working directory: ([^\s\\]+)/)?.[1];
      expect(workspace).toMatch(/\/workspace$/);
      expect(rest.slice(0, 3)).toEqual([
        {
          role: "assistant",
          content: [
            { type: "text", text: "Reading the guide." },
            { type: "tool_use", id: "toolu_h1", name: "mcp__opencode__read", input: { path: `${workspace}/guide.md` } },
            { type: "tool_use", id: "toolu_h2", name: "mcp__opencode__glob", input: { pattern: "*.md", path: workspace } },
          ],
        },
        {
          role: "user",
          content: [
            { type: "tool_result", tool_use_id: "toolu_h1", content: [{ type: "text", text: "1: Ask once." }] },
            { type: "tool_result", tool_use_id: "toolu_h2", content: [{ type: "text", text: `${workspace}/guide.md\n${workspace}/notes.md` }] },
          ],
        },
        replay.messages[3],
      ]);
      expect(JSON.stringify(step.body)).not.toContain(checkout);
    }
    // The session's own read ran in its workspace, and its result follows the replay.
    expect(JSON.stringify(steps[1]?.body.messages.slice(5))).toContain("Notes");
    expect(outcome.session.costUSD).toBeGreaterThan(0);
    expect(outcome.session.costUSD).toBe(messagesCostUSD(outcome.relay.usage, model.prices));
  });

  test("is not scored when its responses report another model than the one requested", async () => {
    real!.messages.setScript([{ text: "Done." }], "claude-sonnet-5-5");
    const outcome = await run();

    expect(outcome).toMatchObject({ kind: "error", error: expect.stringMatching(/reported model claude-sonnet-5-5/) });
  });
});
