import { realpath } from "node:fs/promises";
import { findPackageJSON } from "node:module";
import { dirname, join } from "node:path";
import type { ResolveCredential, Secret } from "./credentials.ts";
import type { SessionLaunch } from "./environment.ts";
import type { ResponsesTransport } from "./judgment.ts";
import type { Model, SessionModel } from "./models.ts";

async function containsCredential(response: Response, secret: Secret): Promise<boolean> {
  const text = await response.clone().text();
  if (secret.occursIn(text)) {
    return true;
  }
  try {
    const payload: unknown = JSON.parse(text);
    return secret.occursIn(payload);
  } catch {
    return false;
  }
}

/** Binds the model's Responses endpoint to its credential; the fetch cannot sign calls to a different destination. */
export async function bindResponses(
  model: Model,
  resolveCredential: ResolveCredential,
  fetchModel: typeof fetch,
  signal?: AbortSignal,
): Promise<ResponsesTransport> {
  const secret = await resolveCredential("azure-key", signal);
  const url = model.upstream.replace(/\/+$/, "");
  const endpoint = new URL(`${url}/responses`).href;
  return {
    url,
    async fetch(input, init) {
      const request = new Request(input, init);
      if (request.url !== endpoint) {
        throw new Error("model tried to call a different Responses endpoint");
      }
      const headers = new Headers(request.headers);
      headers.delete("authorization");
      headers.set("api-key", secret.reveal());
      let response: Response | undefined;
      try {
        response = await fetchModel(input, { ...init, headers, redirect: "error" });
        if (await containsCredential(response, secret)) {
          throw new Error("the model reply holds the model credential");
        }
        return response;
      } catch (error) {
        await response?.body?.cancel().catch(() => {});
        const message = error instanceof Error ? error.message : String(error);
        if (secret.occursIn(message)) {
          // The original exception may contain the key in its message or cause.
          // oxlint-disable-next-line eslint/preserve-caught-error
          throw new Error("the model error holds the model credential");
        }
        throw error;
      }
    },
  };
}

/** The Claude Code executable shipped by the SDK's platform dependency. */
async function claudeCodeExecutable(): Promise<string> {
  const sdk = import.meta.resolve("@anthropic-ai/claude-agent-sdk");
  const name = `@anthropic-ai/claude-agent-sdk-${process.platform}-${process.arch}`;
  const manifest = findPackageJSON(name, sdk);
  if (manifest === undefined) {
    throw new Error(`cannot resolve ${name} from the Claude Agent SDK`);
  }
  return realpath(join(dirname(manifest), "claude"));
}

export async function prepareSessionLaunch(
  model: SessionModel,
  resolveCredential: ResolveCredential,
  executable = claudeCodeExecutable,
): Promise<SessionLaunch> {
  const common = (agent: string, maxSteps: number) => ({
    model: `${model.providerID}/${model.id}`, share: "disabled", agents: { [agent]: { steps: maxSteps } },
  });
  switch (model.providerID) {
    case "azure": {
      const secret = await resolveCredential("azure-key");
      const { providerID, id, variant, upstream, providerSettings, modelSettings } = model;
      return {
        allowedHosts: [new URL(upstream).host],
        extraReadPaths: [],
        containsCredential: secret.occursIn,
        request: (agent, maxSteps) => ({
          kind: "configured",
          model: { providerID, id, variant },
          config: {
            ...common(agent, maxSteps),
            providers: { [providerID]: { settings: { ...providerSettings, baseURL: upstream, apiKey: secret.reveal() }, models: { [id]: { settings: modelSettings } } } },
          },
        }),
      };
    }
    case "claude-agent": {
      const secret = await resolveCredential("claude-subscription");
      const program = await executable();
      return {
        allowedHosts: ["api.anthropic.com"],
        extraReadPaths: [program],
        containsCredential: secret.occursIn,
        request: (agent, maxSteps) => ({ kind: "subscription", model, config: common(agent, maxSteps), token: secret.reveal(), executable: program }),
      };
    }
  }
}
