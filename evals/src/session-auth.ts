import type { OpenCode } from "@opencode/sdk";
import { setTimeout as sleep } from "node:timers/promises";
import type { SessionLaunchRequest } from "./models.ts";

export function prepareSessionAuth(launch: SessionLaunchRequest, env: NodeJS.ProcessEnv, temporary: string): void {
  if (launch.kind === "subscription") {
    env.CLAUDE_CODE_OAUTH_TOKEN = launch.token;
    env.OPENCODE_CLAUDE_PATH = launch.executable;
    env.CLAUDE_CODE_TMPDIR = temporary;
    env.CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC = "1";
  }
}

/** A fresh Claude subscription must sign in before OpenCode can list its models. The host bounds the session. */
export async function connectSessionAuth(
  launch: SessionLaunchRequest,
  opencode: Pick<OpenCode.Interface, "credential" | "model">,
  directory: string,
): Promise<void> {
  if (launch.kind !== "subscription") {
    return;
  }
  const { model } = launch;
  await opencode.credential.create({ integrationID: model.providerID, value: { type: "external", methodID: "claude-login" }, activate: true });
  const listed = async () => (await opencode.model.list({ location: { directory } })).data.some((info) => info.providerID === model.providerID && info.id === model.id);
  while (!(await listed())) {
    await sleep(250);
  }
}
