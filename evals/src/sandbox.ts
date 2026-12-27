/**
 * Runs the session runner inside Anthropic's sandbox runtime (SRT): `sandbox-exec` on macOS, bubblewrap on Linux. Every
 * session gets the same policy shape: it reads only its own directories and the runtime it needs, writes only its own
 * directories, and reaches the network only through SRT's proxy to the allowed hosts: those of the model its sessions
 * run on.
 */
import { SandboxManager } from "@anthropic-ai/sandbox-runtime";
import { spawn } from "node:child_process";
import { constants } from "node:fs";
import { access, realpath } from "node:fs/promises";
import { findPackageJSON } from "node:module";
import { basename, dirname, extname, join, sep } from "node:path";
import type { SandboxEnvironment, SandboxPolicy } from "./models.ts";

/** Host paths the sandbox needs to start the session runner. */
export type Runtime = {
  node: string;
  entrypoint: string;
  dependencies: ReadonlyArray<string>;
  repository: string;
  runs: string;
  /** The real path of the host's `uv` binary when no system tool directory holds one, so fixture uv scripts can run. */
  uv?: string;
};

/** The manifest through which Node finds a bare package, before following its package link. */
function dependencyManifest(name: string, from: string | URL): string {
  const manifest = findPackageJSON(name, from);
  if (manifest === undefined) {
    throw new Error(`cannot resolve package ${name} from ${from}`);
  }
  return manifest;
}

/** The install directories holding the runner's packages and their transitive dependencies. */
export async function dependencyDirectories(names: ReadonlyArray<string>, from: string | URL): Promise<Array<string>> {
  const directories = new Set<string>();
  for (const name of names) {
    const manifest = dependencyManifest(name, from);
    const parts = name.split("/");
    const installDirectory = (path: string) => parts.reduce((parent) => dirname(parent), dirname(path));
    directories.add(installDirectory(manifest));

    const resolved = await realpath(manifest);
    const segments = resolved.split(sep);
    const store = segments.lastIndexOf(".pnpm");
    // pnpm's links can point at sibling packages anywhere in the virtual store, including transitively.
    directories.add(store === -1 ? installDirectory(resolved) : segments.slice(0, store + 1).join(sep));
  }
  return [...directories];
}

export async function sessionRuntime(entrypoint: string, repository: string, runs: string): Promise<Runtime> {
  const uv = await hostUv(process.env.PATH, hostSandbox(process.platform).path);
  const executable = await realpath(entrypoint);
  return {
    node: await realpath(process.execPath),
    entrypoint: executable,
    dependencies: await dependencyDirectories(["@anthropic-ai/sandbox-runtime", "@opencode/sdk", "commander", "undici", "zod"], executable),
    repository,
    runs,
    ...(uv && { uv }),
  };
}

/** What differs between the platforms SRT sandboxes on: the host directories a session may not read, the tool directories on its `PATH`, and the macOS services it may look up. */
export type HostSandbox = { denyRead: Array<string>; path: Array<string>; allowMachLookup: Array<string> };

/** The sandbox settings of `platform`. Throws for a platform other than macOS and Linux. */
export function hostSandbox(platform: NodeJS.Platform): HostSandbox {
  switch (platform) {
    case "darwin":
      return {
        denyRead: ["/Users", "/Volumes", "/private/tmp", "/private/var/folders"],
        // The system and Homebrew tool directories, with the Command Line Tools first so git runs without the xcrun shim,
        // which writes to the user's temp dir.
        path: ["/Library/Developer/CommandLineTools/usr/bin", "/usr/local/bin", "/opt/homebrew/bin", "/usr/bin", "/bin", "/usr/sbin", "/sbin"],
        // uv reads the system proxy settings from configd when it starts and panics when it cannot, so a session could not
        // run the repository's uv-backed scripts. Network access itself stays limited to the allowed hosts.
        allowMachLookup: ["com.apple.SystemConfiguration.configd"],
      };
    case "linux":
      return {
        denyRead: ["/home", "/root", "/tmp", "/var/tmp", "/mnt", "/media"],
        path: ["/usr/local/bin", "/usr/bin", "/bin", "/usr/sbin", "/sbin"],
        allowMachLookup: [],
      };
    default:
      throw new Error(`evals runs task sessions on macOS (sandbox-exec) or Linux (bubblewrap); ${platform} is not supported`);
  }
}

/**
 * The real path of the first `uv` on `PATH`, or undefined when there is none or the sandbox's own tool directories
 * already hold it. A `uv` that resolves to another program, such as a version manager's shim, is not one a session
 * can run, so it is left out too.
 */
export async function hostUv(path: string | undefined, sandboxPath: ReadonlyArray<string>): Promise<string | undefined> {
  for (const directory of (path ?? "").split(":").filter(Boolean)) {
    const candidate = join(directory, "uv");
    if (await access(candidate, constants.X_OK).then(() => true, () => false)) {
      const resolved = await realpath(candidate);
      return sandboxPath.includes(directory) || basename(resolved) !== "uv" ? undefined : resolved;
    }
  }
  return undefined;
}

/**
 * The policy for one session. Reads under the user, volume and temporary directories, the repository, artifacts and
 * the sessions root are denied except the session's own directories and the runner's runtime. The session writes
 * its workspace, home and state; its upstream directory, when it has one, is read-only.
 */
export function sessionPolicy(
  environment: SandboxEnvironment,
  runtime: Runtime,
  allowedHosts: ReadonlyArray<string>,
  extraReadPaths: ReadonlyArray<string> = [],
): SandboxPolicy {
  const directory = dirname(runtime.entrypoint);
  const extension = extname(runtime.entrypoint);
  return {
    // Repository, artifacts and sessions may live outside the host's default denied roots.
    denyRead: [...hostSandbox(process.platform).denyRead, runtime.repository, runtime.runs, dirname(environment.root)],
    // Each session directory is listed by itself, never their parent: on Linux SRT binds the readable paths read-only
    // after the writable ones, so a parent would make home and state read-only. Linux reads the writable directories
    // through their writable binds; macOS denies reading them unless they are listed here too.
    allowRead: [
      environment.workspace,
      environment.home,
      environment.state,
      ...(environment.upstream === undefined ? [] : [environment.upstream]),
      runtime.node,
      ...(runtime.uv === undefined ? [] : [runtime.uv]),
      ...runtime.dependencies,
      ...extraReadPaths,
      join(directory, "..", "package.json"),
      runtime.entrypoint,
      join(directory, `session-runner${extension}`),
      join(directory, `session-auth${extension}`),
      join(directory, `models${extension}`),
    ],
    allowWrite: [environment.home, environment.state, environment.workspace],
    allowedHosts: [...allowedHosts],
  };
}

export type SandboxRun = { exitCode: number | null; stderr: string };

export type Sandbox = {
  /**
   * Runs `argv` under `policy` with exactly `env` plus SRT's proxy settings and a `PATH` of `pathPrefix`, the system
   * tool directories and the directory of `uv`, if given. `argv` must hold trusted paths: SRT runs it through its own
   * shell, so each entry is single-quoted. The abort signal kills the whole process group.
   */
  run(policy: SandboxPolicy, argv: ReadonlyArray<string>, env: Record<string, string>, signal: AbortSignal, pathPrefix?: ReadonlyArray<string>, uv?: string): Promise<SandboxRun>;
  [Symbol.asyncDispose](): Promise<void>;
};

const quote = (value: string) => `'${value.replaceAll("'", `'\\''`)}'`;

/**
 * Starts SRT's proxies for `allowedHosts`. Every policy passed to `run` must allow the same hosts. Throws on a platform
 * other than macOS and Linux, and, from SRT, when Linux lacks `bwrap`, `socat` or `rg`.
 */
export async function openSandbox(allowedHosts: ReadonlyArray<string>): Promise<Sandbox> {
  const host = hostSandbox(process.platform);
  await SandboxManager.initialize({
    network: {
      allowedDomains: [...allowedHosts],
      deniedDomains: [],
      ...(host.allowMachLookup.length > 0 && { allowMachLookup: host.allowMachLookup }),
    },
    filesystem: { denyRead: [], allowWrite: [], denyWrite: [] },
  });
  // On Linux the in-sandbox relays reach SRT's proxy through these sockets in the host's temporary directory, which the
  // policy denies; on macOS there are none.
  const proxySockets = [SandboxManager.getLinuxHttpSocketPath(), SandboxManager.getLinuxSocksSocketPath()].filter((path) => path !== undefined);
  return {
    async run(policy, argv, env, signal, pathPrefix = [], uv) {
      if (policy.allowedHosts.join() !== allowedHosts.join()) {
        throw new Error("policy hosts differ from the sandbox's");
      }
      signal.throwIfAborted();
      const path = [...pathPrefix, ...host.path, ...(uv === undefined ? [] : [dirname(uv)])].join(":");
      // SRT invokes its launcher by name. Stand-ins take precedence only after the sandbox starts.
      const invocation = ["/usr/bin/env", `PATH=${path}`, ...argv];
      const wrapped = await SandboxManager.wrapWithSandboxArgv(invocation.map(quote).join(" "), undefined, {
        filesystem: { denyRead: policy.denyRead, allowRead: [...policy.allowRead, ...proxySockets], allowWrite: policy.allowWrite, denyWrite: [] },
      });
      // On Linux each wrapped command counts as running until this cleanup, which also removes the mount points bwrap left
      // on the host; a wrap that throws has undone its own count.
      try {
        signal.throwIfAborted();
        const [command, ...args] = wrapped.argv;
        if (command === undefined) {
          throw new Error("the sandbox returned no command");
        }
        // SRT's returned env is the host's whole environment, so it is not passed on; its proxy settings travel in argv.
        const child = spawn(command, args, {
          env: { ...env, PATH: host.path.join(":") },
          stdio: ["ignore", "ignore", "pipe"],
          detached: true,
        });
        let stderr = "";
        child.stderr.on("data", (chunk: Buffer) => (stderr = (stderr + chunk.toString()).slice(-4000)));
        const kill = () => {
          try {
            if (child.pid) {
              process.kill(-child.pid, "SIGKILL");
            }
          } catch {
            // The process group has already exited.
          }
        };
        signal.addEventListener("abort", kill, { once: true });
        try {
          const exitCode = await new Promise<number | null>((resolve, reject) => {
            child.on("error", reject);
            child.on("close", resolve);
          });
          return { exitCode, stderr };
        } finally {
          signal.removeEventListener("abort", kill);
          // Stops anything the session left running, so nothing changes its files while the host reads them.
          kill();
        }
      } finally {
        SandboxManager.cleanupAfterCommand();
      }
    },
    async [Symbol.asyncDispose]() {
      await SandboxManager.reset();
    },
  };
}
