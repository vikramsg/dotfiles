/**
 * Execution of one trial: write the variant's planned fixture into a fresh session's workspace, run the task's prompt
 * and capture the outcome the task names. Nothing here knows how the outcome will be judged.
 */
import { captureFiles, runSession } from "./environment.ts";
import type { SessionHost, SessionJob, SessionProvider } from "./environment.ts";
import { writeFixture } from "./fixture.ts";
import type { FixturePlan, Git } from "./fixture.ts";
import type { ExecutionHarness, Outcome, StopCondition, Trial, TrialExecution } from "./models.ts";

const credentialOf = (provider: SessionProvider) => ("apiKey" in provider ? provider.apiKey : provider.oauthToken);

/** The longest part of a simulation error file an error outcome quotes. */
const quotedErrorLength = 2000;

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
        return { kind: "error", trialId: trial.id, error: `a stand-in met a command it does not simulate: ${simulationErrors.join("\n")}`, costUSD: session.costUSD };
      }
      const outcome: Outcome = { kind: "captured", trialId: trial.id, files: await captureFiles(workspace, task.outcome.paths ?? []), session };
      if (JSON.stringify(outcome).includes(credentialOf(host.provider))) {
        return { kind: "error", trialId: trial.id, error: "the outcome holds the session's credential", costUSD: session.costUSD };
      }
      return outcome;
    });
  } catch (error) {
    return { kind: "error", trialId: trial.id, error: error instanceof Error ? error.message : String(error) };
  }
}
