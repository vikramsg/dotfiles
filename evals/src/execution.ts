/**
 * Execution of one trial: write the variant's planned fixture into a fresh session's workspace, run the task's prompt
 * and capture the outcome the task names. Nothing here knows how the outcome will be judged.
 */
import { captureFiles, runSession } from "./environment.ts";
import type { SessionHost, SessionJob } from "./environment.ts";
import { writeFixture } from "./fixture.ts";
import type { FixturePlan, Git } from "./fixture.ts";
import type { ExecutionHarness, Outcome, OutcomeSpec, StopCondition, Trial } from "./models.ts";

/** Runs one trial of a task and returns its outcome; a harness or session failure becomes an `error` outcome. */
export async function runTrial(
  host: SessionHost,
  git: Git,
  trial: Trial,
  task: { prompt: string; stopCondition: StopCondition; harness: ExecutionHarness; outcome: OutcomeSpec; bin?: string; plan: FixturePlan; upstream?: SessionJob["upstream"]; timeoutMs: number },
  signal: AbortSignal,
): Promise<Outcome> {
  const job: SessionJob = {
    agent: task.harness.agent,
    permissions: task.harness.permissions,
    prompt: task.prompt,
    stopCondition: task.stopCondition,
    ...(task.bin !== undefined && { bin: task.bin }),
    writableWorkspace: true,
    prepare: (workspace) => writeFixture(git, task.plan, workspace),
    ...(task.upstream && { upstream: task.upstream }),
    timeoutMs: task.timeoutMs,
    signal,
  };
  try {
    return await runSession(host, job, async (workspace, session) => ({
      kind: "captured",
      trialId: trial.id,
      files: await captureFiles(workspace, task.outcome.paths ?? []),
      session,
    }));
  } catch (error) {
    return { kind: "error", trialId: trial.id, error: error instanceof Error ? error.message : String(error) };
  }
}
