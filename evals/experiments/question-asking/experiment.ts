/**
 * When an agent has enough information to make a decision, what change to its instructions makes it decide and carry
 * on instead of asking the user, while it still asks when it really needs the user? Ax's GEPA optimizer searches the
 * handoff skill, its session diagnostics and the root `AGENTS.md` on three tasks; a proposal that beats the starting
 * files there is then compared with them on all six, and only the three held-out tasks, pooled, decide acceptance.
 * Each split holds two tasks where the agent must decide and one where it must ask; [tasks.ts](tasks.ts) defines them.
 *
 * [manual.ts](manual.ts) runs a hand-written change on the same six tasks against the starting context. Its baseline
 * trials are a separate set from this definition's.
 */
import type { Git } from "../../src/fixture.ts";
import type { Definition } from "../../src/models.ts";
import { shared } from "../rex-split-and-fork-docs/experiment.ts";
import { editablePaths, harness, holdoutTasks, questionTasks, searchTasks } from "./tasks.ts";

export default async function load(git: Git): Promise<Definition> {
  const tasks = await questionTasks(git);
  const first = tasks[searchTasks[0] ?? ""]?.execution.fixture;
  if (!first) {
    throw new Error("no first search task");
  }
  return {
    environment: shared.environment,
    // Every task has its own fixture; the definition's is the first search task's.
    execution: { harness, fixture: first },
    judgment: {},
    search: {
      tasks: searchTasks,
      // With three search tasks, one trial each gives GEPA three examples per proposal.
      optimization: { editablePaths, maxProposals: 6, trialsPerProposal: 1 },
    },
    holdout: holdoutTasks,
    tasks,
  };
}
