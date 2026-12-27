/**
 * Runs one OpenCode session in-process and reports it. The CLI calls this inside SRT with the path of a request
 * file; the host reads `report.json` from the request's state directory afterwards.
 * The sandbox policy allows the runner to read its models and sign-in adapter.
 */
import type { OpenCode } from "@opencode/sdk";
import { lstat, mkdir, readFile, writeFile } from "node:fs/promises";
import { join, relative, resolve } from "node:path";
import { setTimeout as sleep } from "node:timers/promises";
import { fetch as undiciFetch, ProxyAgent } from "undici";
import { z } from "zod";
import { SessionRequest } from "./models.ts";
import type { AskedQuestion, SessionEnd, SessionReport, StopCondition } from "./models.ts";
import { connectSessionAuth, prepareSessionAuth } from "./session-auth.ts";

type Message = Awaited<ReturnType<OpenCode.Interface["sessions"]["context"]>>[number];

type Assistant = Extract<Message, { type: "assistant" }>;
type Stats = Awaited<ReturnType<OpenCode.Interface["experimental"]["session"]["stats"]>>;
type Form = Awaited<ReturnType<OpenCode.Interface["sessions"]["form"]["list"]>>[number];

/** How the runner's interrupt ended a session: for its stop file, or at the agent's first question. */
type Stop = Extract<SessionEnd, { kind: "stopped" | "asked" }>;

const ReadArgument = z.object({ filePath: z.unknown().optional(), path: z.unknown().optional() }).transform(({ filePath, path }) => filePath ?? path).pipe(z.string());
const SkillArgument = z.object({ name: z.unknown().optional(), id: z.unknown().optional() }).transform(({ name, id }) => name ?? id).pipe(z.string());

/** A completed read or skill argument, if enough of the call has arrived to report what it read. */
export function reportedRead(name: string, input: unknown, workspace: string): string | undefined {
  switch (name) {
    case "read": {
      const parsed = ReadArgument.safeParse(input);
      return parsed.success ? workspacePath(workspace, parsed.data) : undefined;
    }
    case "skill": {
      const parsed = SkillArgument.safeParse(input);
      return parsed.success ? `skill:${parsed.data}` : undefined;
    }
  }
}

/** One running OpenCode session, as {@link runToStop} drives it. */
export type DrivenSession = {
  /** Sends the task's prompt. */
  prompt(): Promise<void>;
  /** Resolves when the session goes idle. */
  idle(): Promise<void>;
  /** Interrupts the session's run; false when there was nothing to interrupt. */
  interrupt(): Promise<boolean>;
  /** The questions of the first question form the agent raised and nobody answered, or null when there is none. */
  questions(): Promise<Array<AskedQuestion> | null>;
};

const exists = (path: string) => lstat(path).then(() => true, () => false);
const isFile = (path: string) => lstat(path).then((stat) => stat.isFile(), () => false);

/**
 * Resolves with what `check` finds, checking every quarter second, so a stop lags what it waits for by about that. Never
 * resolves once `signal` aborts.
 */
async function found<T>(check: () => Promise<T | null>, signal: AbortSignal): Promise<T> {
  while (!signal.aborted) {
    const result = await check();
    if (result !== null) {
      return result;
    }
    await sleep(250, undefined, { signal }).catch(() => {});
  }
  return new Promise<never>(() => {});
}

async function stopWatcher(stop: Exclude<StopCondition, { kind: "completion" }>, workspace: string, session: DrivenSession): Promise<() => Promise<Stop | null>> {
  if (stop.kind === "file-created") {
    const path = join(workspace, stop.path);
    if (await exists(path)) {
      throw new Error(`the stop file ${stop.path} exists before the session started`);
    }
    return async () => ((await isFile(path)) ? { kind: "stopped", path: stop.path } : null);
  }
  return async () => {
    const questions = await session.questions();
    return questions && { kind: "asked", questions };
  };
}

/**
 * Runs the session's prompt until it stops. Returns how the runner's interrupt ended the run: for the stop file once it
 * is a regular file, whose content is not frozen when it appears, or at the first question form the agent raised.
 * Returns null when the session went idle by itself, even if the stop file or a question appeared meanwhile, and when
 * the interrupt found nothing to end. Nothing may exist at the stop path before the prompt; the condition is watched
 * from before the prompt is sent, so a file the first tool call writes counts. The question tool waits for an answer,
 * so the agent cannot move on before the check sees its question.
 */
export async function runToStop(stopCondition: StopCondition, workspace: string, session: DrivenSession): Promise<Stop | null> {
  if (stopCondition.kind === "completion") {
    await session.prompt();
    await session.idle();
    return null;
  }
  const check = await stopWatcher(stopCondition, workspace, session);
  const watching = new AbortController();
  try {
    const stop = found(check, watching.signal);
    // A failed check while the prompt is still being sent is raised by the race below, not reported as unhandled.
    stop.catch(() => {});
    await session.prompt();
    const idle = session.idle();
    const first = await Promise.race([idle.then(() => null), stop]);
    if (first === null) {
      return null;
    }
    const interrupted = await session.interrupt();
    await idle;
    return interrupted ? first : null;
  } finally {
    watching.abort();
  }
}

/** A path a tool was given, relative or absolute, as a path relative to `workspace`; one outside it starts with `..`. */
export function workspacePath(workspace: string, path: string): string {
  return relative(workspace, resolve(workspace, path));
}

/** The questions of a question form, as the user would see them; null for any other form. */
function questionsOf(form: Form): Array<AskedQuestion> | null {
  if (form.metadata?.kind !== "question") {
    return null;
  }
  return form.fields.map((field) => ({
    header: field.title ?? "",
    question: field.description ?? "",
    options: ("options" in field ? (field.options ?? []) : []).map(({ label, description }) => ({ label, ...(description !== undefined && { description }) })),
    multiple: field.type === "multiselect",
    custom: "custom" in field && field.custom === true,
  }));
}

/**
 * Reports the session's last answer and how it ended; cost and tokens cover every session in this fresh database.
 * `stop` is why the runner interrupted the session, if it did. The session counts as stopped only when that interrupt
 * is what ended it, so a run that failed on its own is reported as failed.
 */
function report(messages: ReadonlyArray<Message>, workspace: string, stats: Stats, stop: Stop | null): SessionReport {
  const assistant = messages.filter((message): message is Assistant => message.type === "assistant");
  const last = assistant.at(-1);
  const idle = messages.findLast((message) => message.type === "idle");
  const outcome = idle?.type === "idle" ? idle.outcome : "unknown";
  const filesRead = new Set<string>();
  for (const part of assistant.flatMap(({ content }) => content)) {
    if (part.type === "tool") {
      const read = reportedRead(part.name, "input" in part.state ? part.state.input : undefined, workspace);
      if (read !== undefined) {
        filesRead.add(read);
      }
    }
  }
  return {
    response: (last?.content ?? []).flatMap((part) => (part.type === "text" && part.text ? [part.text] : [])).join("\n"),
    end: stop !== null && outcome === "interrupted" ? stop : { kind: "finished", outcome },
    models: [...new Map(assistant.map((message) => [JSON.stringify(message.model), message.model])).values()].map(
      (model) => ({ providerID: model.providerID, id: model.id, variant: model.variant ?? "default" }),
    ),
    filesRead: [...filesRead],
    costUSD: stats.cost,
    tokens: { input: stats.tokens.input, output: stats.tokens.output, reasoning: stats.tokens.reasoning },
  };
}

/**
 * The seed turns as OpenCode session messages. Their IDs sort before any ID OpenCode generates, so the prompt follows
 * them, and each assistant turn names the session's model.
 */
function seedMessages(request: SessionRequest, now: number) {
  return request.seed.map((turn, index) => {
    const id = `msg_0000seed${String(index).padStart(4, "0")}`;
    const created = now - (request.seed.length - index) * 1000;
    return turn.role === "user"
      ? { id, type: "user", text: turn.text, time: { created } }
      : { id, type: "assistant", agent: request.agent, model: request.launch.model, content: [{ type: "text", text: turn.text }], time: { created, completed: created }, finish: "stop" };
  });
}

async function openSessionSdk(request: SessionRequest, resources: AsyncDisposableStack) {
  // SRT's proxy is the only route out of the sandbox, and OpenCode's embedded host does not read proxy variables.
  // Register the proxy first so OpenCode is disposed before it closes and no request still uses it.
  const dispatcher = resources.adopt(new ProxyAgent(z.url().parse(process.env.HTTPS_PROXY)), (agent) => agent.close());
  // Loaded here, not at the top, so importing `runToStop` does not load OpenCode.
  const sdk = await import("@opencode/sdk");
  return resources.use(await sdk.OpenCode.create({
    database: { path: join(request.state, "opencode.db") },
    config: { directory: join(request.state, "config"), content: JSON.stringify(request.launch.config), claude: false },
    instructions: { claude: false },
    models: { fetch: false },
    fs: { filewatcher: false },
    fetch: (input, init) => undiciFetch(input, { ...init, dispatcher }),
  }));
}

async function createSession(opencode: OpenCode.Interface, request: SessionRequest): Promise<string> {
  const location = { directory: request.workspace };
  const created = await opencode.sessions.create({
    location,
    agent: request.agent,
    model: request.launch.model,
    permissions: request.permissions,
  });
  if (request.seed.length === 0) {
    return created.id;
  }
  // The seed needs the project and settings OpenCode assigned to the empty session.
  const seeded = await opencode.experimental.session.import({
    info: { ...created, id: `ses_0000seed${created.id.slice("ses_".length)}` },
    messages: seedMessages(request, Date.now()),
    location,
  });
  await opencode.sessions.remove({ sessionID: created.id });
  return seeded.id;
}

/** Runs the request's prompt until its stop condition and writes `report.json` into its state directory. */
async function runSession(request: SessionRequest): Promise<void> {
  // SRT points TMPDIR at a directory every sandboxed process shares; tools started by the agent inherit this one.
  process.env.TMPDIR = join(request.state, "tmp");
  await mkdir(process.env.TMPDIR);
  // Claude Code cannot start in the inherited host directory, which the sandbox denies.
  process.chdir(request.workspace);
  prepareSessionAuth(request.launch, process.env, process.env.TMPDIR);
  await using resources = new AsyncDisposableStack();
  const opencode = await openSessionSdk(request, resources);
  await connectSessionAuth(request.launch, opencode, request.workspace);
  const sessionID = await createSession(opencode, request);
  const stop = await runToStop(request.stopCondition, request.workspace, {
    prompt: async () => void (await opencode.sessions.prompt({ sessionID, text: request.prompt })),
    idle: () => opencode.experimental.session.wait({ sessionID }),
    interrupt: async () => (await opencode.sessions.interrupt({ sessionID })).interrupted,
    questions: async () => (await opencode.sessions.form.list({ sessionID })).map(questionsOf).find((questions) => questions !== null) ?? null,
  });
  const messages = await opencode.sessions.context({ sessionID });
  const stats = await opencode.experimental.session.stats();
  await writeFile(join(request.state, "report.json"), JSON.stringify(report(messages, request.workspace, stats, stop)));
}

export async function runSessionFile(requestPath: string): Promise<void> {
  const text = await readFile(requestPath, "utf8");
  let raw: unknown;
  try {
    raw = JSON.parse(text);
  } catch {
    throw new Error("the session request is not valid JSON");
  }
  const request = SessionRequest.safeParse(raw);
  if (!request.success) {
    throw new Error("invalid session request");
  }
  await runSession(request.data);
}
