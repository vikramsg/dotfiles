/**
 * The environment every task session shares, and running one session in it on the host side: a fresh
 * directory tree per session, a synthetic relay token, the session runner inside the sandbox, and a plain-file capture
 * afterwards. The host never runs git or any other program in a directory a session has written to.
 */
import { createHash } from "node:crypto";
import { constants } from "node:fs";
import { lstat, mkdir, mkdtemp, open, realpath, rm, writeFile } from "node:fs/promises";
import { dirname, join } from "node:path";
import { messagesCostUSD } from "./messages.ts";
import { SessionReport } from "./models.ts";
import type { ClaudeAgentModel, Model, ModelRef, NativeMessage, PermissionRule, RelayRecord, SandboxEnvironment, SessionRequest, StopCondition } from "./models.ts";
import type { MessagesRecord, Relay } from "./relay.ts";
import { sessionPolicy } from "./sandbox.ts";
import type { Runtime, Sandbox } from "./sandbox.ts";

/**
 * The model task sessions run on: the run's model through the relay's Responses route, or a Claude Agent model through
 * its Messages route, driven by the Claude Code at `executable`, an absolute host path the sandbox can read.
 */
export type SessionModel = { kind: "responses"; model: Model } | { kind: "claude-agent"; model: ClaudeAgentModel; executable: string };

export type SessionHost = {
  session: SessionModel;
  sandbox: Sandbox;
  relay: Pick<Relay, "url" | "messagesURL" | "issueToken" | "issueMessagesToken" | "messagesRecord" | "revokeToken">;
  allowedHosts: ReadonlyArray<string>;
  runtime: Runtime;
  /** Directory that holds one fresh subdirectory per session, removed when the session ends. */
  sessionsRoot: string;
};

export type SessionJob = {
  agent: string;
  permissions: Array<PermissionRule>;
  prompt: string;
  stopCondition: StopCondition;
  /** Workspace-relative directory put first on the session's PATH. */
  bin?: string;
  /**
   * Earlier conversation the relay puts in place of the prompt in every agent step, as it reads in the session's
   * workspace; only for a Claude Agent session.
   */
  replay?: (workspace: string) => Array<NativeMessage>;
  /** Files written, by relative path, into the read-only directory `$EVALS_SCENARIO` names. */
  scenario?: Readonly<Record<string, string>>;
  /** Workspace files whose presence after the session means its simulation failed, so it is not captured. */
  simulationErrorPaths?: ReadonlyArray<string>;
  /**
   * A host directory, outside every session, where the simulation error files a session leaves are kept for diagnosis
   * before its directories are removed; it must not exist yet. Without it they are only removed.
   */
  diagnostics?: string;
  writableWorkspace: boolean;
  /** Fills the empty workspace before the session starts. */
  prepare(workspace: string): Promise<void>;
  /**
   * Fills the empty `upstream` directory beside the workspace before the session starts. The session can read it but
   * not write it. Absent, the session has no such directory.
   */
  upstream?: (directory: string) => Promise<void>;
  /** Bounds the whole session, so a stuck model or tool cannot hold the run. */
  timeoutMs: number;
  signal: AbortSignal;
};

/** OpenCode config for one session: the model, served through the relay with a synthetic token in place of its upstream. */
function openCodeConfig(session: SessionModel, relay: SessionHost["relay"], token: string): SessionRequest["config"] {
  const { providerID, id } = session.model;
  switch (session.kind) {
    case "responses":
      return {
        model: `${providerID}/${id}`,
        share: "disabled",
        providers: {
          [providerID]: {
            settings: { ...session.model.providerSettings, baseURL: relay.url, apiKey: token },
            models: { [id]: { settings: session.model.modelSettings } },
          },
        },
      };
    case "claude-agent":
      return {
        model: `${providerID}/${id}`,
        share: "disabled",
        // A replayed conversation is long; compacting it would replace the history the relay checks for, so the session
        // keeps its whole context and fails at the model's limit instead.
        compaction: { auto: false },
        providers: { [providerID]: { settings: { baseURL: relay.messagesURL, apiKey: token } } },
      };
    default:
      return session satisfies never;
  }
}

const modelName = (model: ModelRef) => `${model.providerID}/${model.id}#${model.variant}`;

/** The session's relay token: for a Claude Agent session, one whose grant holds the replay as it reads in `workspace`. */
function issueToken(host: SessionHost, job: SessionJob, workspace: string): string {
  const { session } = host;
  switch (session.kind) {
    case "responses":
      if (job.replay) {
        throw new Error("only a Claude Agent session can replay a conversation");
      }
      return host.relay.issueToken();
    case "claude-agent": {
      const { model } = session;
      return host.relay.issueMessagesToken({
        servedModel: model.servedModel,
        effort: model.variant,
        claudeCodeVersion: model.claudeCode.version,
        auxiliaryModels: Object.keys(model.prices),
        ...(job.replay && { replay: { trigger: job.prompt, history: job.replay(workspace) } }),
      });
    }
    default:
      return session satisfies never;
  }
}

/**
 * Why a Claude Agent session's result cannot be scored: anything the relay refused or flagged, no agent step at all,
 * or an assistant message on another model reference or agent than expected. Empty when it can.
 */
export function sessionProblems(expected: { model: ModelRef; agent: string }, report: SessionReport, seen: MessagesRecord): Array<string> {
  const problems = [...seen.violations];
  if (seen.record.agentSteps.length === 0) {
    problems.push("no agent step reached the relay");
  }
  for (const model of report.models) {
    if (modelName(model) !== modelName(expected.model)) {
      problems.push(`an assistant message ran on ${modelName(model)}, not ${modelName(expected.model)}`);
    }
  }
  for (const agent of report.agents) {
    if (agent !== expected.agent) {
      problems.push(`an assistant message ran as agent ${agent}, not ${expected.agent}`);
    }
  }
  return problems;
}

/**
 * Runs one session until its stop condition and passes its workspace and report to `capture` before the session's
 * directories are removed. Rejects when the sandboxed runner fails, writes no valid report, or the session ended by
 * itself without succeeding; the directories and token are released either way.
 */
export async function runSession<T>(
  host: SessionHost,
  job: SessionJob,
  capture: (workspace: string, report: SessionReport, relay: RelayRecord | undefined, state: string) => Promise<T>,
): Promise<T> {
  const root = await realpath(await mkdtemp(join(host.sessionsRoot, "session-")));
  const environment: SandboxEnvironment = {
    root,
    workspace: join(root, "workspace"),
    home: join(root, "home"),
    state: join(root, "state"),
  };
  const { session } = host;
  let token: string;
  let replaySha256: string | undefined;
  try {
    // The replay as this trial's variant renders it, with a fixed workspace path, so trials of one variant share a digest.
    replaySha256 = job.replay && createHash("sha256").update(JSON.stringify(job.replay("<workspace>"))).digest("hex");
    token = issueToken(host, job, environment.workspace);
  } catch (error) {
    await rm(root, { recursive: true, force: true });
    throw error;
  }
  try {
    for (const dir of [environment.workspace, environment.home, environment.state]) {
      await mkdir(dir);
    }
    // Outside the workspace, so they do not show in its git status: the scenario in the session root, which the session
    // can read but not write, and the actions directory in its writable state.
    const scenario = join(root, "scenario");
    const actions = join(environment.state, "actions");
    await mkdir(actions);
    for (const [path, content] of Object.entries(job.scenario ?? {})) {
      await mkdir(dirname(join(scenario, path)), { recursive: true });
      await writeFile(join(scenario, path), content);
    }
    await job.prepare(environment.workspace);
    if (job.upstream) {
      // In the session root, which the sandbox policy lets the session read but not write.
      const upstream = join(root, "upstream");
      await mkdir(upstream);
      await job.upstream(upstream);
    }
    const request: SessionRequest = {
      workspace: environment.workspace,
      state: environment.state,
      config: openCodeConfig(session, host.relay, token),
      agent: job.agent,
      // Only the reference: the upstream and settings reach the session through `config`, with the relay in place of the upstream.
      model: { providerID: session.model.providerID, id: session.model.id, variant: session.model.variant },
      ...(session.kind === "claude-agent" && { connect: { integrationID: "claude-agent", methodID: "claude-login" } }),
      permissions: job.permissions,
      prompt: job.prompt,
      stopCondition: job.stopCondition,
      ...(job.bin !== undefined && { bin: job.bin }),
    };
    const requestPath = join(environment.state, "request.json");
    await writeFile(requestPath, JSON.stringify(request));
    const home = environment.home;
    const run = await host.sandbox.run(
      sessionPolicy(environment, host.runtime, host.allowedHosts, job.writableWorkspace),
      [host.runtime.node, join(host.runtime.packageRoot, "src", "session-runner.ts"), requestPath],
      {
        HOME: home,
        XDG_CONFIG_HOME: join(home, ".config"),
        XDG_DATA_HOME: join(home, ".local", "share"),
        XDG_STATE_HOME: join(home, ".local", "state"),
        XDG_CACHE_HOME: join(home, ".cache"),
        LANG: "en_US.UTF-8",
        EVALS_SCENARIO: scenario,
        EVALS_ACTIONS: actions,
        // Claude Code writes to /tmp/claude-<uid> unless told otherwise, which the sandbox denies; the runner creates this directory.
        ...(session.kind === "claude-agent" && { OPENCODE_CLAUDE_PATH: session.executable, CLAUDE_CODE_TMPDIR: join(environment.state, "tmp") }),
      },
      AbortSignal.any([job.signal, AbortSignal.timeout(job.timeoutMs)]),
    );
    if (run.exitCode !== 0) {
      throw new Error(`session runner exited with ${run.exitCode}: ${run.stderr.trim()}`);
    }
    // The session can write its state directory, so the report is read without following links.
    const reportText = (await captureFiles(environment.state, ["report.json"]))["report.json"];
    if (reportText === undefined || reportText === null) {
      throw new Error("the session wrote no report");
    }
    const report = SessionReport.parse(JSON.parse(reportText));
    let relay: RelayRecord | undefined;
    if (session.kind === "claude-agent") {
      const seen = host.relay.messagesRecord(token);
      if (!seen) {
        throw new Error("the relay has no record of the session");
      }
      // Checked first, so a step the relay refused is reported as the reason the session failed.
      const problems = sessionProblems({ model: request.model, agent: job.agent }, report, seen);
      if (problems.length > 0) {
        throw new Error(`the session cannot be scored: ${problems.join("; ")}`);
      }
      relay = { ...seen.record, ...(replaySha256 && { replaySha256 }) };
      report.costUSD = messagesCostUSD(seen.record.usage, session.model.prices);
    }
    const failed = Object.entries(await captureFiles(environment.workspace, job.simulationErrorPaths ?? [])).filter(([, content]) => content !== null);
    if (failed.length > 0) {
      throw new Error(`the simulation failed: the session left ${failed.map(([path]) => path).join(", ")}`);
    }
    // A session the runner stopped for its stop file or a question form is a result; one that ended by itself must have succeeded.
    if (report.end.kind === "finished" && report.end.outcome !== "succeeded") {
      throw new Error(`session ended ${report.end.outcome}`);
    }
    return await capture(environment.workspace, report, relay, environment.state);
  } finally {
    host.relay.revokeToken(token);
    // Whatever ended the session, including a runner failure or timeout, its simulation error files are kept before
    // its directories go; a failure to keep them leaves the session's own error as the one reported.
    if (job.diagnostics !== undefined) {
      await keepDiagnostics(environment.workspace, job.simulationErrorPaths ?? [], job.diagnostics).catch(() => undefined);
    }
    await rm(root, { recursive: true, force: true });
  }
}

/**
 * Copies the files at `paths` under `workspace` that exist into `diagnostics`, which must not exist yet, so a trial never
 * writes into another's. Each is read on its own without following links, so a link at one path refuses only that
 * one, and kept owner-only, since they can hold the scenario's private values.
 */
async function keepDiagnostics(workspace: string, paths: ReadonlyArray<string>, diagnostics: string): Promise<void> {
  const read = await Promise.all(paths.map(async (path) => (await captureFiles(workspace, [path]).catch(() => undefined))?.[path]));
  const failed = paths.flatMap((path, index) => {
    const content = read[index];
    return typeof content === "string" ? [[path, content] as const] : [];
  });
  if (failed.length === 0) {
    return;
  }
  await mkdir(dirname(diagnostics), { recursive: true, mode: 0o700 });
  await mkdir(diagnostics, { mode: 0o700 });
  for (const [path, content] of failed) {
    await mkdir(dirname(join(diagnostics, path)), { recursive: true, mode: 0o700 });
    await writeFile(join(diagnostics, path), content, { flag: "wx", mode: 0o600 });
  }
}

/**
 * Reads the named files under `workspace`: content, or null when the file is gone. Fails on a symlink anywhere on the
 * path, so a session cannot make the host read a file outside its workspace.
 */
export async function captureFiles(workspace: string, paths: ReadonlyArray<string>): Promise<Record<string, string | null>> {
  const files: Record<string, string | null> = {};
  for (const path of paths) {
    const segments = path.split("/");
    let current = workspace;
    let missing = false;
    for (const [index, segment] of segments.entries()) {
      current = join(current, segment);
      const stat = await lstat(current).catch(() => undefined);
      if (!stat) {
        missing = true;
        break;
      }
      const last = index === segments.length - 1;
      if (stat.isSymbolicLink() || (last ? !stat.isFile() : !stat.isDirectory())) {
        throw new Error(`${path} is not a regular file inside the workspace`);
      }
    }
    if (missing) {
      files[path] = null;
      continue;
    }
    // O_NOFOLLOW: a file swapped for a symlink after the check above is refused, not followed.
    const handle = await open(current, constants.O_RDONLY | constants.O_NOFOLLOW);
    try {
      files[path] = await handle.readFile("utf8");
    } finally {
      await handle.close();
    }
  }
  return files;
}
