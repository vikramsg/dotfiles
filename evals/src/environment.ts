/**
 * The environment every task session shares, and running one session in it on the host side: a fresh
 * directory tree per session, a synthetic relay token, the session runner inside the sandbox, and a plain-file capture
 * afterwards. The host never runs git or any other program in a directory a session has written to.
 */
import { constants } from "node:fs";
import { lstat, mkdir, mkdtemp, open, realpath, rm, writeFile } from "node:fs/promises";
import { join } from "node:path";
import { SessionReport } from "./models.ts";
import type { Model, PermissionRule, SandboxEnvironment, SessionRequest, StopCondition } from "./models.ts";
import { sessionPolicy } from "./sandbox.ts";
import type { Runtime, Sandbox } from "./sandbox.ts";

export type SessionHost = {
  /** The one model the relay serves; every session runs on it. */
  model: Model;
  sandbox: Sandbox;
  relay: { url: string; issueToken(): string; revokeToken(token: string): void };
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
function openCodeConfig(model: Model, relayURL: string, token: string): SessionRequest["config"] {
  const { providerID, id } = model;
  return {
    model: `${providerID}/${id}`,
    share: "disabled",
    providers: {
      [providerID]: {
        settings: { ...model.providerSettings, baseURL: relayURL, apiKey: token },
        models: { [id]: { settings: model.modelSettings } },
      },
    },
  };
}

/**
 * Runs one session until its stop condition and passes its workspace and report to `capture` before the session's
 * directories are removed. Rejects when the sandboxed runner fails, writes no valid report, or the session ended by
 * itself without succeeding; the directories and token are released either way.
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
    if (job.upstream) {
      // In the session root, which the sandbox policy lets the session read but not write.
      const upstream = join(root, "upstream");
      await mkdir(upstream);
      await job.upstream(upstream);
    }
    const request: SessionRequest = {
      workspace: environment.workspace,
      state: environment.state,
      config: openCodeConfig(host.model, host.relay.url, token),
      agent: job.agent,
      // Only the reference: the upstream and settings reach the session through `config`, with the relay in place of the upstream.
      model: { providerID: host.model.providerID, id: host.model.id, variant: host.model.variant },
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
    // A session the runner stopped for its stop file or a question form is a result; one that ended by itself must have succeeded.
    if (report.end.kind === "finished" && report.end.outcome !== "succeeded") {
      throw new Error(`session ended ${report.end.outcome}`);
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
