/**
 * Runs one OpenCode session in-process and reports it. This file is the sandbox's entry point: the host starts it
 * inside SRT with the path of a request file, and reads `report.json` from the request's state directory afterwards.
 * It may import only third-party packages and `models.ts`, which the sandbox policy lets it read.
 */
import { OpenCode } from "@opencode/sdk";
import { mkdir, readFile, writeFile } from "node:fs/promises";
import { join, relative } from "node:path";
import { fetch as undiciFetch, ProxyAgent } from "undici";
import { z } from "zod";
import { ModelRef, PermissionRule, type SessionReport } from "./models.ts";

export const SessionRequest = z.object({
  workspace: z.string(),
  state: z.string(),
  /** OpenCode config, passed as content so no config file outside the fixture is read. */
  config: z.record(z.string(), z.json()),
  agent: z.string(),
  model: ModelRef,
  permissions: z.array(PermissionRule),
  prompt: z.string(),
});
export type SessionRequest = z.infer<typeof SessionRequest>;

type Message = Awaited<ReturnType<OpenCode.Interface["sessions"]["context"]>>[number];

type Assistant = Extract<Message, { type: "assistant" }>;
/** The parts of an assistant message this report reads. */
type Part = { type: string; name?: string; text?: string; state?: { input?: Record<string, unknown> } };
type Stats = Awaited<ReturnType<OpenCode.Interface["experimental"]["session"]["stats"]>>;

/** Reports the session's last answer and how it ended; cost and tokens cover every session in this fresh database. */
function report(messages: readonly Message[], workspace: string, stats: Stats): SessionReport {
  const assistant = messages.filter((message): message is Assistant => message.type === "assistant");
  const last = assistant.at(-1);
  const idle = messages.findLast((message) => message.type === "idle");
  const filesRead = assistant.flatMap((message) =>
    message.content.flatMap((part: Part) => {
      if (part.type !== "tool") return [];
      if (part.name === "skill") return [`skill:${String(part.state?.input?.name ?? part.state?.input?.id)}`];
      if (part.name !== "read") return [];
      const path = part.state?.input?.filePath ?? part.state?.input?.path;
      return typeof path === "string" ? [relative(workspace, join(workspace, path))] : [];
    }),
  );
  return {
    response: (last?.content ?? []).flatMap((part: Part) => (part.type === "text" && part.text ? [part.text] : [])).join("\n"),
    finish: idle?.type === "idle" ? idle.outcome : "unknown",
    models: [...new Map(assistant.map((message) => [JSON.stringify(message.model), message.model])).values()].map(
      (model) => ({ providerID: model.providerID, id: model.id, variant: model.variant ?? "default" }),
    ),
    filesRead: [...new Set(filesRead)],
    costUSD: stats.cost,
    tokens: { input: stats.tokens.input, output: stats.tokens.output, reasoning: stats.tokens.reasoning },
  };
}

/** Runs the request's prompt to completion and writes `report.json` into its state directory. */
export async function runSession(request: SessionRequest): Promise<void> {
  // SRT points TMPDIR at a directory every sandboxed process shares; tools started by the agent inherit this one.
  process.env.TMPDIR = join(request.state, "tmp");
  await mkdir(process.env.TMPDIR);
  // SRT's proxy is the only route out of the sandbox, and OpenCode's embedded host does not read proxy variables.
  const dispatcher = new ProxyAgent(z.string().parse(process.env.HTTPS_PROXY));
  await using opencode = await OpenCode.create({
    database: { path: join(request.state, "opencode.db") },
    config: { directory: join(request.state, "config"), content: JSON.stringify(request.config), claude: false },
    instructions: { claude: false },
    models: { fetch: false },
    fs: { filewatcher: false },
    fetch: ((input: Parameters<typeof undiciFetch>[0], init?: Parameters<typeof undiciFetch>[1]) =>
      undiciFetch(input, { ...init, dispatcher })) as unknown as typeof fetch,
  });
  const session = await opencode.sessions.create({
    location: { directory: request.workspace },
    agent: request.agent,
    model: request.model,
    permissions: request.permissions,
  });
  await opencode.sessions.prompt({ sessionID: session.id, text: request.prompt });
  await opencode.experimental.session.wait({ sessionID: session.id });
  const messages = await opencode.sessions.context({ sessionID: session.id });
  const stats = await opencode.experimental.session.stats();
  await writeFile(join(request.state, "report.json"), JSON.stringify(report(messages, request.workspace, stats)));
}

if (import.meta.main) {
  const path = z.string().parse(process.argv[2]);
  await runSession(SessionRequest.parse(JSON.parse(await readFile(path, "utf8"))));
}
