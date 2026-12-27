import { inspect } from "node:util";
import { expect, test } from "vitest";
import { credentialResolver, Secret, takeCredentialOverrides } from "../src/credentials.ts";
import type { CredentialSources } from "../src/credentials.ts";
import { bindResponses, prepareSessionLaunch } from "../src/provider-auth.ts";
import type { Model } from "../src/models.ts";

const now = 1_800_000_000_000;
const active = "active-azure-key";
const azureExport = JSON.stringify([
  { active: false, value: { type: "key", key: "stale-key" } },
  { active: true, value: { type: "key", key: active } },
]);
const signIn = (expiresAt: number) => JSON.stringify({ claudeAiOauth: { accessToken: "claude-token", expiresAt } });
const model: Model = {
  upstream: "https://model.invalid/v1", providerID: "azure", id: "judge", variant: "low",
  providerSettings: {}, modelSettings: {}, price: { inputUSDPerMillion: 1, outputUSDPerMillion: 1 },
};

function fakeSources(stores: { azure?: string; claude?: string | null } = {}) {
  const reads: Array<string> = [];
  const sources: CredentialSources = {
    readOpenCodeAzure: async () => {
      reads.push("opencode");
      return stores.azure ?? azureExport;
    },
    readClaudeCredentials: async () => {
      reads.push("claude");
      return stores.claude === undefined ? signIn(now + 30 * 60_000) : stores.claude;
    },
    now: () => now,
  };
  return { reads, sources };
}

test("scrubs, trims and prefers overrides without reading host stores", async () => {
  const env = { EVALS_AZURE_API_KEY: " env-azure\n", EVALS_CLAUDE_CODE_OAUTH_TOKEN: "env-claude", PATH: "/usr/bin" };
  const { sources, reads } = fakeSources();
  const resolve = credentialResolver(takeCredentialOverrides(env), sources);
  expect(env).toEqual({ PATH: "/usr/bin" });
  expect((await resolve("azure-key")).reveal()).toBe("env-azure");
  expect((await resolve("claude-subscription")).reveal()).toBe("env-claude");
  expect(reads).toEqual([]);
});

test("blank overrides use the active OpenCode key and the stored Claude sign-in", async () => {
  const overrides = takeCredentialOverrides({ EVALS_AZURE_API_KEY: " \n", EVALS_CLAUDE_CODE_OAUTH_TOKEN: "" });
  const { sources } = fakeSources();
  const resolve = credentialResolver(overrides, sources);
  expect((await resolve("azure-key")).reveal()).toBe(active);
  expect((await resolve("claude-subscription")).reveal()).toBe("claude-token");
});

test("the judge and an Azure session share one read without consulting Claude", async () => {
  const { price: _, ...session } = model;
  const { reads, sources } = fakeSources();
  const resolve = credentialResolver({}, sources);
  await Promise.all([bindResponses(model, resolve, fetch), prepareSessionLaunch(session, resolve)]);
  expect(reads).toEqual(["opencode"]);
});

test("missing or expiring credentials fail with their source", async () => {
  const { sources } = fakeSources({ azure: "[]", claude: null });
  const resolve = credentialResolver({}, sources);
  await expect(resolve("azure-key")).rejects.toThrow(/no active Azure API key/);
  await expect(resolve("claude-subscription")).rejects.toThrow(/not signed in/);
  await expect(credentialResolver({}, fakeSources({ claude: signIn(now + 60_000) }).sources)("claude-subscription")).rejects.toThrow(/expires within 5 minutes/);
});

test("malformed stores and source failures do not disclose their contents", async () => {
  const { sources } = fakeSources({ azure: '[{"active":true,"value":{"type":"oauth","access":"secret-canary"}}]' });
  const malformed = credentialResolver({}, sources)("azure-key");
  await expect(malformed).rejects.toThrow(/unexpected format in `opencode auth export azure`/);
  await expect(malformed).rejects.not.toThrow("secret-canary");
  const failure = credentialResolver({}, { ...sources, readOpenCodeAzure: async () => { throw new Error("secret-canary"); } })("azure-key");
  await expect(failure).rejects.toThrow(/could not read `opencode auth export azure`/);
  await expect(failure).rejects.not.toThrow("secret-canary");
});

test("serializing or inspecting a credential never exposes its value", () => {
  const key = "secret-canary";
  const secret = Secret.parse(key);
  expect(JSON.stringify(secret)).not.toContain(key);
  expect(inspect(secret)).not.toContain(key);
});

test("the bound transport refuses another endpoint and disables redirects", async () => {
  const calls: Array<RequestInit["redirect"]> = [];
  const transport = await bindResponses(model, async () => Secret.parse(active), async (_url, init) => {
    calls.push(init?.redirect);
    return new Response(null, { status: 302, headers: { location: "https://elsewhere.invalid" } });
  });
  await expect(transport.fetch("https://elsewhere.invalid")).rejects.toThrow(/different Responses endpoint/);
  const response = await transport.fetch(`${transport.url}/responses`);
  expect(response.status).toBe(302);
  expect(calls).toEqual(["error"]);
});

test("the bound transport does not repeat a credential in a thrown fetch error", async () => {
  const transport = await bindResponses(model, async () => Secret.parse(active), async () => { throw new Error(`bad key: ${active}`); });
  await expect(transport.fetch(`${transport.url}/responses`)).rejects.toThrow("the model error holds the model credential");
});
