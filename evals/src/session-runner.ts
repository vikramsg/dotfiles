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
import { QuestionPrompt, SessionRequest } from "./models.ts";
import type { SessionReport, StopCondition } from "./models.ts";

type Message = Awaited<ReturnType<OpenCode.Interface["sessions"]["context"]>>[number];

type Assistant = Extract<Message, { type: "assistant" }>;
type ToolPart = Extract<Assistant["content"][number], { type: "tool" }>;
type Stats = Awaited<ReturnType<OpenCode.Interface["experimental"]["session"]["stats"]>>;

/** A tool call's arguments, or none while they are still streaming as text. */
function toolInput(part: ToolPart) {
  return "input" in part.state && typeof part.state.input === "object" ? part.state.input : {};
}

/** A question form's metadata: the `question` tool call that raised it. */
const QuestionForm = z.object({ kind: z.literal("question"), tool: z.object({ id: z.string() }) });

/** One running OpenCode session, as {@link runToStop} drives it. */
export type DrivenSession = {
  /** Sends the task's prompt. */
  prompt(): Promise<void>;
  /** Resolves when the session goes idle. */
  idle(): Promise<void>;
  /** Interrupts the session's run; false when there was nothing to interrupt. */
  interrupt(): Promise<boolean>;
  /** The tool call ID of the first question form the session waits on, or null when it waits on none. */
  asking(): Promise<string | null>;
};

/** What the runner interrupted a session for: its stop file appearing, or the question form raised by tool call `callID`. */
export type Stop = { kind: "file-created"; path: string } | { kind: "question"; callID: string };

const exists = (path: string) => lstat(path).then(() => true, () => false);
const isFile = (path: string) => lstat(path).then((stat) => stat.isFile(), () => false);

/**
 * Resolves with the first value `check` returns other than null, or null when `signal` aborts. Checks every quarter
 * second, so a stop lags what it waits for by about that; nothing is frozen when it is found.
 */
async function until<T>(check: () => Promise<T | null>, signal: AbortSignal): Promise<T | null> {
  while (!signal.aborted) {
    const found = await check();
    if (found !== null) {
      return found;
    }
    await sleep(250, undefined, { signal }).catch(() => {});
  }
  return null;
}

/**
 * Runs the session's prompt until it stops. Returns what the runner interrupted it for when that appeared (a stop file
 * as a regular file, or a question form) and the interrupt ended the run, and null when the session went idle by
 * itself, even if it appeared meanwhile. Nothing may exist at a stop path before the prompt; it is watched from before
 * the prompt is sent, so a file the first tool call writes counts.
 */
export async function runToStop(stopCondition: StopCondition, workspace: string, session: DrivenSession): Promise<Stop | null> {
  let appeared: () => Promise<Stop | null>;
  switch (stopCondition.kind) {
    case "completion":
      await session.prompt();
      await session.idle();
      return null;
    case "file-created": {
      const path = join(workspace, stopCondition.path);
      if (await exists(path)) {
        throw new Error(`the stop file ${stopCondition.path} exists before the session started`);
      }
      appeared = async () => ((await isFile(path)) ? { kind: "file-created", path: stopCondition.path } : null);
      break;
    }
    case "question":
      appeared = async () => {
        const callID = await session.asking();
        return callID === null ? null : { kind: "question", callID };
      };
      break;
    default:
      return stopCondition satisfies never;
  }
  const watching = new AbortController();
  try {
    const watched = until(appeared, watching.signal);
    await session.prompt();
    const idle = session.idle();
    const stop = await Promise.race([idle.then(() => null), watched]);
    if (stop === null) {
      return null;
    }
    const interrupted = await session.interrupt();
    await idle;
    return interrupted ? stop : null;
  } finally {
    watching.abort();
  }
}

/** The questions of `question` tool call `callID`, which raised the form the session stopped at. */
function askedQuestions(assistant: ReadonlyArray<Assistant>, callID: string): Array<QuestionPrompt> {
  const call = assistant.flatMap((message) => message.content).find((part): part is ToolPart => part.type === "tool" && part.name === "question" && part.id === callID);
  if (!call) {
    throw new Error(`the session was stopped at a question form but has no question tool call ${callID}`);
  }
  return z.object({ questions: z.array(QuestionPrompt).min(1) }).parse(toolInput(call)).questions;
}

/** How the session ended: stopped or asked only when the runner's interrupt is what ended it, so a run that failed on its own is reported as failed. */
function sessionEnd(assistant: ReadonlyArray<Assistant>, outcome: string, interruptedFor: Stop | null): SessionReport["end"] {
  if (interruptedFor === null || outcome !== "interrupted") {
    return { kind: "finished", outcome };
  }
  switch (interruptedFor.kind) {
    case "file-created":
      return { kind: "stopped", path: interruptedFor.path };
    case "question":
      return { kind: "asked", questions: askedQuestions(assistant, interruptedFor.callID) };
    default:
      return interruptedFor satisfies never;
  }
}

/**
 * Reports the session's last answer and how it ended; cost and tokens cover every session in this fresh database.
 * `interruptedFor` is what the runner interrupted the session for, if it did.
 */
function report(messages: ReadonlyArray<Message>, workspace: string, stats: Stats, interruptedFor: Stop | null): SessionReport {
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
    end: sessionEnd(assistant, outcome, interruptedFor),
    models: [...new Map(assistant.map((message) => [JSON.stringify(message.model), message.model])).values()].map(
      (model) => ({ providerID: model.providerID, id: model.id, variant: model.variant ?? "default" }),
    ),
    agents: [...new Set(assistant.map((message) => message.agent))],
    filesRead: [...new Set(filesRead)],
    costUSD: stats.cost,
    tokens: { input: stats.tokens.input, output: stats.tokens.output, reasoning: stats.tokens.reasoning },
  };
}

/** Waits up to 60 seconds for `check` to hold; a check that throws has not held yet. */
async function within(what: string, check: () => Promise<boolean>): Promise<void> {
  if ((await until(async () => ((await check().catch(() => false)) ? true : null), AbortSignal.timeout(60_000))) === null) {
    throw new Error(`${what} within 60 seconds`);
  }
}

/**
 * Connects an integration in the fresh database and waits until it offers the session's model. The integration
 * registers after OpenCode starts, and its model list arrives once the provider has started its program, which the
 * Claude Agent provider gives 60 seconds; each wait is bounded by that.
 */
async function connect(opencode: OpenCode.Interface, directory: string, integration: { integrationID: string; methodID: string }, model: SessionRequest["model"]): Promise<void> {
  const location = { directory };
  await within(`the ${integration.integrationID} integration did not register`, async () => Boolean(await opencode.integration.get({ integrationID: integration.integrationID, location })));
  await opencode.integration.connect.external({ ...integration, location });
  await within(`${model.providerID}/${model.id} was not offered`, async () =>
    (await opencode.model.list({ location })).data.some((offered) => offered.providerID === model.providerID && offered.id === model.id),
  );
}

/** Runs the request's prompt until its stop condition and writes `report.json` into its state directory. */
export async function runSession(request: SessionRequest): Promise<void> {
  // SRT points TMPDIR at a directory every sandboxed process shares; tools started by the agent inherit this one.
  process.env.TMPDIR = join(request.state, "tmp");
  await mkdir(process.env.TMPDIR);
  // Programs the provider starts, such as Claude Code, fail in a working directory the sandbox denies reading.
  process.chdir(request.workspace);
  // SRT exempts loopback from its proxy, but the sandbox blocks direct loopback connections, so a program the session
  // starts, such as Claude Code, must reach the relay through the proxy too.
  delete process.env.NO_PROXY;
  delete process.env.no_proxy;
  if (request.bin !== undefined) {
    // The agent's shell inherits this process's environment, so the task's tools come first.
    process.env.PATH = `${join(request.workspace, request.bin)}:${z.string().parse(process.env.PATH)}`;
  }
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
  if (request.connect) {
    await connect(opencode, request.workspace, request.connect, request.model);
  }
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
    asking: async () => {
      const forms = await opencode.sessions.form.list({ sessionID: session.id });
      const question = forms.map((form) => QuestionForm.safeParse(form.metadata)).find((parsed) => parsed.success);
      return question?.data.tool.id ?? null;
    },
  });
  const messages = await opencode.sessions.context({ sessionID: session.id });
  const stats = await opencode.experimental.session.stats();
  await writeFile(join(request.state, "report.json"), JSON.stringify(report(messages, request.workspace, stats, interruptedFor)));
}

if (import.meta.main) {
  const path = z.string().parse(process.argv[2]);
  await runSession(SessionRequest.parse(JSON.parse(await readFile(path, "utf8"))));
}
