import { execFile } from "node:child_process";
import { readFile, realpath } from "node:fs/promises";
import { findPackageJSON } from "node:module";
import { dirname, join } from "node:path";
import { promisify } from "node:util";
import { z } from "zod";
import type { SessionProvider } from "./environment.ts";
import type { SessionModel } from "./models.ts";

const execFileAsync = promisify(execFile);
const OpenCodeAzureCredentials = z.array(z.object({ active: z.boolean(), value: z.object({ type: z.literal("key"), key: z.string().min(1) }) }));
const ClaudeCodeCredentials = z.object({ claudeAiOauth: z.object({ accessToken: z.string().min(1), expiresAt: z.number().int().positive() }) });
const CLAUDE_TOKEN_MIN_TTL_MS = 5 * 60_000;

export type CredentialOverrides = { azureApiKey: string | undefined; claudeToken: string | undefined };

/** Reads the host's stored credentials and the Claude Code executable `claude-agent` sessions run. */
export type CredentialSources = {
  readOpenCodeAzure(): Promise<string>;
  readClaudeCredentials(): Promise<string | null>;
  claudeCodeExecutable(): Promise<string>;
  now(): number;
};

/** Takes credential overrides out of `env` so child processes never inherit them. Blank values count as unset. */
export function takeCredentialOverrides(env: NodeJS.ProcessEnv): CredentialOverrides {
  const overrides = { azureApiKey: env.EVALS_AZURE_API_KEY?.trim() || undefined, claudeToken: env.EVALS_CLAUDE_CODE_OAUTH_TOKEN?.trim() || undefined };
  delete env.EVALS_AZURE_API_KEY;
  delete env.EVALS_CLAUDE_CODE_OAUTH_TOKEN;
  return overrides;
}

/** Parses a credential without quoting its value in errors. */
function parseSecret<T>(raw: string, schema: z.ZodType<T>, subject: string): T {
  let decoded: unknown;
  try {
    decoded = JSON.parse(raw);
  } catch {
    throw new Error(`${subject} is not valid JSON`);
  }
  const parsed = schema.safeParse(decoded);
  if (!parsed.success) {
    throw new Error(`unexpected format in ${subject}`);
  }
  return parsed.data;
}

/** The override or the active Azure key in OpenCode, shared by experiments and judge calibration. */
export async function resolveAzureApiKey(override: string | undefined, readOpenCodeAzure: () => Promise<string>): Promise<string> {
  if (override !== undefined) {
    return override;
  }
  const credentials = parseSecret(await readOpenCodeAzure(), OpenCodeAzureCredentials, "`opencode auth export azure`");
  const active = credentials.find((credential) => credential.active);
  if (!active) {
    throw new Error("OpenCode has no active Azure API key; add one with `opencode auth login` or set EVALS_AZURE_API_KEY");
  }
  return active.value.key;
}

async function claudeCodeToken(sources: CredentialSources): Promise<string> {
  const raw = await sources.readClaudeCredentials();
  if (raw === null) {
    throw new Error("Claude Code is not signed in on this host; sign in with `claude auth login` or set EVALS_CLAUDE_CODE_OAUTH_TOKEN");
  }
  const { claudeAiOauth } = parseSecret(raw, ClaudeCodeCredentials, "Claude Code's stored sign-in");
  if (claudeAiOauth.expiresAt <= sources.now() + CLAUDE_TOKEN_MIN_TTL_MS) {
    throw new Error("Claude Code's access token expires within 5 minutes; refresh it by running `claude`, or set EVALS_CLAUDE_CODE_OAUTH_TOKEN from `claude setup-token`");
  }
  return claudeAiOauth.accessToken;
}

/** The Azure key for judging and search, and the credential the selected task session provider needs. */
export async function resolveCredentials(
  sessionModel: SessionModel,
  overrides: CredentialOverrides,
  sources: CredentialSources,
): Promise<{ azureApiKey: string; provider: SessionProvider }> {
  const azureApiKey = await resolveAzureApiKey(overrides.azureApiKey, () => sources.readOpenCodeAzure());
  switch (sessionModel.providerID) {
    case "azure":
      return { azureApiKey, provider: { model: sessionModel, apiKey: azureApiKey } };
    case "claude-agent": {
      const oauthToken = overrides.claudeToken ?? (await claudeCodeToken(sources));
      return { azureApiKey, provider: { model: sessionModel, oauthToken, executable: await sources.claudeCodeExecutable() } };
    }
    default:
      return sessionModel satisfies never;
  }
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

async function unlessMissing(read: Promise<string>, code: string | number): Promise<string | null> {
  try {
    return await read;
  } catch (error) {
    if (typeof error === "object" && error !== null && "code" in error && error.code === code) {
      return null;
    }
    throw error;
  }
}

function claudeCredentialsReader(platform: NodeJS.Platform, env: NodeJS.ProcessEnv, home: string): () => Promise<string | null> {
  switch (platform) {
    case "darwin":
      // `security` exits with 44 when the keychain has no such item.
      return () => unlessMissing(execFileAsync("security", ["find-generic-password", "-s", "Claude Code-credentials", "-w"], { env, encoding: "utf8" }).then(({ stdout }) => stdout), 44);
    case "linux":
      return () => unlessMissing(readFile(join(home, ".claude", ".credentials.json"), "utf8"), "ENOENT");
    default:
      throw new Error(`evals reads Claude Code's sign-in on macOS or Linux; ${platform} is not supported`);
  }
}

export async function readOpenCodeAzure(env: NodeJS.ProcessEnv, signal?: AbortSignal): Promise<string> {
  return (await execFileAsync("opencode", ["auth", "export", "azure"], { env, encoding: "utf8", ...(signal && { signal }) })).stdout;
}

export function hostCredentialSources(env: NodeJS.ProcessEnv, platform: NodeJS.Platform, home: string): CredentialSources {
  return {
    readOpenCodeAzure: () => readOpenCodeAzure(env),
    readClaudeCredentials: claudeCredentialsReader(platform, env, home),
    claudeCodeExecutable,
    now: () => Date.now(),
  };
}
