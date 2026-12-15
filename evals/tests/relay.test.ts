import { createServer } from "node:http";
import type { IncomingHttpHeaders } from "node:http";
import { afterAll, beforeAll, describe, expect, test } from "vitest";
import { z } from "zod";
import { startRelay } from "../src/relay.ts";
import type { Relay } from "../src/relay.ts";

const seen: Array<{ path: string; headers: IncomingHttpHeaders; body: string }> = [];
/** Settles when the upstream receives a request whose input is "hold", and when that request's connection closes. */
const held = { received: Promise.withResolvers<void>(), closed: Promise.withResolvers<void>() };
const upstream = createServer((request, response) => {
  let body = "";
  request.on("data", (chunk) => (body += chunk));
  request.on("end", () => {
    seen.push({ path: request.url ?? "", headers: request.headers, body });
    if (body.includes('"hold"')) {
      // Never answers, like a provider still working on a response.
      response.on("close", () => held.closed.resolve());
      held.received.resolve();
      return;
    }
    response.writeHead(200, { "content-type": "text/event-stream" }).end("data: ok\n\n");
  });
});
let relay: Relay;

beforeAll(async () => {
  await new Promise<void>((resolve) => {
    upstream.listen(0, "127.0.0.1", resolve);
  });
  const address = upstream.address();
  if (address === null || typeof address === "string") {
    throw new Error("the upstream is not listening on a TCP port");
  }
  const { port } = address;
  relay = await startRelay({ responses: { upstream: new URL(`http://127.0.0.1:${port}/openai/v1`), model: "m", apiKey: "real-key" }, maxRequestsPerToken: 2 });
});
afterAll(async () => {
  await relay[Symbol.asyncDispose]();
  upstream.close();
});

const post = (token: string, body: object, path = "/responses") =>
  fetch(`${relay.url}${path}`, { method: "POST", headers: { "api-key": token }, body: JSON.stringify(body) });

describe("relay", () => {
  test("forwards a valid request to the upstream with the real key in place of the token", async () => {
    const token = relay.issueToken();
    const response = await post(token, { model: "m", input: "hi" });
    expect(response.status).toBe(200);
    expect(await response.text()).toBe("data: ok\n\n");
    expect(seen.at(-1)).toMatchObject({ path: "/openai/v1/responses", body: JSON.stringify({ model: "m", input: "hi" }) });
    expect(seen.at(-1)?.headers["api-key"]).toBe("real-key");
    expect(JSON.stringify(seen.at(-1)?.headers)).not.toContain(token);
  });

  test("cancels the upstream request when the session disconnects before the answer starts", async () => {
    const session = new AbortController();
    const request = fetch(`${relay.url}/responses`, { method: "POST", headers: { "api-key": relay.issueToken() }, body: JSON.stringify({ model: "m", input: "hold" }), signal: session.signal });
    await held.received.promise;
    session.abort();
    await expect(request).rejects.toThrow();
    await held.closed.promise;
  });

  test("forwards nothing for an unknown or revoked token, another model or path, or past the request cap", async () => {
    const before = seen.length;
    const token = relay.issueToken();
    const revoked = relay.issueToken();
    relay.revokeToken(revoked);
    expect((await post("guess", { model: "m" })).status).toBe(401);
    expect((await post(revoked, { model: "m" })).status).toBe(401);
    expect((await post(token, { model: "other" })).status).toBe(403);
    expect((await post(token, { model: "other" })).status).toBe(403);
    expect((await post(token, { model: "m" }, "/chat/completions")).status).toBe(404);
    expect((await post(token, { model: "m" })).status).toBe(429);
    expect(seen.length).toBe(before);
  });
});

const step = (messages: Array<object>, overrides: object = {}) => ({
  model: "claude-opus-5-5",
  output_config: { effort: "high" },
  thinking: { type: "adaptive" },
  tools: [{ name: "read" }],
  messages,
  stream: true,
  ...overrides,
});

/** A system message that only sets the per-turn effort, as Claude Code sends one. */
const effort = (level: "low" | "high") => ({ role: "system" as const, content: [], output_config: { effort: level } });

const MessagesBody = z.looseObject({ model: z.string(), messages: z.array(z.json()).optional() });

describe("relay Messages route", () => {
  const received: Array<{ path: string; headers: IncomingHttpHeaders; body: z.infer<typeof MessagesBody> }> = [];
  /** Answers each request as a stream reporting the requested model, unless it asks for `served`, and a thinking block. */
  let served: string | undefined;
  const anthropic = createServer((request, response) => {
    let body = "";
    request.on("data", (chunk) => (body += chunk));
    request.on("end", () => {
      const parsed = MessagesBody.parse(JSON.parse(body));
      received.push({ path: request.url ?? "", headers: request.headers, body: parsed });
      const events = [
        { type: "message_start", message: { model: served ?? parsed.model, usage: { input_tokens: 10, cache_creation_input_tokens: 2, cache_read_input_tokens: 3, output_tokens: 1 } } },
        { type: "content_block_start", index: 0, content_block: { type: "thinking", thinking: "" } },
        { type: "message_delta", usage: { output_tokens: 7 } },
      ];
      response.writeHead(200, { "content-type": "text/event-stream" }).end(events.map((event) => `event: ${event.type}\ndata: ${JSON.stringify(event)}\n\n`).join(""));
    });
  });
  let messagesRelay: Relay;
  beforeAll(async () => {
    await new Promise<void>((resolve) => {
      anthropic.listen(0, "127.0.0.1", resolve);
    });
    const address = anthropic.address();
    if (address === null || typeof address === "string") {
      throw new Error("the upstream is not listening on a TCP port");
    }
    messagesRelay = await startRelay({
      responses: { upstream: new URL("http://127.0.0.1:1/v1"), model: "m", apiKey: "real-key" },
      messages: { upstream: new URL(`http://127.0.0.1:${address.port}/gateway`), apiKey: "real-anthropic-key" },
      maxRequestsPerToken: 20,
    });
  });
  afterAll(async () => {
    await messagesRelay[Symbol.asyncDispose]();
    anthropic.close();
  });

  const history = [
    { role: "user" as const, content: [{ type: "text" as const, text: "Earlier question" }] },
    { role: "assistant" as const, content: [{ type: "tool_use" as const, id: "toolu_1", name: "read", input: { path: "a" } }] },
    { role: "user" as const, content: [{ type: "tool_result" as const, tool_use_id: "toolu_1", content: [{ type: "text" as const, text: "A" }] }] },
  ];
  const grant = { servedModel: "claude-opus-5-5", effort: "high", claudeCodeVersion: "2.1.306", auxiliaryModels: ["claude-opus-5-5", "claude-haiku-5-5"], replay: { trigger: "TRIGGER", history } };
  const environment = { role: "system", content: "<env>" };
  const send = (token: string, body: object, userAgent = "claude-cli/2.1.306 (external, sdk-ts)") =>
    fetch(`${messagesRelay.messagesURL}/v1/messages?beta=true`, {
      method: "POST",
      headers: { "x-api-key": token, "user-agent": userAgent, "anthropic-version": "2023-06-01", "anthropic-beta": "b1" },
      body: JSON.stringify(body),
    });
  const reminder = { type: "text", text: "<system-reminder>\n# gitStatus\n</system-reminder>\n" };
  const trigger = { role: "user", content: [reminder, { type: "text", text: "TRIGGER", cache_control: { type: "ephemeral" } }] };
  const opening = { role: "user", content: [reminder, ...history[0]!.content] };

  test("puts the history in place of the prompt, keeping Claude Code's reminders and environment block, and records each step's thinking and usage", async () => {
    const token = messagesRelay.issueMessagesToken(grant);
    const answer = { role: "assistant", content: [{ type: "text", text: "Done" }] };
    // Claude Code sends the environment block as text blocks first and as a string in later steps.
    const environmentBlocks = { role: "system", content: [{ type: "text", text: "<env>" }] };
    const first = await send(token, step([trigger, environmentBlocks]));
    expect(first.status).toBe(200);
    await first.text();
    const second = await send(token, step([{ ...trigger, content: [reminder, { type: "text", text: "TRIGGER" }] }, environment, answer, { role: "user", content: "go on" }]));
    await second.text();

    const [one, two] = received.slice(-2);
    expect(one?.path).toBe("/gateway/v1/messages?beta=true");
    expect(one?.headers).toMatchObject({ "x-api-key": "real-anthropic-key", "anthropic-version": "2023-06-01", "anthropic-beta": "b1" });
    expect(JSON.stringify(one?.headers)).not.toContain(token);
    expect(one?.body.messages).toEqual([opening, environmentBlocks, history[1], history[2]]);
    expect(two?.body.messages).toEqual([opening, environment, history[1], history[2], answer, { role: "user", content: "go on" }]);
    expect(messagesRelay.messagesRecord(token)).toEqual({
      violations: [],
      record: {
        agentSteps: [0, 1].map(() => ({ thinking: { type: "adaptive" }, effort: "high", thinkingBlocks: 1 })),
        auxiliaryRequests: 0,
        usage: [0, 1].map(() => ({ model: "claude-opus-5-5", input: 10, output: 7, cacheWrite: 2, cacheRead: 3 })),
      },
    });
  });

  test("forwards no agent step on another model, effort or per-turn effort or Claude Code, or with a missing, duplicated or truncated prefix", async () => {
    const before = received.length;
    const refused: Array<[object, string | undefined, RegExp]> = [
      [step([trigger], { model: "claude-sonnet-5-5" }), undefined, /requested claude-sonnet-5-5/],
      [step([trigger], { output_config: { effort: "low" } }), undefined, /effort low/],
      [step([trigger]), "claude-cli/2.1.300 (external)", /Claude Code 2.1.300/],
      [step([trigger, { role: "system", content: [], output_config: { effort: "low" } }]), undefined, /per-turn effort is low/],
      [step([{ role: "user", content: "something else" }]), undefined, /prefix is missing/],
      [step([trigger, { role: "assistant", content: "x" }, trigger]), undefined, /prefix is duplicated/],
    ];
    for (const [body, userAgent, reason] of refused) {
      const token = messagesRelay.issueMessagesToken(grant);
      const response = await send(token, body, userAgent);
      expect(response.status).toBe(403);
      expect(messagesRelay.messagesRecord(token)?.violations).toEqual([expect.stringMatching(reason)]);
    }
    const lowered = messagesRelay.issueMessagesToken({ ...grant, replay: { ...grant.replay, history: [...history, { role: "system" as const, content: [], output_config: { effort: "low" as const } }] } });
    expect((await send(lowered, step([trigger, environment]))).status).toBe(403);
    expect(messagesRelay.messagesRecord(lowered)?.violations).toEqual([expect.stringMatching(/per-turn effort is low/)]);
    expect(received.length).toBe(before);

    // An earlier turn's effort that a later one supersedes is history, not this step's setting.
    const [first, ...others] = history;
    const superseded = messagesRelay.issueMessagesToken({ ...grant, replay: { ...grant.replay, history: [first!, effort("low"), ...others, effort("high")] } });
    const forwarded = await send(superseded, step([trigger, environment]));
    expect(forwarded.status).toBe(200);
    await forwarded.text();

    const token = messagesRelay.issueMessagesToken(grant);
    await (await send(token, step([trigger, environment, { role: "assistant", content: "a" }, { role: "user", content: "b" }]))).text();
    expect((await send(token, step([trigger, environment, { role: "user", content: "summary" }]))).status).toBe(403);
    expect(messagesRelay.messagesRecord(token)?.violations).toEqual([expect.stringMatching(/prefix is truncated/)]);
  });

  test("forwards an auxiliary request as sent, only for a priced model and a few times per session", async () => {
    const token = messagesRelay.issueMessagesToken(grant);
    const title = { model: "claude-haiku-5-5", messages: [trigger], stream: true };
    for (let index = 0; index < 6; index += 1) {
      expect((await send(token, title)).status).toBe(200);
    }
    expect(received.at(-1)?.body).toEqual(title);
    expect((await send(token, title)).status).toBe(429);
    const other = messagesRelay.issueMessagesToken(grant);
    expect((await send(other, { ...title, model: "claude-unpriced" })).status).toBe(403);
    expect(messagesRelay.messagesRecord(token)?.record.auxiliaryRequests).toBe(6);
  });

  test("flags a response that reports another model than requested", async () => {
    const token = messagesRelay.issueMessagesToken(grant);
    served = "claude-sonnet-5-5";
    try {
      await (await send(token, step([trigger, environment]))).text();
    } finally {
      served = undefined;
    }
    expect(messagesRelay.messagesRecord(token)?.violations).toEqual([expect.stringMatching(/reported model claude-sonnet-5-5/)]);
  });
});
