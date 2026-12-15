import { createServer } from "node:http";
import type { IncomingHttpHeaders, ServerResponse } from "node:http";
import { z } from "zod";

/** The request fields the tests read; the rest of the body is kept as sent. */
const MessagesBody = z.looseObject({
  model: z.string(),
  messages: z.array(z.looseObject({ role: z.string(), content: z.unknown() })),
  tools: z.array(z.unknown()).optional(),
  stream: z.boolean().optional(),
});
export type MessagesRequest = { path: string; headers: IncomingHttpHeaders; body: z.infer<typeof MessagesBody> };

type Json = z.infer<ReturnType<typeof z.json>>;

/** One scripted agent step: call a tool with JSON input, or answer with text. */
export type Step = { tool: string; input: { [key: string]: Json } } | { text: string };

function stream(response: ServerResponse, message: { id: string; model: string; usage: { [key: string]: number } }, step: Step, callId: string) {
  const send = (event: { [key: string]: Json }) => response.write(`event: ${event.type}\ndata: ${JSON.stringify(event)}\n\n`);
  response.writeHead(200, { "content-type": "text/event-stream" });
  send({ type: "message_start", message: { ...message, type: "message", role: "assistant", content: [], stop_reason: null, stop_sequence: null } });
  if ("tool" in step) {
    send({ type: "content_block_start", index: 0, content_block: { type: "tool_use", id: callId, name: step.tool, input: {} } });
    send({ type: "content_block_delta", index: 0, delta: { type: "input_json_delta", partial_json: JSON.stringify(step.input) } });
  } else {
    send({ type: "content_block_start", index: 0, content_block: { type: "text", text: "" } });
    send({ type: "content_block_delta", index: 0, delta: { type: "text_delta", text: step.text } });
  }
  send({ type: "content_block_stop", index: 0 });
  send({ type: "message_delta", delta: { stop_reason: "tool" in step ? "tool_use" : "end_turn", stop_sequence: null }, usage: { output_tokens: 20 } });
  send({ type: "message_stop" });
  response.end();
}

/**
 * A fake Anthropic Messages endpoint. Agent steps, the requests with tools, follow the script; others, such as session
 * titles, get a short text. Each response reports the requested model, or `served` when it is set, and input tokens that
 * grow with every request, so consecutive steps differ in usage as real ones do.
 */
export async function startFakeMessages(apiKey: string) {
  let script: Array<Step> = [];
  let next = 0;
  let served: string | undefined;
  const requests: Array<MessagesRequest> = [];
  const server = createServer((request, response) => {
    const chunks: Array<Buffer> = [];
    request.on("data", (chunk: Buffer) => chunks.push(chunk));
    request.on("end", () => {
      if (request.headers["x-api-key"] !== apiKey || !request.url?.startsWith("/v1/messages")) {
        return void response.writeHead(401).end();
      }
      const body = MessagesBody.parse(JSON.parse(Buffer.concat(chunks).toString()));
      requests.push({ path: request.url, headers: request.headers, body });
      const agentStep = (body.tools ?? []).length > 0;
      const step = agentStep ? (script[next++] ?? { text: "Done." }) : { text: "Title" };
      const message = { id: `msg_${requests.length}`, model: served ?? body.model, usage: { input_tokens: 1000 * requests.length, output_tokens: 1, cache_creation_input_tokens: 100, cache_read_input_tokens: 0 } };
      stream(response, message, step, `toolu_fake${next}`);
    });
  });
  await new Promise<void>((resolve) => {
    server.listen(0, "127.0.0.1", resolve);
  });
  const address = server.address();
  if (address === null || typeof address === "string") {
    throw new Error("the fake Messages endpoint is not listening on a TCP port");
  }
  return {
    url: new URL(`http://127.0.0.1:${address.port}`),
    requests,
    setScript(steps: Array<Step>, servedModel?: string) {
      script = steps;
      next = 0;
      served = servedModel;
      requests.length = 0;
    },
    async [Symbol.asyncDispose]() {
      server.closeAllConnections();
      await new Promise<void>((resolve) => {
        server.close(() => resolve());
      });
    },
  };
}
