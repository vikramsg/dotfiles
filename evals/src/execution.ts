/**
 * Execution of one trial: write the variant's planned fixture into a fresh session's workspace, run the task's prompt
 * and capture the outcome the task names. Nothing here knows how the outcome will be judged.
 */
import { captureFiles, runSession } from "./environment.ts";
import type { SessionHost, SessionJob } from "./environment.ts";
import { plannedFile, writeFixture } from "./fixture.ts";
import type { FixturePlan, Git } from "./fixture.ts";
import { fillReplay } from "./messages.ts";
import type { ExecutionHarness, Outcome, OutcomeSpec, Replay, StopCondition, Trial } from "./models.ts";

/**
 * Runs one trial of a task and returns its outcome; a harness or session failure becomes an `error` outcome. A replay
 * is filled from the trial's plan, so its file segments show the variant's files before the agent changes them.
 */
export async function runTrial(
  host: SessionHost,
  git: Git,
  trial: Trial,
  task: {
    prompt: string;
    stopCondition: StopCondition;
    harness: ExecutionHarness;
    outcome: OutcomeSpec;
    bin?: string;
    replay?: Replay;
    scenario?: Readonly<Record<string, string>>;
    simulationErrorPaths?: ReadonlyArray<string>;
    plan: FixturePlan;
    upstream?: SessionJob["upstream"];
    timeoutMs: number;
  },
  signal: AbortSignal,
): Promise<Outcome> {
  try {
    return await runSession(host, jobOf(git, task, signal), async (workspace, session, relay, actions) => {
      const failed = Object.entries(await captureFiles(workspace, task.simulationErrorPaths ?? [])).filter(([, content]) => content !== null);
      if (failed.length > 0) {
        throw new Error(`the simulation failed: the session left ${failed.map(([path]) => path).join(", ")}`);
      }
      const logged = Object.entries(await captureFiles(actions, task.outcome.actionPaths ?? [])).map(([path, content]) => [`actions/${path}`, content] as const);
      const files = await captureFiles(workspace, task.outcome.paths ?? []);
      if (logged.some(([path]) => path in files)) {
        throw new Error("an outcome path is also an action path's name, actions/<path>");
      }
      return { kind: "captured", trialId: trial.id, files: { ...files, ...Object.fromEntries(logged) }, session, ...(relay && { relay }) };
    });
  } catch (error) {
    return { kind: "error", trialId: trial.id, error: error instanceof Error ? error.message : String(error) };
  }
}

function jobOf(git: Git, task: Parameters<typeof runTrial>[3], signal: AbortSignal): SessionJob {
  const { replay } = task;
  return {
    agent: task.harness.agent,
    permissions: task.harness.permissions,
    prompt: task.prompt,
    stopCondition: task.stopCondition,
    ...(task.bin !== undefined && { bin: task.bin }),
    ...(replay && { replay: (workspace: string) => fillReplay(replay, (path) => plannedFile(task.plan, path), workspace) }),
    ...(task.scenario && { scenario: task.scenario }),
    writableWorkspace: true,
    prepare: (workspace) => writeFixture(git, task.plan, workspace),
    ...(task.upstream && { upstream: task.upstream }),
    timeoutMs: task.timeoutMs,
    signal,
  };
}
