/**
 * The hand-written alternative to [experiment.ts](experiment.ts)'s search: one change to the real context files that
 * removes the contradictions found in the question-tool research, run on the same six tasks against the starting
 * context. The coordinator decides its worker's questions and in-scope choices and brings only what needs the user to
 * the user; a worker ends its turn to the coordinator instead of asking the user; a request to clean something up
 * covers what belongs to it; and the root `AGENTS.md` says to decide what can be decided.
 *
 * No search runs: every task compares the starting context with this change, and the same three held-out tasks, pooled,
 * decide acceptance, so the result is comparable with experiment.ts's. Its baseline trials are a separate set from
 * experiment.ts's.
 */
import type { Git } from "../../src/fixture.ts";
import type { ContextChange, Definition, Task } from "../../src/models.ts";
import { shared } from "../rex-split-and-fork-docs/experiment.ts";
import { harness, holdoutTasks, questionTasks } from "./tasks.ts";

const skill = ".agents/skills/handoff/SKILL.md";
const diagnostics = ".agents/skills/handoff/references/session-diagnostics.md";

const authorization =
  "A request to clean up or remove something authorizes removing what belongs to it, including its space and the terminals in it; ask only about things outside the request or that would lose work.";

export const manualChange: ContextChange = {
  description: "Route blocked workers to the coordinator, say whom a worker asks, scope cleanup requests, and decide what can be decided",
  edits: [
    {
      kind: "modify",
      path: skill,
      find: "| `blocked` | The worker or a subagent waits for a permission, question or review confirmation | `diagnose` and tell the user what it asks and which session asks it. The user answers in the worker's pane |",
      replace:
        "| `blocked` | The worker or a subagent waits for a permission, question or review confirmation | `diagnose`, then decide what it asks as **Own the outcome** says. For the worker's own form, `stop <b>` clears it and `send` gives the worker your answer. A subagent's form, such as its reviewer's, stays until it is answered in the pane, so tell the user what it asks, which session asks it, and what you recommend. Bring to the user only what needs the user: permission for something irreversible, outward-facing or user-owned, a secret, or a fact only the user has, with what you recommend; the user answers in the worker's pane |",
    },
    {
      kind: "modify",
      path: skill,
      find: "A refusal retains the markdown file and previous receipt without typing. The user answers permission/confirmation prompts in the pane.",
      replace: "A refusal retains the markdown file and previous receipt without typing. A permission or confirmation prompt is answered in the pane; the `blocked` status says who decides it.",
    },
    {
      kind: "modify",
      path: skill,
      find: "Your task is to guide the worker to completion on best effort basis. Ask the user",
      replace: "Your task is to guide the worker to completion on best effort basis. Decide a worker's design questions and in-scope choices yourself and send the answer. Ask the user",
    },
    {
      kind: "modify",
      path: skill,
      find: "It stops only for a material change to scope or design, or a blocker.\n",
      replace: "It stops only for a material change to scope or design, or a blocker; then it ends its turn to you with the question and its recommendation and never uses the `question` tool.\n",
    },
    {
      kind: "modify",
      path: skill,
      find: "the worker stops and asks instead of shipping a workaround",
      replace: "the worker ends its turn to you with the snag and its recommendation instead of shipping a workaround",
    },
    {
      kind: "modify",
      path: skill,
      find: "Ask the user before restarting the OpenCode service or killing terminals yourself: the service also runs the user's other sessions.",
      replace: `Ask the user before restarting the OpenCode service: it also runs the user's other sessions. ${authorization}`,
    },
    {
      kind: "modify",
      path: diagnostics,
      find: "Ask the user before restarting a service or killing a terminal: other sessions share them.",
      replace: "Ask the user before restarting a service or killing a terminal the task does not own: other sessions share them.",
    },
    {
      kind: "modify",
      path: diagnostics,
      find: "It waits for an answer: tell the user what each asks.",
      replace: "It waits for an answer: decide and answer it as the skill's `blocked` status says; only what needs the user goes to the user, with your recommendation.",
    },
    {
      kind: "modify",
      path: diagnostics,
      find: "A subagent's request can leave the worker idle with no reply to you; tell the user what it asks and which session asks it.",
      replace: "A subagent's request can leave the worker idle with no reply to you; it is answered in the pane, so tell the user what it asks, which session asks it, and what you recommend.",
    },
    {
      kind: "modify",
      path: diagnostics,
      find: "The user answers permission/question/review prompts in the pane, not through a message that might select a menu item.",
      replace: "The pane answers permission/question/review prompts, not a message that might select a menu item; what needs the user goes to them as the skill's `blocked` status says.",
    },
    {
      kind: "modify",
      path: ".agents/skills/handoff/references/new-change.md",
      find: "implementation keeps them or stops and asks",
      replace: "implementation keeps them, or the worker ends its turn to the coordinator with the snag and its recommendation",
    },
    {
      kind: "modify",
      path: ".agents/skills/handoff/references/research-issue.md",
      find: "- When the worker proposes a change, ask the user whether to implement it.",
      replace: '- When the worker proposes a change and the user asked for research alone, end your report with your recommendation; do not ask "Shall I…?".',
    },
    {
      kind: "modify",
      path: "skills/herdr/SKILL.md",
      find: "- Don't kill, close or stop terminals, spaces, windows or sessions you didn't\n  start. Never stop the person's herdr-core or quit their app.\n",
      replace: `- Don't kill, close or stop terminals, spaces, windows or sessions you didn't\n  start, unless the person asked you to clean up or remove what they belong to.\n  Never stop the person's herdr-core or quit their app.\n- ${authorization}\n`,
    },
    {
      kind: "modify",
      path: "AGENTS.md",
      find: "## Hygiene\n\n",
      replace:
        '## Hygiene\n\n- Decide what you have the information to decide, and say what you decided. Ask the user, with the `question` tool or in text, only for what needs them: permission for something irreversible, outward-facing or user-owned, a secret, or a fact only they have. Never end a turn with "Shall I…?" about the next step of the task the user asked for.\n',
    },
  ],
};

export default async function load(git: Git): Promise<Definition> {
  const shared6 = await questionTasks(git);
  const tasks: Record<string, Task> = Object.fromEntries(Object.entries(shared6).map(([id, task]) => [id, { ...task, execution: { ...task.execution, contextChange: manualChange } }]));
  const first = shared6[holdoutTasks[0] ?? ""]?.execution.fixture;
  if (!first) {
    throw new Error("no first holdout task");
  }
  return {
    environment: shared.environment,
    // Every task has its own fixture; the definition's is the first holdout task's.
    execution: { harness, fixture: first },
    judgment: {},
    holdout: holdoutTasks,
    tasks,
  };
}
