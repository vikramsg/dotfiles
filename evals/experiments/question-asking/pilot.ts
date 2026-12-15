/**
 * A baseline-only pilot of the question-asking experiment, to find what the stand-ins cannot answer before a paid run:
 *
 *   node src/cli.ts experiments/question-asking/pilot.ts --budget-usd <n> --only <task id> --trials 1
 *
 * The full definition cannot run one task, since a definition with a search runs whole, and its `--trials` would
 * still run every arm and the search. The pilot has no search or holdout, gives every task one candidate, and its
 * baseline check always stops the run, so only the selected task's baseline trials run and are judged. It loads the
 * whole definition first, so every task's replay and scenario must be in `.agents/evals/question-asking/`, not only the
 * selected task's.
 */
import type { Git } from "../../src/fixture.ts";
import type { Definition } from "../../src/models.ts";
import load from "./experiment.ts";
import { manualChange } from "./tasks.ts";

export function pilotOf(definition: Definition): Definition {
  const { search: _search, holdout: _holdout, ...rest } = definition;
  return {
    ...rest,
    tasks: Object.fromEntries(
      Object.entries(definition.tasks).map(([id, task]) => [id, { ...task, execution: { ...task.execution, candidates: { manual: { contextChange: manualChange } } } }]),
    ),
    checkBaseline: () => "pilot: baseline trials only",
  };
}

export default async function pilot(git: Git): Promise<Definition> {
  return pilotOf(await load(git));
}
