import { mkdir, mkdtemp, realpath, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { Secret } from "../../src/credentials.ts";
import type { SessionHost } from "../../src/environment.ts";
import type { ExecutionHarness } from "../../src/models.ts";
import { prepareSessionLaunch } from "../../src/provider-auth.ts";
import { openSandbox, sessionRuntime } from "../../src/sandbox.ts";
import { startFakeUpstream } from "./fake-upstream.ts";

export const fakeRealKey = "fake-real-key-0123456789";

export const harness: ExecutionHarness = { agent: "build", permissions: [{ action: "question", resource: "*", effect: "deny" }] };

/** The real sandbox in front of a fake Azure model endpoint on loopback, its only allowed host. Dispose it to stop them and remove its sessions. */
export async function startRealHost() {
  const root = await realpath(await mkdtemp(join(tmpdir(), "evals-real-")));
  const repository = join(root, "source");
  const runs = join(root, "runs");
  const sessionsRoot = join(root, "sessions");
  for (const directory of [repository, runs, sessionsRoot]) {
    await mkdir(directory);
    await writeFile(join(directory, "canary"), directory);
  }
  const packageRoot = resolve(import.meta.dirname, "../..");
  const runtime = await sessionRuntime(process.env.EVALS_TEST_ENTRYPOINT ?? join(packageRoot, "src", "cli.ts"), repository, runs);
  const id = "gpt-6.2-sol";
  const upstream = await startFakeUpstream(id);
  const launch = await prepareSessionLaunch(
    { providerID: "azure", id, variant: "high", upstream: upstream.url.href, providerSettings: { transport: "http" }, modelSettings: { reasoningSummary: "auto" } },
    async () => Secret.parse(fakeRealKey),
  );
  const { allowedHosts } = launch;
  const sandbox = await openSandbox(allowedHosts);
  const host: SessionHost = { launch, maxStepsPerSession: 20, sandbox, runtime, sessionsRoot };
  return {
    host,
    allowedHosts,
    upstream,
    packageRoot,
    repository,
    async [Symbol.asyncDispose]() {
      await sandbox[Symbol.asyncDispose]();
      await upstream[Symbol.asyncDispose]();
      await rm(root, { recursive: true, force: true });
    },
  };
}
