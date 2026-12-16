/**
 * Runs the session runner inside Anthropic's sandbox runtime (SRT). Every session gets the same policy shape: it reads
 * only its own directories and the runtime it needs, writes only its own directories, and reaches the network only
 * through SRT's proxy to the allowed hosts: those of the model its sessions run on.
 */
import { SandboxManager } from "@anthropic-ai/sandbox-runtime";
import { spawn } from "node:child_process";
import { dirname, join } from "node:path";
import type { SandboxEnvironment, SandboxPolicy } from "./models.ts";

/** Host paths the sandbox needs to start the session runner. */
export type Runtime = {
  /** The package-local Node executable. */
  node: string;
  /** The real path of the `evals/` package. */
  packageRoot: string;
};

/**
 * The policy for one session. Reads under the user, volume and temporary directories, the checkout and the sessions
 * root are denied except the session's
 * own root and the runner's runtime: the Node binary, `node_modules`, `package.json` and the two source files the
 * runner imports. With `writableWorkspace` false, the session can read its workspace but not write it.
 */
export function sessionPolicy(
  environment: SandboxEnvironment,
  runtime: Runtime,
  allowedHosts: ReadonlyArray<string>,
  writableWorkspace: boolean,
): SandboxPolicy {
  return {
    // The checkout and the sessions root are denied by name too, in case they live outside these roots.
    denyRead: ["/Users", "/Volumes", "/private/tmp", "/private/var/folders", dirname(runtime.packageRoot), dirname(environment.root)],
    allowRead: [
      environment.root,
      runtime.node,
      join(runtime.packageRoot, "node_modules"),
      join(runtime.packageRoot, "package.json"),
      join(runtime.packageRoot, "src", "session-runner.ts"),
      join(runtime.packageRoot, "src", "models.ts"),
    ],
    allowWrite: [environment.home, environment.state, ...(writableWorkspace ? [environment.workspace] : [])],
    allowedHosts: [...allowedHosts],
  };
}

export type SandboxRun = { exitCode: number | null; stderr: string };

export type Sandbox = {
  /**
   * Runs `argv` under `policy` with exactly `env` plus SRT's proxy settings and a `PATH` of the system tool directories
   * after `pathPrefix`. `argv` must hold trusted paths: SRT runs it through its own shell, so each entry is
   * single-quoted. The abort signal kills the whole process group.
   */
  run(policy: SandboxPolicy, argv: ReadonlyArray<string>, env: Record<string, string>, signal: AbortSignal, pathPrefix?: ReadonlyArray<string>): Promise<SandboxRun>;
  [Symbol.asyncDispose](): Promise<void>;
};

const quote = (value: string) => `'${value.replaceAll("'", `'\\''`)}'`;

/** Starts SRT's proxies for `allowedHosts`. Every policy passed to `run` must allow the same hosts. */
export async function openSandbox(allowedHosts: ReadonlyArray<string>): Promise<Sandbox> {
  await SandboxManager.initialize({
    network: {
      allowedDomains: [...allowedHosts],
      deniedDomains: [],
      // uv reads the system proxy settings from configd when it starts and panics when it cannot, so a session could not
      // run the repository's uv-backed scripts. Network access itself stays limited to `allowedHosts`.
      allowMachLookup: ["com.apple.SystemConfiguration.configd"],
    },
    filesystem: { denyRead: [], allowWrite: [], denyWrite: [] },
  });
  return {
    async run(policy, argv, env, signal, pathPrefix = []) {
      if (policy.allowedHosts.join() !== allowedHosts.join()) {
        throw new Error("policy hosts differ from the sandbox's");
      }
      signal.throwIfAborted();
      const wrapped = await SandboxManager.wrapWithSandboxArgv(argv.map(quote).join(" "), undefined, {
        filesystem: { denyRead: policy.denyRead, allowRead: policy.allowRead, allowWrite: policy.allowWrite, denyWrite: [] },
      });
      signal.throwIfAborted();
      const [command, ...args] = wrapped.argv;
      if (command === undefined) {
        throw new Error("the sandbox returned no command");
      }
      // SRT's returned env is the host's whole environment, so it is not passed on; its proxy settings travel in argv.
      const child = spawn(command, args, {
        // The system and Homebrew tool directories, with the Command Line Tools first so git runs without the xcrun shim,
        // which writes to the user's temp dir.
        env: { ...env, PATH: [...pathPrefix, "/Library/Developer/CommandLineTools/usr/bin:/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin"].join(":") },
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
    },
    async [Symbol.asyncDispose]() {
      await SandboxManager.reset();
    },
  };
}
