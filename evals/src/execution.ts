/**
 * Execution of one trial: write the variant's planned fixture into a fresh session's workspace, run the task's prompt
 * and capture the outcome the task names. Nothing here knows how the outcome will be judged.
 */
import { captureFiles, runSession } from "./environment.ts";
import type { SessionHost, SessionJob } from "./environment.ts";
import { writeFixture } from "./fixture.ts";
import type { FixturePlan, Git } from "./fixture.ts";
import type { ExecutionHarness, Outcome, StopCondition, Trial, TrialExecution } from "./models.ts";

/** The longest part of a simulation error file an error outcome quotes. */
const quotedErrorLength = 2000;

/**
 * Runs one trial of a task and returns its outcome. A harness or session failure becomes an `error` outcome, and so
 * does a session after which a simulation error file exists: its stand-ins met a command they do not simulate.
 */
export async function runTrial(
  host: SessionHost,
  git: Git,
  trial: Trial,
  task: Pick<TrialExecution, "prompt" | "outcome" | "seed" | "bin" | "simulationErrorPaths"> & {
    stopCondition: StopCondition;
    harness: ExecutionHarness;
    plan: FixturePlan;
    upstream?: SessionJob["upstream"];
    timeoutMs: number;
  },
  signal: AbortSignal,
): Promise<Outcome> {
  const job: SessionJob = {
    agent: task.harness.agent,
    permissions: task.harness.permissions,
    seed: task.seed ?? [],
    prompt: task.prompt,
    stopCondition: task.stopCondition,
    writableWorkspace: true,
    ...(task.bin !== undefined && { bin: task.bin }),
    prepare: (workspace) => writeFixture(git, task.plan, workspace),
    ...(task.upstream && { upstream: task.upstream }),
    timeoutMs: task.timeoutMs,
    signal,
  };
  try {
    return await runSession(host, job, async (workspace, session): Promise<Outcome> => {
      const simulationErrors = Object.entries(await captureFiles(workspace, task.simulationErrorPaths ?? [])).flatMap(([path, content]) => (content === null ? [] : [`${path}: ${content.slice(0, quotedErrorLength)}`]));
      if (simulationErrors.length > 0) {
        return { kind: "error", trialId: trial.id, error: `a stand-in met a command it does not simulate: ${simulationErrors.join("\n")}` };
      }
      return { kind: "captured", trialId: trial.id, files: await captureFiles(workspace, task.outcome.paths ?? []), session };
    });
  } catch (error) {
    return { kind: "error", trialId: trial.id, error: error instanceof Error ? error.message : String(error) };
  }
}
