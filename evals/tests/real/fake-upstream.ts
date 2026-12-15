import { createServer } from "node:http";
import type { IncomingHttpHeaders } from "node:http";
import { z } from "zod";

/** The request fields the tests read; the rest of the body is kept as sent. */
const UpstreamBody = z.looseObject({ model: z.string().optional(), input: z.unknown(), tools: z.array(z.unknown()).optional(), stream: z.boolean().optional() });
export type UpstreamRequest = { path: string; headers: IncomingHttpHeaders; body: z.infer<typeof UpstreamBody> };

type Json = string | number | boolean | null | Array<Json> | { [key: string]: Json };
type Call = { tool: string; arguments: { [key: string]: Json } };
/**
 * One scripted model turn: call a function tool with JSON arguments, call several in one response, apply a patch, or
 * answer with text. `hold` starts a streamed response that never ends, so the session stays busy until it is
 * interrupted.
 */
export type Turn = Call | { calls: Array<Call> } | { patch: string } | { text: string } | { hold: true };

function events(turn: Exclude<Turn, { hold: true }>) {
  if ("calls" in turn) {
    const items = turn.calls.map((call, index) => ({
      type: "function_call",
      id: `fc_${index}`,
      call_id: `call_${Math.random().toString(36).slice(2)}`,
      name: call.tool,
      arguments: JSON.stringify(call.arguments),
      status: "completed",
    }));
    const response = { id: "resp_1", object: "response", created_at: 1, model: "fake", status: "in_progress", output: [] as Array<object> };
    const usage = { input_tokens: 10, output_tokens: 5, output_tokens_details: { reasoning_tokens: 0 }, input_tokens_details: { cached_tokens: 0 } };
    return [
      { type: "response.created", response },
      ...items.flatMap((item, index) => [
        { type: "response.output_item.added", output_index: index, item: { ...item, arguments: "", status: "in_progress" } },
        { type: "response.function_call_arguments.delta", item_id: item.id, output_index: index, delta: item.arguments },
        { type: "response.output_item.done", output_index: index, item },
      ]),
      { type: "response.completed", response: { ...response, status: "completed", output: items, usage } },
    ];
  }
  if ("patch" in turn) {
    const item = { type: "custom_tool_call", id: "ct_1", call_id: `call_${Math.random().toString(36).slice(2)}`, name: "patch", input: turn.patch, status: "completed" };
    const response = { id: "resp_1", object: "response", created_at: 1, model: "fake", status: "in_progress", output: [] as Array<object> };
    return [
      { type: "response.created", response },
      { type: "response.output_item.added", output_index: 0, item: { ...item, input: "", status: "in_progress" } },
      { type: "response.custom_tool_call_input.delta", item_id: "ct_1", output_index: 0, delta: turn.patch },
      { type: "response.output_item.done", output_index: 0, item },
      { type: "response.completed", response: { ...response, status: "completed", output: [item], usage: { input_tokens: 10, output_tokens: 5 } } },
    ];
  }
  const usage = { input_tokens: 10, output_tokens: 5, output_tokens_details: { reasoning_tokens: 0 }, input_tokens_details: { cached_tokens: 0 } };
  const item =
    "tool" in turn
      ? { type: "function_call", id: "fc_1", call_id: `call_${Math.random().toString(36).slice(2)}`, name: turn.tool, arguments: JSON.stringify(turn.arguments), status: "completed" }
      : { type: "message", id: "msg_1", role: "assistant", status: "completed", content: [{ type: "output_text", text: turn.text, annotations: [] }] };
  const response = { id: "resp_1", object: "response", created_at: 1, model: "fake", status: "in_progress", output: [] as Array<object> };
  const deltas =
    "tool" in turn
      ? [{ type: "response.function_call_arguments.delta", item_id: "fc_1", output_index: 0, delta: item.arguments }]
      : [
          { type: "response.content_part.added", item_id: "msg_1", output_index: 0, content_index: 0, part: { type: "output_text", text: "", annotations: [] } },
          { type: "response.output_text.delta", item_id: "msg_1", output_index: 0, content_index: 0, delta: turn.text },
        ];
  return [
    { type: "response.created", response },
    { type: "response.output_item.added", output_index: 0, item: { ...item, ...("tool" in turn ? { arguments: "" } : { content: [] }), status: "in_progress" } },
    ...deltas,
    { type: "response.output_item.done", output_index: 0, item },
    { type: "response.completed", response: { ...response, status: "completed", output: [item], usage } },
  ];
}

/**
 * A fake Azure Responses endpoint. Requests for `taskModel` get the next scripted turn; title requests and requests
 * for any other model get a short text answer. A request with `stream: false` gets one JSON response. Every request is
 * recorded.
 */
export async function startFakeUpstream(taskModel: string) {
  let script: Array<Turn> = [];
  const requests: Array<UpstreamRequest> = [];
  let next = 0;
  const server = createServer((request, response) => {
    const chunks: Array<Buffer> = [];
    request.on("data", (chunk: Buffer) => chunks.push(chunk));
    request.on("end", () => {
      const body = UpstreamBody.parse(JSON.parse(Buffer.concat(chunks).toString() || "{}"));
      requests.push({ path: request.url ?? "", headers: request.headers, body });
      const title = JSON.stringify(body.input).includes("You name conversations");
      const turn = body.model === taskModel && !title ? (script[next++] ?? { text: "Done." }) : { text: "Title" };
      if ("hold" in turn) {
        response.writeHead(200, { "content-type": "text/event-stream" });
        response.flushHeaders();
        return;
      }
      if (body.stream === false) {
        // A non-streaming request gets the completed response the stream would end with.
        const completed = events(turn).at(-1);
        response.writeHead(200, { "content-type": "application/json" });
        response.end(JSON.stringify(completed && "response" in completed ? completed.response : {}));
        return;
      }
      response.writeHead(200, { "content-type": "text/event-stream" });
      for (const event of events(turn)) {
        response.write(`event: ${event.type}\ndata: ${JSON.stringify(event)}\n\n`);
      }
      response.end();
    });
  });
  await new Promise<void>((resolve) => {
    server.listen(0, "127.0.0.1", resolve);
  });
  const address = server.address();
  if (address === null || typeof address === "string") {
    throw new Error("the fake upstream is not listening on a TCP port");
  }
  return {
    url: new URL(`http://127.0.0.1:${address.port}/openai/v1`),
    requests,
    /** Replaces the scripted turns and starts again from the first. */
    setScript(turns: Array<Turn>) {
      script = turns;
      next = 0;
    },
    async [Symbol.asyncDispose]() {
      server.closeAllConnections();
      await new Promise<void>((resolve) => {
        server.close(() => resolve());
      });
    },
  };
}
