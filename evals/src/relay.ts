/**
 * Host-side model relay. Sessions in the sandbox hold only a synthetic per-session token; the relay checks it, checks
 * the request is for the one configured model, and forwards it to the one configured upstream with the real key. The
 * real key never enters a sandbox, a request body or a log.
 */
import { randomBytes } from "node:crypto";
import { createServer } from "node:http";
import type { IncomingMessage, ServerResponse } from "node:http";
import { Readable } from "node:stream";
import { buffer } from "node:stream/consumers";
import { pipeline } from "node:stream/promises";

export type RelayOptions = {
  /** The upstream API root, for example `https://<host>/openai/v1`. Only `<root>/responses` is forwarded. */
  upstream: URL;
  model: string;
  apiKey: string;
  /** Caps each token's requests, so a looping session cannot run up cost without bound. */
  maxRequestsPerToken: number;
};

export type Relay = {
  /** The API root sessions use in place of the upstream root. */
  url: string;
  issueToken(): string;
  revokeToken(token: string): void;
  [Symbol.asyncDispose](): Promise<void>;
};

function tokenOf(request: IncomingMessage): string | undefined {
  const apiKey = request.headers["api-key"];
  if (typeof apiKey === "string") {
    return apiKey;
  }
  return request.headers.authorization?.match(/^Bearer (.+)$/)?.[1];
}

/** Starts the relay on a free loopback port. Dispose it to stop it and drop every token. */
export async function startRelay(options: RelayOptions): Promise<Relay> {
  const counts = new Map<string, number>();
  const basePath = "/v1";
  const handle = async (request: IncomingMessage, response: ServerResponse) => {
    const token = tokenOf(request);
    const used = token === undefined ? undefined : counts.get(token);
    if (token === undefined || used === undefined) {
      return void response.writeHead(401).end();
    }
    if (request.method !== "POST" || request.url !== `${basePath}/responses`) {
      return void response.writeHead(404).end();
    }
    if (used >= options.maxRequestsPerToken) {
      return void response.writeHead(429).end();
    }
    counts.set(token, used + 1);
    let body: Buffer;
    let model: unknown;
    try {
      body = await buffer(request);
      const parsed: unknown = JSON.parse(body.toString());
      model = typeof parsed === "object" && parsed !== null && "model" in parsed ? parsed.model : undefined;
    } catch {
      // An aborted upload or a body that is not JSON fails this request only.
      return void response.writeHead(400).end();
    }
    if (model !== options.model) {
      return void response.writeHead(403).end();
    }
    // A session that disconnects, such as one stopped by its stop condition, cancels its upstream request too, so the
    // provider does not keep working on an answer nobody reads.
    const disconnected = new AbortController();
    response.once("close", () => disconnected.abort());
    try {
      const upstream = await fetch(new URL(`${options.upstream.pathname.replace(/\/$/, "")}/responses`, options.upstream), {
        method: "POST",
        headers: { "content-type": "application/json", "api-key": options.apiKey },
        body,
        redirect: "error",
        signal: disconnected.signal,
      });
      response.writeHead(upstream.status, { "content-type": upstream.headers.get("content-type") ?? "application/json" });
      if (upstream.body) {
        await pipeline(Readable.fromWeb(upstream.body), response);
      } else {
        response.end();
      }
    } catch {
      // A failed upstream or a closed session fails this request only.
      if (!response.headersSent) {
        response.writeHead(502);
      }
      response.destroy();
    }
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
  const { port } = address;
  return {
    url: `http://127.0.0.1:${port}${basePath}`,
    issueToken() {
      const token = randomBytes(24).toString("hex");
      counts.set(token, 0);
      return token;
    },
    revokeToken(token) {
      counts.delete(token);
    },
    async [Symbol.asyncDispose]() {
      counts.clear();
      server.closeAllConnections();
      await new Promise<void>((resolve) => {
        server.close(() => resolve());
      });
    },
  };
}
