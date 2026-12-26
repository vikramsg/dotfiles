/**
 * The environment every task session shares, and running one session in it on the host side: a fresh
 * directory tree per session, the session runner inside the sandbox with its provider's credential, and a plain-file
 * capture afterwards. The host never runs git or any other program in a directory a session has written to.
 */
import { constants } from "node:fs";
import { lstat, mkdir, mkdtemp, open, realpath, rm, writeFile } from "node:fs/promises";
import { join } from "node:path";
import { SessionReport } from "./models.ts";
import type { PermissionRule, SandboxEnvironment, SeedTurn, SessionModel, SessionRequest, StopCondition } from "./models.ts";
import { sessionPolicy } from "./sandbox.ts";
import type { Runtime, Sandbox } from "./sandbox.ts";

/**
 * The model every task session runs on, with what its provider signs in with inside the sandbox: the API key for Azure,
 * or for `claude-agent` a Claude subscription token and the Claude Code executable OpenCode starts.
 */
export type SessionProvider =
  | { model: Extract<SessionModel, { providerID: "azure" }>; apiKey: string }
  | { model: Extract<SessionModel, { providerID: "claude-agent" }>; oauthToken: string; executable: string };

/** The hosts a session on `model` must reach: its provider's API, and nothing else. */
export function sessionHosts(model: SessionModel): Array<string> {
  switch (model.providerID) {
    case "azure":
      return [new URL(model.upstream).host];
    case "claude-agent":
      return ["api.anthropic.com"];
    default:
      return model satisfies never;
  }
}

export type SessionHost = {
  provider: SessionProvider;
  /** Caps the harness agent's model steps per prompt, so a looping session cannot run up cost without bound. */
  maxStepsPerSession: number;
  /** A sandbox opened for {@link sessionHosts} of the provider's model. */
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

/**
 * OpenCode config for one session: the model, its agent's step cap, and for Azure the provider's endpoint and key.
 * `claude-agent` needs no provider settings: the runner signs Claude Code in.
 */
function openCodeConfig(provider: SessionProvider, agent: string, maxSteps: number): SessionRequest["config"] {
  const { model } = provider;
  const common = { model: `${model.providerID}/${model.id}`, share: "disabled", agents: { [agent]: { steps: maxSteps } } };
  if (!("apiKey" in provider)) {
    return common;
  }
  const { upstream, providerSettings, modelSettings, id } = provider.model;
  return {
    ...common,
    providers: { azure: { settings: { ...providerSettings, baseURL: upstream, apiKey: provider.apiKey }, models: { [id]: { settings: modelSettings } } } },
  };
}

/**
 * Runs one session until its stop condition and passes its workspace and report to `capture` before the session's
 * directories are removed. Rejects when the sandboxed runner fails, writes no valid report, or the session ended by
 * itself without succeeding; the directories are removed either way.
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
    ...(job.upstream && { upstream: join(root, "upstream") }),
  };
  try {
    for (const dir of [environment.workspace, environment.home, environment.state]) {
      await mkdir(dir);
    }
    await job.prepare(environment.workspace);
    if (job.upstream && environment.upstream) {
      // The sandbox policy lets the session read it but not write it.
      await mkdir(environment.upstream);
      await job.upstream(environment.upstream);
    }
    const { provider } = host;
    const request: SessionRequest = {
      workspace: environment.workspace,
      state: environment.state,
      config: openCodeConfig(provider, job.agent, host.maxStepsPerSession),
      agent: job.agent,
      // Only the reference: an Azure model's endpoint, key and settings reach the session through `config`.
      model: { providerID: provider.model.providerID, id: provider.model.id, variant: provider.model.variant },
      ...("oauthToken" in provider && { claudeCode: { oauthToken: provider.oauthToken, executable: provider.executable } }),
      permissions: job.permissions,
      seed: [...job.seed],
      prompt: job.prompt,
      stopCondition: job.stopCondition,
    };
    const requestPath = join(environment.state, "request.json");
    await writeFile(requestPath, JSON.stringify(request));
    const home = environment.home;
    const run = await host.sandbox.run(
      sessionPolicy(environment, host.runtime, sessionHosts(provider.model), "executable" in provider ? provider.executable : undefined),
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
      job.bin === undefined ? [] : [join(environment.workspace, job.bin)],
      host.runtime.uv,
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
    // A session the runner stopped for its stop condition is a result; one that ended by itself must have succeeded.
    if (report.end.kind === "finished" && report.end.outcome !== "succeeded") {
      throw new Error(`session ended ${report.end.outcome}`);
    }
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
