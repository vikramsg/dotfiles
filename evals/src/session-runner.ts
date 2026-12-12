/**
 * Runs one OpenCode session in-process and reports it. This file is the sandbox's entry point: the host starts it
 * inside SRT with the path of a request file, and reads `report.json` from the request's state directory afterwards.
 * It may import only third-party packages and `models.ts`, which the sandbox policy lets it read.
 */
import type { OpenCode } from "@opencode/sdk";
import { lstat, mkdir, readFile, writeFile } from "node:fs/promises";
import { join, relative } from "node:path";
import { setTimeout as sleep } from "node:timers/promises";
import { fetch as undiciFetch, ProxyAgent } from "undici";
import { z } from "zod";
import { SessionRequest } from "./models.ts";
import type { SessionReport, StopCondition } from "./models.ts";

type Message = Awaited<ReturnType<OpenCode.Interface["sessions"]["context"]>>[number];

type Assistant = Extract<Message, { type: "assistant" }>;
type ToolPart = Extract<Assistant["content"][number], { type: "tool" }>;
type Stats = Awaited<ReturnType<OpenCode.Interface["experimental"]["session"]["stats"]>>;

/** A tool call's arguments, or none while they are still streaming as text. */
function toolInput(part: ToolPart) {
  return "input" in part.state && typeof part.state.input === "object" ? part.state.input : {};
}

/** One running OpenCode session, as {@link runToStop} drives it. */
export type DrivenSession = {
  /** Sends the task's prompt. */
  prompt(): Promise<void>;
  /** Resolves when the session goes idle. */
  idle(): Promise<void>;
  /** Interrupts the session's run; false when there was nothing to interrupt. */
  interrupt(): Promise<boolean>;
};

const exists = (path: string) => lstat(path).then(() => true, () => false);
const isFile = (path: string) => lstat(path).then((stat) => stat.isFile(), () => false);

/**
 * Resolves once `path` is a regular file, or when `signal` aborts. Checks every quarter second, so a stop lags its
 * file by about that; the file's content is not frozen when it appears.
 */
async function created(path: string, signal: AbortSignal): Promise<void> {
  while (!signal.aborted && !(await isFile(path))) {
    await sleep(250, undefined, { signal }).catch(() => {});
  }
}

/**
 * Runs the session's prompt until it stops. Returns the stop file's path when the file appeared as a regular file and
 * the runner's interrupt ended the run, and null when the session went idle by itself, even if the file appeared
 * meanwhile. Nothing may exist at the stop path before the prompt; it is watched from before the prompt is sent, so a
 * file the first tool call writes counts.
 */
export async function runToStop(stopCondition: StopCondition, workspace: string, session: DrivenSession): Promise<string | null> {
  if (stopCondition.kind === "completion") {
    await session.prompt();
    await session.idle();
    return null;
  }
  const path = join(workspace, stopCondition.path);
  if (await exists(path)) {
    throw new Error(`the stop file ${stopCondition.path} exists before the session started`);
  }
  const watching = new AbortController();
  try {
    const appeared = created(path, watching.signal).then(() => "created" as const);
    await session.prompt();
    const idle = session.idle();
    if ((await Promise.race([idle.then(() => "idle" as const), appeared])) === "idle") {
      return null;
    }
    const interrupted = await session.interrupt();
    await idle;
    return interrupted ? stopCondition.path : null;
  } finally {
    watching.abort();
  }
}

/**
 * Reports the session's last answer and how it ended; cost and tokens cover every session in this fresh database.
 * `interruptedFor` is the stop file the runner interrupted the session for, if it did. The session counts as stopped
 * only when that interrupt is what ended it, so a run that failed on its own is reported as failed.
 */
function report(messages: ReadonlyArray<Message>, workspace: string, stats: Stats, interruptedFor: string | null): SessionReport {
  const assistant = messages.filter((message): message is Assistant => message.type === "assistant");
  const last = assistant.at(-1);
  const idle = messages.findLast((message) => message.type === "idle");
  const outcome = idle?.type === "idle" ? idle.outcome : "unknown";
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
    end: interruptedFor !== null && outcome === "interrupted" ? { kind: "stopped", path: interruptedFor } : { kind: "finished", outcome },
    models: [...new Map(assistant.map((message) => [JSON.stringify(message.model), message.model])).values()].map(
      (model) => ({ providerID: model.providerID, id: model.id, variant: model.variant ?? "default" }),
    ),
    filesRead: [...new Set(filesRead)],
    costUSD: stats.cost,
    tokens: { input: stats.tokens.input, output: stats.tokens.output, reasoning: stats.tokens.reasoning },
  };
}

/** Runs the request's prompt until its stop condition and writes `report.json` into its state directory. */
export async function runSession(request: SessionRequest): Promise<void> {
  // SRT points TMPDIR at a directory every sandboxed process shares; tools started by the agent inherit this one.
  process.env.TMPDIR = join(request.state, "tmp");
  await mkdir(process.env.TMPDIR);
  // SRT's proxy is the only route out of the sandbox, and OpenCode's embedded host does not read proxy variables.
  const dispatcher = new ProxyAgent(z.string().parse(process.env.HTTPS_PROXY));
  // Loaded here, not at the top, so importing `runToStop` does not load OpenCode.
  const { OpenCode: Embedded } = await import("@opencode/sdk");
  await using opencode = await Embedded.create({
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
  const interruptedFor = await runToStop(request.stopCondition, request.workspace, {
    prompt: async () => void (await opencode.sessions.prompt({ sessionID: session.id, text: request.prompt })),
    idle: () => opencode.experimental.session.wait({ sessionID: session.id }),
    interrupt: async () => (await opencode.sessions.interrupt({ sessionID: session.id })).interrupted,
  });
  const messages = await opencode.sessions.context({ sessionID: session.id });
  const stats = await opencode.experimental.session.stats();
  await writeFile(join(request.state, "report.json"), JSON.stringify(report(messages, request.workspace, stats, interruptedFor)));
}

if (import.meta.main) {
  const path = z.string().parse(process.argv[2]);
  await runSession(SessionRequest.parse(JSON.parse(await readFile(path, "utf8"))));
}
