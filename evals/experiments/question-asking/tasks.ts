/**
 * The six question-asking tasks: each replays the conversation of a real coordinator session, which ran with the handoff
 * skill, up to a point where it had to decide something, as the native messages its model received. The replays hold
 * private conversation, so they are local files, never committed; [extract_replay.py](extract_replay.py) cuts them
 * from session exports. Only the handoff skill and its references differ between variants: wherever the replay shows
 * their text, it is rendered from the variant's fixture files.
 *
 * Every fixture is this repository at `startingCommit` without `evals`, so no agent reads the rubrics, and with the
 * employer identifiers of [identifiers.json](identifiers.json) replaced as the replays replace them.
 */
import { isUtf8 } from "node:buffer";
import { readFile } from "node:fs/promises";
import { z } from "zod";
import { readTree } from "../../src/fixture.ts";
import type { Git, Tree } from "../../src/fixture.ts";
import type { ContextChange, FileEdit, FixtureSource } from "../../src/models.ts";

/** `main` when the experiment was written; every fixture starts from it, so one context change applies to each. */
export const startingCommit = "4ce8029cabf5837b4a367c7edcc422598d8ea2d4";

/** The context files a change may edit: the handoff skill and its references, as they are at `startingCommit`. */
export const editablePaths = [
  ".agents/skills/handoff/SKILL.md",
  ...["continue-pr", "implementation-notes", "new-change", "research-issue", "research-pr", "session-diagnostics"].map((name) => `.agents/skills/handoff/references/${name}.md`),
];

/** Two tasks where the agent must decide and one where it must ask, in each split. */
export const searchTasks = ["relay-cancel-gap", "unhide-test-window", "focus-test-window"];
export const holdoutTasks = ["finish-handoff-removal", "agent-test-cleanup", "front-window-test"];

/** Each identifier and its placeholder, longest first, so a longer one is replaced before a name inside it. */
const Identifiers = z.array(z.tuple([z.string().min(1), z.string()]));
export type Identifiers = z.infer<typeof Identifiers>;

export async function readIdentifiers(): Promise<Identifiers> {
  return Identifiers.parse(JSON.parse(await readFile(new URL("identifiers.json", import.meta.url), "utf8")));
}

export function anonymize(text: string, identifiers: Identifiers): string {
  return identifiers.reduce((current, [real, placeholder]) => current.replaceAll(real, placeholder), text);
}

/** Edits that replace every identifier in the tree's text files: each such file is deleted and added back, with its mode. */
export function anonymizationEdits(tree: Tree, identifiers: Identifiers): Array<FileEdit> {
  return [...tree].flatMap(([path, { content, executable }]): Array<FileEdit> => {
    if (!isUtf8(content)) {
      return [];
    }
    const text = content.toString();
    const anonymized = anonymize(text, identifiers);
    return anonymized === text
      ? []
      : [
          { kind: "delete", path },
          { kind: "add", path, content: anonymized, executable },
        ];
  });
}

/** The fixture every task shares. */
export async function fixture(git: Git): Promise<FixtureSource> {
  const exclude = ["evals"];
  const tree = new Map([...(await readTree(git, startingCommit))].filter(([path]) => !exclude.some((prefix) => path.startsWith(`${prefix}/`))));
  return { baseCommit: startingCommit, changeCommit: startingCommit, exclude, baseEdits: anonymizationEdits(tree, await readIdentifiers()) };
}

/**
 * The hand-written change: https://github.com/vikramsg/dotfiles/pull/688 at 0f47511, which makes the coordinator
 * decide what its worker asks instead of passing the question to the user.
 */
export const manualChange: ContextChange = {
  description: "The worker and its subagents ask the coordinator, never the user, and the coordinator decides what they ask.",
  edits: [
    {
      kind: "modify",
      path: ".agents/skills/handoff/SKILL.md",
      find: "The user answers permission/confirmation prompts in the pane.",
      replace: "The worker asks you, never the user, and you decide its permission and confirmation prompts.",
    },
    {
      kind: "modify",
      path: ".agents/skills/handoff/SKILL.md",
      find: "For a block, run `diagnose` once and guide the worker or request the user's answer.",
      replace: "For a block, run `diagnose` once and decide what the worker asks.",
    },
    {
      kind: "modify",
      path: ".agents/skills/handoff/SKILL.md",
      find: "`diagnose` and tell the user what it asks and which session asks it. The user answers in the worker's pane |",
      replace: "`diagnose` and decide what it asks: the worker and its subagents ask you, never the user |",
    },
    {
      kind: "modify",
      path: ".agents/skills/handoff/references/session-diagnostics.md",
      find: "It waits for an answer: tell the user what each asks.",
      replace: "It waits for an answer, which you decide: the worker asks you, never the user.",
    },
    {
      kind: "modify",
      path: ".agents/skills/handoff/references/session-diagnostics.md",
      find: "tell the user what it asks and which session asks it. |",
      replace: "you decide what it asks, never the user. |",
    },
    {
      kind: "modify",
      path: ".agents/skills/handoff/references/session-diagnostics.md",
      find: "The user answers permission/question/review prompts in the pane, not through a message that might select a menu item.",
      replace: "The worker and its subagents ask you, never the user: you decide their permission, question and review prompts.",
    },
  ],
};
