/**
 * The environment every task session shares, and running one session in it on the host side: a fresh
 * directory tree per session, the session runner inside the sandbox with its provider's credential, and a plain-file
 * capture afterwards. The host never runs git or any other program in a directory a session has written to.
 */
import { constants } from "node:fs";
import { lstat, mkdir, mkdtemp, open, realpath, rm, writeFile } from "node:fs/promises";
import { join } from "node:path";
import { SessionReport } from "./models.ts";
import type { PermissionRule, SandboxEnvironment, SeedTurn, SessionLaunchRequest, SessionRequest, StopCondition } from "./models.ts";
import { sessionPolicy } from "./sandbox.ts";
import type { Runtime, Sandbox } from "./sandbox.ts";

export type SessionLaunch = {
  allowedHosts: ReadonlyArray<string>;
  extraReadPaths: ReadonlyArray<string>;
  containsCredential(value: unknown): boolean;
  request(agent: string, maxSteps: number): SessionLaunchRequest;
};

export type SessionHost = {
  launch: SessionLaunch;
  /** Caps the harness agent's model steps per prompt, so a looping session cannot run up cost without bound. */
  maxStepsPerSession: number;
  /** A sandbox opened for the launch's allowed hosts. */
  sandbox: Sandbox;
  runtime: Runtime;
  /** Directory that holds one fresh subdirectory per session, removed when the session ends. */
  sessionsRoot: string;
};

export type SessionJob = {
  agent: string;
  permissions: Array<PermissionRule>;
  /** Earlier turns the session continues, imported before `prompt`. */
  seed: ReadonlyArray<SeedTurn>;
  prompt: string;
  stopCondition: StopCondition;
  /** A workspace directory put first on the session's `PATH`. */
  bin?: string;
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

async function prepareSessionEnvironment(root: string, job: SessionJob): Promise<SandboxEnvironment> {
  const environment: SandboxEnvironment = {
    root,
    workspace: join(root, "workspace"),
    home: join(root, "home"),
    state: join(root, "state"),
    ...(job.upstream && { upstream: join(root, "upstream") }),
  };
  for (const dir of [environment.workspace, environment.home, environment.state]) {
    await mkdir(dir);
  }
  await job.prepare(environment.workspace);
  if (job.upstream && environment.upstream) {
    // The sandbox policy lets the session read it but not write it.
    await mkdir(environment.upstream);
    await job.upstream(environment.upstream);
  }
  return environment;
}

async function launchSession(host: SessionHost, job: SessionJob, environment: SandboxEnvironment): Promise<void> {
  const { launch, runtime } = host;
  const request: SessionRequest = {
    workspace: environment.workspace,
    state: environment.state,
    launch: launch.request(job.agent, host.maxStepsPerSession),
    agent: job.agent,
    permissions: job.permissions,
    seed: [...job.seed],
    prompt: job.prompt,
    stopCondition: job.stopCondition,
  };
  const requestPath = join(environment.state, "request.json");
  await writeFile(requestPath, JSON.stringify(request), { mode: 0o600 });
  const home = environment.home;
  const run = await host.sandbox.run(
    sessionPolicy(environment, runtime, launch.allowedHosts, launch.extraReadPaths),
    [runtime.node, runtime.entrypoint, "internal", "session-runner", requestPath],
    {
      HOME: home,
      XDG_CONFIG_HOME: join(home, ".config"),
      XDG_DATA_HOME: join(home, ".local", "share"),
      XDG_STATE_HOME: join(home, ".local", "state"),
      XDG_CACHE_HOME: join(home, ".cache"),
      LANG: "en_US.UTF-8",
    },
    AbortSignal.any([job.signal, AbortSignal.timeout(job.timeoutMs)]),
    job.bin === undefined ? [] : [join(environment.workspace, job.bin)],
    runtime.uv,
  );
  if (run.exitCode !== 0) {
    throw new Error(`session runner exited with ${run.exitCode}: ${run.stderr.trim()}`);
  }
}

async function readSessionReport(state: string): Promise<SessionReport> {
  // The session can write its state directory, so read the report without following links.
  const reportText = (await captureFiles(state, ["report.json"]))["report.json"];
  if (reportText === undefined || reportText === null) {
    throw new Error("the session wrote no report");
  }
  const report = SessionReport.parse(JSON.parse(reportText));
  if (report.end.kind === "finished" && report.end.outcome !== "succeeded") {
    throw new Error(`session ended ${report.end.outcome}`);
  }
  return report;
}

/** Captures the workspace and report of one session before removing its directories. */
export async function runSession<T>(host: SessionHost, job: SessionJob, capture: (workspace: string, report: SessionReport) => Promise<T>): Promise<T> {
  const root = await mkdtemp(join(host.sessionsRoot, "session-"));
  try {
    const environment = await prepareSessionEnvironment(await realpath(root), job);
    await launchSession(host, job, environment);
    const report = await readSessionReport(environment.state);
    return await capture(environment.workspace, report);
  } finally {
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
      // Only a path that does not exist is missing; any other failure, such as a denied read, is an error.
      const stat = await lstat(current).catch((error: unknown) => {
        if (error instanceof Error && "code" in error && error.code === "ENOENT") {
          return undefined;
        }
        throw error;
      });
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
