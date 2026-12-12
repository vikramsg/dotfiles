import { createServer } from "node:http";
import type { IncomingHttpHeaders } from "node:http";
import { afterAll, beforeAll, describe, expect, test } from "vitest";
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
  relay = await startRelay({ upstream: new URL(`http://127.0.0.1:${port}/openai/v1`), model: "m", apiKey: "real-key", maxRequestsPerToken: 2 });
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
