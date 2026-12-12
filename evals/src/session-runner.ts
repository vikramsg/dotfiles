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
import { SessionRequest } from "./models.ts";
import type { SessionReport } from "./models.ts";

type Message = Awaited<ReturnType<OpenCode.Interface["sessions"]["context"]>>[number];

type Assistant = Extract<Message, { type: "assistant" }>;
type ToolPart = Extract<Assistant["content"][number], { type: "tool" }>;
type Stats = Awaited<ReturnType<OpenCode.Interface["experimental"]["session"]["stats"]>>;

/** A tool call's arguments, or none while they are still streaming as text. */
function toolInput(part: ToolPart) {
  return "input" in part.state && typeof part.state.input === "object" ? part.state.input : {};
}

/** Reports the session's last answer and how it ended; cost and tokens cover every session in this fresh database. */
function report(messages: ReadonlyArray<Message>, workspace: string, stats: Stats): SessionReport {
  const assistant = messages.filter((message): message is Assistant => message.type === "assistant");
  const last = assistant.at(-1);
  const idle = messages.findLast((message) => message.type === "idle");
  const filesRead = assistant.flatMap((message) =>
    message.content.flatMap((part) => {
      if (part.type !== "tool") {
        return [];
      }
      const input = toolInput(part);
      if (part.name === "skill") {
        return [`skill:${String(input.name ?? input.id)}`];
      }
      if (part.name !== "read") {
        return [];
      }
      const path = input.filePath ?? input.path;
      return typeof path === "string" ? [relative(workspace, join(workspace, path))] : [];
    }),
  );
  return {
    response: (last?.content ?? []).flatMap((part) => (part.type === "text" && part.text ? [part.text] : [])).join("\n"),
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
    fetch: (input, init) => undiciFetch(input, { ...init, dispatcher }),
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
