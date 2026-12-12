/**
 * Runs sandboxed OpenCode sessions on the host side: a fresh directory tree per session, a synthetic relay token, the
 * session runner inside the sandbox, and a plain-file capture afterwards. The host never runs git or any other program
 * in a directory a session has written to.
 */
import { constants } from "node:fs";
import { lstat, mkdir, mkdtemp, open, realpath, rm, writeFile } from "node:fs/promises";
import { join } from "node:path";
import { writeFixture } from "./fixture.ts";
import type { FixturePlan, Git } from "./fixture.ts";
import { SessionReport } from "./models.ts";
import type { Harness, Outcome, OutcomeSpec, SandboxEnvironment, SessionRequest, Trial } from "./models.ts";
import { sessionPolicy } from "./sandbox.ts";
import type { Runtime, Sandbox } from "./sandbox.ts";

export type SessionHost = {
  sandbox: Sandbox;
  relay: { url: string; issueToken(): string; revokeToken(token: string): void };
  allowedHosts: ReadonlyArray<string>;
  runtime: Runtime;
  /** Directory that holds one fresh subdirectory per session, removed when the session ends. */
  sessionsRoot: string;
};

export type SessionJob = {
  harness: Harness;
  prompt: string;
  writableWorkspace: boolean;
  /** Fills the empty workspace before the session starts. */
  prepare(workspace: string): Promise<void>;
  /** Bounds the whole session, so a stuck model or tool cannot hold the run. */
  timeoutMs: number;
  signal: AbortSignal;
};

/** OpenCode config for one session: the harness's model, served through the relay with a synthetic token. */
function openCodeConfig(harness: Harness, relayURL: string, token: string): SessionRequest["config"] {
  const { providerID, id } = harness.model;
  return {
    model: `${providerID}/${id}`,
    share: "disabled",
    providers: {
      [providerID]: {
        settings: { ...harness.providerSettings, baseURL: relayURL, apiKey: token },
        models: { [id]: { settings: harness.modelSettings } },
      },
    },
  };
}

/**
 * Runs one session and passes its workspace and report to `capture` before the session's directories are removed.
 * Rejects when the sandboxed runner fails or writes no valid report; the directories and token are released either way.
 */
export async function runSession<T>(
  host: SessionHost,
  job: SessionJob,
  capture: (workspace: string, report: SessionReport) => Promise<T>,
): Promise<T> {
  const root = await realpath(await mkdtemp(join(host.sessionsRoot, "session-")));
  const environment: SandboxEnvironment = {
    root,
    workspace: join(root, "workspace"),
    home: join(root, "home"),
    state: join(root, "state"),
  };
  const token = host.relay.issueToken();
  try {
    for (const dir of [environment.workspace, environment.home, environment.state]) {
      await mkdir(dir);
    }
    await job.prepare(environment.workspace);
    const request: SessionRequest = {
      workspace: environment.workspace,
      state: environment.state,
      config: openCodeConfig(job.harness, host.relay.url, token),
      agent: job.harness.agent,
      model: job.harness.model,
      permissions: job.harness.permissions,
      prompt: job.prompt,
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
    if (report.finish !== "succeeded") {
      throw new Error(`session ended ${report.finish}`);
    }
    return await capture(environment.workspace, report);
  } finally {
    host.relay.revokeToken(token);
    await rm(root, { recursive: true, force: true });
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

/** Runs one trial of a task and returns its outcome; a harness or session failure becomes an `error` outcome. */
export async function runTrial(
  host: SessionHost,
  git: Git,
  trial: Trial,
  task: { prompt: string; harness: Harness; outcome: OutcomeSpec; plan: FixturePlan; timeoutMs: number },
  signal: AbortSignal,
): Promise<Outcome> {
  const job: SessionJob = {
    harness: task.harness,
    prompt: task.prompt,
    writableWorkspace: true,
    prepare: (workspace) => writeFixture(git, task.plan, workspace),
    timeoutMs: task.timeoutMs,
    signal,
  };
  try {
    return await runSession(host, job, async (workspace, session) => ({
      kind: "captured",
      trialId: trial.id,
      files: task.outcome.kind === "files" ? await captureFiles(workspace, task.outcome.paths) : {},
      session,
    }));
  } catch (error) {
    return { kind: "error", trialId: trial.id, error: error instanceof Error ? error.message : String(error) };
  }
}
