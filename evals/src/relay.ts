/**
 * Host-side model relay. Sessions in the sandbox hold only a synthetic per-session token; the relay checks it, checks
 * the request against what the token allows, and forwards it to the configured upstream with the real key. The real
 * keys never enter a sandbox, a request body or a log.
 *
 * A Responses token, for task sessions on the run's model and for judge and optimizer calls, may call `/v1/responses`
 * for that one model. A Messages token, for a Claude Agent session, may call `/v1/messages` under its grant: see
 * `checkAgentStep` for agent steps; an auxiliary request may only name a priced model, a few times per session. The
 * relay keeps a record of each Messages token's requests until it is revoked.
 */
import { randomBytes } from "node:crypto";
import { createServer } from "node:http";
import type { IncomingMessage, ServerResponse } from "node:http";
import { Readable, Transform } from "node:stream";
import { buffer } from "node:stream/consumers";
import { pipeline } from "node:stream/promises";
import { checkAgentStep, isAgentStep, parseJson, responseUsage } from "./messages.ts";
import type { Body, Json, MessagesGrant } from "./messages.ts";
import type { RelayRecord } from "./models.ts";

export type RelayOptions = {
  /** The Responses API root, for example `https://<host>/openai/v1`, and the one model it may be asked for. */
  responses: { upstream: URL; model: string; apiKey: string };
  /** The Anthropic API root, for example `https://api.anthropic.com`; absent, no Messages token can be issued. */
  messages?: { upstream: URL; apiKey: string };
  /** Caps each token's requests, so a looping session cannot run up cost without bound. */
  maxRequestsPerToken: number;
};

/** What the relay saw of one Messages token: its checked requests, and why it refused or flagged any. */
export type MessagesRecord = { record: RelayRecord; violations: Array<string> };

export type Relay = {
  /** The Responses API root sessions and judges use in place of the upstream root. */
  url: string;
  /** The root a Claude Agent session uses as its Anthropic base URL. */
  messagesURL: string;
  issueToken(): string;
  issueMessagesToken(grant: MessagesGrant): string;
  /** The record of a Messages token; read it before revoking the token. */
  messagesRecord(token: string): MessagesRecord | undefined;
  revokeToken(token: string): void;
  [Symbol.asyncDispose](): Promise<void>;
};

/** Bounds a Claude Agent session's auxiliary requests: a fresh session makes three session-title requests. */
const maxAuxiliaryRequests = 6;

type MessagesState = MessagesRecord & { grant: MessagesGrant; previous: Array<Json> | undefined };
type TokenState = { used: number } & ({ route: "responses" } | ({ route: "messages" } & MessagesState));

function tokenOf(request: IncomingMessage): string | undefined {
  for (const header of ["api-key", "x-api-key"]) {
    const value = request.headers[header];
    if (typeof value === "string") {
      return value;
    }
  }
  return request.headers.authorization?.match(/^Bearer (.+)$/)?.[1];
}

/** Forwards `body` to `url` and pipes the answer back; resolves with the answer's text once it has been sent. */
async function forward(request: IncomingMessage, response: ServerResponse, url: URL, headers: Record<string, string>, body: Buffer | string): Promise<{ contentType: string; text: string } | undefined> {
  // A session that disconnects, such as one stopped by its stop condition, cancels its upstream request too, so the
  // provider does not keep working on an answer nobody reads.
  const disconnected = new AbortController();
  response.once("close", () => disconnected.abort());
  try {
    const upstream = await fetch(url, { method: "POST", headers, body, redirect: "error", signal: disconnected.signal });
    const contentType = upstream.headers.get("content-type") ?? "application/json";
    response.writeHead(upstream.status, { "content-type": contentType });
    const chunks: Array<Buffer> = [];
    const keep = new Transform({
      transform(chunk: Buffer, _encoding, done) {
        chunks.push(chunk);
        done(null, chunk);
      },
    });
    if (upstream.body) {
      await pipeline(Readable.fromWeb(upstream.body), keep, response);
    } else {
      response.end();
    }
    return { contentType, text: Buffer.concat(chunks).toString() };
  } catch {
    // A failed upstream or a closed session fails this request only.
    if (!response.headersSent) {
      response.writeHead(502);
    }
    response.destroy();
    return undefined;
  }
}

/** Refuses a Messages request with an Anthropic-shaped error, so Claude Code reports it, and records why. */
function refuse(response: ServerResponse, state: MessagesState, status: number, reason: string) {
  state.violations.push(reason);
  response.writeHead(status, { "content-type": "application/json" }).end(JSON.stringify({ type: "error", error: { type: "permission_error", message: reason } }));
}

/** Starts the relay on a free loopback port. Dispose it to stop it and drop every token. */
export async function startRelay(options: RelayOptions): Promise<Relay> {
  const tokens = new Map<string, TokenState>();

  const handleResponses = async (request: IncomingMessage, response: ServerResponse, body: Buffer) => {
    let model: unknown;
    try {
      const parsed: unknown = JSON.parse(body.toString());
      model = typeof parsed === "object" && parsed !== null && "model" in parsed ? parsed.model : undefined;
    } catch {
      return void response.writeHead(400).end();
    }
    if (model !== options.responses.model) {
      return void response.writeHead(403).end();
    }
    const { upstream, apiKey } = options.responses;
    await forward(request, response, new URL(`${upstream.pathname.replace(/\/$/, "")}/responses`, upstream), { "content-type": "application/json", "api-key": apiKey }, body);
  };

  const handleMessages = async (request: IncomingMessage, response: ServerResponse, body: Buffer, state: MessagesState, search: string) => {
    let parsed: Json;
    try {
      parsed = parseJson(body.toString());
    } catch {
      return void response.writeHead(400).end();
    }
    if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) {
      return void response.writeHead(400).end();
    }
    const requested: Body = parsed;
    const { grant } = state;
    let sent: string;
    let step: { thinking: Json; effort: string } | undefined;
    if (isAgentStep(requested)) {
      const checked = checkAgentStep(requested, request.headers["user-agent"], grant, state.previous);
      if (checked.kind === "refuse") {
        return refuse(response, state, 403, checked.reason);
      }
      state.previous = checked.messages;
      step = checked.requested;
      sent = JSON.stringify(checked.body);
    } else {
      const { model } = requested;
      if (typeof model !== "string" || !grant.auxiliaryModels.includes(model)) {
        return refuse(response, state, 403, `an auxiliary request named ${String(model)}, which has no price`);
      }
      if (state.record.auxiliaryRequests >= maxAuxiliaryRequests) {
        return refuse(response, state, 429, `the session made more than ${maxAuxiliaryRequests} auxiliary requests`);
      }
      state.record.auxiliaryRequests += 1;
      sent = body.toString();
    }
    const messages = options.messages;
    if (!messages) {
      return void response.writeHead(404).end();
    }
    const headers: Record<string, string> = { "content-type": "application/json", "x-api-key": messages.apiKey };
    for (const name of ["anthropic-version", "anthropic-beta", "user-agent"]) {
      const value = request.headers[name];
      if (typeof value === "string") {
        headers[name] = value;
      }
    }
    const answered = await forward(request, response, new URL(`${messages.upstream.pathname.replace(/\/$/, "")}/v1/messages${search}`, messages.upstream), headers, sent);
    const reported = answered && responseUsage(answered.contentType, answered.text);
    if (!reported) {
      return;
    }
    state.record.usage.push(reported.usage);
    const requestedModel = requested.model;
    if (reported.model !== requestedModel) {
      state.violations.push(`a response reported model ${reported.model} for a request for ${String(requestedModel)}`);
    }
    if (step) {
      state.record.agentSteps.push({ thinking: step.thinking, effort: step.effort, thinkingBlocks: reported.thinkingBlocks });
    }
  };

  const handle = async (request: IncomingMessage, response: ServerResponse) => {
    const token = tokenOf(request);
    const state = token === undefined ? undefined : tokens.get(token);
    if (state === undefined) {
      return void response.writeHead(401).end();
    }
    const url = new URL(request.url ?? "/", "http://relay");
    const route = url.pathname === "/v1/responses" && url.search === "" ? "responses" : url.pathname === "/v1/messages" && ["", "?beta=true"].includes(url.search) ? "messages" : undefined;
    if (request.method !== "POST" || route !== state.route) {
      return void response.writeHead(404).end();
    }
    if (state.used >= options.maxRequestsPerToken) {
      return void response.writeHead(429).end();
    }
    state.used += 1;
    let body: Buffer;
    try {
      body = await buffer(request);
    } catch {
      // An aborted upload fails this request only.
      return void response.writeHead(400).end();
    }
    return state.route === "responses" ? handleResponses(request, response, body) : handleMessages(request, response, body, state, url.search);
  };
  // `handle` answers every failure on its own response, so there is nothing left to await.
  const server = createServer((request, response) => void handle(request, response));
  await new Promise<void>((resolve) => {
    server.listen(0, "127.0.0.1", resolve);
  });
  const address = server.address();
  if (address === null || typeof address === "string") {
    throw new Error("the relay is not listening on a TCP port");
  }
  const root = `http://127.0.0.1:${address.port}`;
  const issue = (state: TokenState) => {
    const token = randomBytes(24).toString("hex");
    tokens.set(token, state);
    return token;
  };
  return {
    url: `${root}/v1`,
    messagesURL: root,
    issueToken: () => issue({ route: "responses", used: 0 }),
    issueMessagesToken(grant) {
      if (!options.messages) {
        throw new Error("the relay has no Messages upstream");
      }
      return issue({ route: "messages", used: 0, grant, previous: undefined, violations: [], record: { agentSteps: [], auxiliaryRequests: 0, usage: [] } });
    },
    messagesRecord(token) {
      const state = tokens.get(token);
      return state?.route === "messages" ? { record: structuredClone(state.record), violations: [...state.violations] } : undefined;
    },
    revokeToken(token) {
      tokens.delete(token);
    },
    async [Symbol.asyncDispose]() {
      tokens.clear();
      server.closeAllConnections();
      await new Promise<void>((resolve) => {
        server.close(() => resolve());
      });
    },
  };
}
