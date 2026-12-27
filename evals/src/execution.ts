/**
 * Execution of one trial: write the variant's planned fixture into a fresh session's workspace, run the task's prompt
 * and capture the outcome the task names. Nothing here knows how the outcome will be judged.
 */
import { captureFiles, runSession } from "./environment.ts";
import type { SessionHost, SessionJob } from "./environment.ts";
import { writeFixture } from "./fixture.ts";
import type { FixturePlan, Git } from "./fixture.ts";
import type { ExecutionHarness, Outcome, SessionReport, StopCondition, Trial, TrialExecution } from "./models.ts";

type CaptureSpec = Pick<TrialExecution, "outcome" | "simulationErrorPaths">;

async function captureOutcome(
  trial: Trial, task: CaptureSpec, workspace: string, session: SessionReport, containsCredential: SessionHost["launch"]["containsCredential"],
): Promise<Outcome> {
  const credentialError: Outcome = { kind: "error", trialId: trial.id, error: "the outcome holds the session's credential", costUSD: session.costUSD };
  const simulationErrors = Object.entries(await captureFiles(workspace, task.simulationErrorPaths ?? [])).flatMap(([path, content]) => (content === null ? [] : [{ path, content }]));
  if (simulationErrors.length > 0) {
    // Check the whole file before shortening the quote.
    if (containsCredential(simulationErrors)) {
      return credentialError;
    }
    const quoted = simulationErrors.map(({ path, content }) => `${path}: ${content.slice(0, 2000)}`);
    return { kind: "error", trialId: trial.id, error: `a stand-in met a command it does not simulate: ${quoted.join("\n")}`, costUSD: session.costUSD };
  }
  const outcome: Outcome = { kind: "captured", trialId: trial.id, files: await captureFiles(workspace, task.outcome.paths ?? []), session };
  return containsCredential(outcome) || containsCredential(JSON.stringify(outcome)) ? credentialError : outcome;
}

/**
 * Runs one trial of a task and returns its outcome. A harness or session failure becomes an `error` outcome, and so
 * does a session after which a simulation error file exists, because its stand-ins met a command they do not
 * simulate, or whose outcome holds the session's credential, which must reach neither the judge nor the run's files.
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
    ...(task.bin !== undefined && { bin: task.bin }),
    prepare: (workspace) => writeFixture(git, task.plan, workspace),
    ...(task.upstream && { upstream: task.upstream }),
    timeoutMs: task.timeoutMs,
    signal,
  };
  try {
    return await runSession(host, job, (workspace, session) =>
      captureOutcome(trial, task, workspace, session, (value) => host.launch.containsCredential(value)),
    );
  } catch (error) {
    // The runner's stderr and the start of a report that is not JSON reach the message, and either can hold the credential.
    const message = error instanceof Error ? error.message : String(error);
    return { kind: "error", trialId: trial.id, error: host.launch.containsCredential(message) ? "the session's error holds the session's credential" : message };
  }
}
