import { mkdtemp, realpath, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { sessionHosts } from "../../src/environment.ts";
import type { SessionHost, SessionProvider } from "../../src/environment.ts";
import type { ExecutionHarness } from "../../src/models.ts";
import { hostSandbox, hostUv, openSandbox } from "../../src/sandbox.ts";
import type { Runtime } from "../../src/sandbox.ts";
import { startFakeUpstream } from "./fake-upstream.ts";

export const fakeRealKey = "fake-real-key-0123456789";

export const harness: ExecutionHarness = { agent: "build", permissions: [{ action: "question", resource: "*", effect: "deny" }] };

/** The real sandbox in front of a fake Azure model endpoint on loopback, its only allowed host. Dispose it to stop them and remove its sessions. */
export async function startRealHost() {
  const packageRoot = await realpath(resolve(import.meta.dirname, "../.."));
  const repository = resolve(packageRoot, "..");
  const uv = await hostUv(process.env.PATH, hostSandbox(process.platform).path);
  const runtime: Runtime = { node: await realpath(join(packageRoot, "node_modules/.bin/node")), packageRoot, repository, ...(uv && { uv }) };
  const sessionsRoot = await realpath(await mkdtemp(join(tmpdir(), "evals-real-")));
  const id = "gpt-6.2-sol";
  const upstream = await startFakeUpstream(id);
  const provider: SessionProvider = {
    model: { providerID: "azure", id, variant: "high", upstream: upstream.url.href, providerSettings: { transport: "http" }, modelSettings: { reasoningSummary: "auto" } },
    apiKey: fakeRealKey,
  };
  const allowedHosts = sessionHosts(provider.model);
  const sandbox = await openSandbox(allowedHosts);
  const host: SessionHost = { provider, maxStepsPerSession: 20, sandbox, runtime, sessionsRoot };
  return {
    host,
    allowedHosts,
    upstream,
    packageRoot,
    repository,
    async [Symbol.asyncDispose]() {
      await sandbox[Symbol.asyncDispose]();
      await upstream[Symbol.asyncDispose]();
      await rm(sessionsRoot, { recursive: true, force: true });
    },
  };
}
