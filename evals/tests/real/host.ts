import { mkdtemp, realpath, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import type { SessionHost } from "../../src/environment.ts";
import type { ExecutionHarness, Model } from "../../src/models.ts";
import { startRelay } from "../../src/relay.ts";
import { openSandbox } from "../../src/sandbox.ts";
import type { Runtime } from "../../src/sandbox.ts";
import { startFakeUpstream } from "./fake-upstream.ts";

export const fakeRealKey = "fake-real-key-0123456789";

export const harness: ExecutionHarness = { agent: "build", permissions: [{ action: "question", resource: "*", effect: "deny" }] };

/** The real relay and sandbox in front of a fake model endpoint. Dispose it to stop them and remove its sessions. */
export async function startRealHost() {
  const packageRoot = await realpath(resolve(import.meta.dirname, "../.."));
  const runtime: Runtime = { node: await realpath(join(packageRoot, "node_modules/.bin/node")), packageRoot };
  const sessionsRoot = await realpath(await mkdtemp(join(tmpdir(), "evals-real-")));
  const model: Omit<Model, "upstream"> = {
    providerID: "azure",
    id: "gpt-6.2-sol",
    variant: "high",
    providerSettings: { transport: "http" },
    modelSettings: { reasoningSummary: "auto" },
    price: { inputUSDPerMillion: 2, outputUSDPerMillion: 10 },
  };
  const upstream = await startFakeUpstream(model.id);
  const relay = await startRelay({ responses: { upstream: upstream.url, model: model.id, apiKey: fakeRealKey }, maxRequestsPerToken: 20 });
  const allowedHosts = [new URL(relay.url).host];
  const sandbox = await openSandbox(allowedHosts);
  const host: SessionHost = { session: { kind: "responses", model: { ...model, upstream: upstream.url.href } }, sandbox, relay, allowedHosts, runtime, sessionsRoot };
  return {
    host,
    upstream,
    packageRoot,
    async [Symbol.asyncDispose]() {
      await sandbox[Symbol.asyncDispose]();
      await relay[Symbol.asyncDispose]();
      await upstream[Symbol.asyncDispose]();
      await rm(sessionsRoot, { recursive: true, force: true });
    },
  };
}
