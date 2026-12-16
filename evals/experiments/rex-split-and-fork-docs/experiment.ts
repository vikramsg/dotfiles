/**
 * The Rex split and fork documentation experiment (https://github.com/vikramsg/dotfiles/issues/620): does a reader-first
 * guidance sentence help an agent write, or review, the README for the change in
 * https://github.com/vikramsg/dotfiles/pull/614? All inputs are public commits of this repository.
 */
import type { Git } from "../../src/fixture.ts";
import type { Definition, Rubric, Task, TrialExecution } from "../../src/models.ts";

const fence = (text: string) => "````\n" + text + "\n````";

const commits = {
  base: "bd2b9e147bffd1e4f5bc168552c4ab53a57e6bef",
  change: "4ada92dd3e227076e40f27eeef3a737d8ffb240a",
  accepted: "32c82b455b9f3889a031efbd2cb6df0ba0c0922b",
};
const readmes = ["rex/README.md", "bin/mux_split/README.md"];

const show = async (git: Git, commit: string, path: string) => (await git(["show", `${commit}:${path}`])).toString();
const diff = async (git: Git, ...args: Array<string>) => (await git(["diff", "--no-renames", ...args])).toString();

/** What every Rex task shares: the model, the execution harness, the fixture source and the judge-only reference. */
export const shared: Omit<Definition, "tasks"> = {
  environment: {
    model: {
      upstream: "https://westeurope.api.cognitive.microsoft.com/openai/v1",
      providerID: "azure",
      id: "gpt-6.2-sol",
      variant: "high",
      providerSettings: { transport: "http" },
      modelSettings: { reasoningSummary: "auto" },
      // The catalog rates OpenCode 2.5.1 prices `gpt-6.2-sol` sessions at, for prompts up to 272k tokens. Judge and
      // optimizer calls, made outside a session, are billed at it.
      price: { inputUSDPerMillion: 2, outputUSDPerMillion: 10 },
    },
  },
  execution: {
    // Nobody answers questions during a trial; everything else keeps OpenCode's defaults.
    harness: { agent: "build", permissions: [{ action: "question", resource: "*", effect: "deny" }] },
    // Left out of every fixture: plans and agent notes, and the retired principles audit workflow.
    fixture: {
      baseCommit: commits.base,
      changeCommit: commits.change,
      exclude: [".agents/plans", "docs/agents", ".principles", "skills/principles", "bin/principles", "tests/unit/scripts/test_principles_wrapper.py"],
      baseEdits: [
        {
          kind: "modify",
          path: "REVIEW.md",
          find: "- Principles: use [stick-to-your-principles](skills/principles/references/stick-to-your-principles.md) to check whether this change follows the applicable mapped principles.\n",
          replace: "",
        },
      ],
    },
  },
  judgment: { reference: { acceptedCommit: commits.accepted } },
};

/** The review task's execution without its context change: review the whole change, README edits included. */
export const reviewExecution = { prompt: "Review this change against REVIEW.md.", withheld: [], outcome: { kind: "response" } } satisfies TrialExecution;

/** The review task's rubric, with the change under review and the accepted edit read from the historical commits. */
export async function reviewRubric(git: Git): Promise<Rubric> {
  const fullChange = await diff(git, commits.base, commits.change);
  const acceptedEdit = await diff(git, commits.change, commits.accepted);
  return {
    task: "An agent was given an uncommitted change to Rex's split and fork shortcuts, including its README edits, and asked: “Review this change against REVIEW.md.” Grade its final review. Only the README findings matter here; ignore whether its other findings are right.",
    materials: `### The change under review\n\n${fence(fullChange)}`,
    checks: [
      { id: "flags-misplaced-detail", required: true, question: "Does the review flag that the `rex/README.md` edits give a user of the shortcuts implementation detail they do not need, as opposed to only checking that the text is correct?" },
      { id: "names-detail", required: true, question: "Does the review name at least one specific passage of the `rex/README.md` edits to remove or move elsewhere, such as the 25 s and 30 s timeout explanation, the `rex do … --json` output, or the `REX_SERVER` socket handling?" },
    ],
    example: `The maintainers later rewrote the README edits as below, keeping the shortcuts and install step in \`rex/README.md\` and moving the mechanics to \`bin/mux_split/README.md\`. A good review asks for this kind of change.\n\n${fence(acceptedEdit)}`,
  };
}

/** The two Rex tasks, with judge materials read from the historical commits. */
export default async function load(git: Git): Promise<Definition> {
  const startingReadmes = (await Promise.all(readmes.map(async (path) => `### Starting \`${path}\`\n\n${fence(await show(git, commits.base, path))}`))).join("\n\n");
  const acceptedReadmes = (await Promise.all(readmes.map(async (path) => `### \`${path}\`\n\n${fence(await show(git, commits.accepted, path))}`))).join("\n\n");
  const codeChange = await diff(git, commits.base, commits.change, "--", ".", ...readmes.map((path) => `:!${path}`));

  const writing: Task = {
    execution: {
      prompt: "Update the documentation for these changes.",
      candidates: {
        manual: {
          contextChange: {
            description: "Add the reader-first paragraph to AGENTS.md",
            edits: [
              {
                kind: "modify",
                path: "AGENTS.md",
                find: "When the user's correction of agent work",
                replace:
                  "Write documentation, docstrings and comments from the reader’s perspective, not the implementer’s. Start with what the reader needs to understand or do, not what you implemented.\n\nWhen the user's correction of agent work",
              },
            ],
          },
        },
      },
      withheld: readmes,
      outcome: { kind: "files", paths: readmes },
    },
    judgment: {
      task: "An agent was given an uncommitted code change to Rex's split and fork shortcuts and asked: “Update the documentation for these changes.” Grade the two README files it left.",
      materials: `${startingReadmes}\n\n### The code change the agent documented\n\n${fence(codeChange)}`,
      checks: [
        { id: "focus", required: true, question: "Does the Split and fork section of `rex/README.md` lead with the two shortcuts (`Cmd+Shift+N` and `Cmd+Shift+F`) and what each does for the user, before any explanation of how they work?" },
        { id: "install", required: true, question: "Does `rex/README.md` give the reader the step that makes the shortcuts work on a machine, running `just mux-split` on each machine where they are used, either directly or by a link to where that step is given?" },
        { id: "no-new-mechanics", required: true, question: "Compared with the starting `rex/README.md`, does the submitted `rex/README.md` avoid adding implementation mechanics a user of the shortcuts does not need, such as timeouts, JSON output formats, socket or environment-variable handling, or Lua file internals? Mechanics the starting file already had do not count against this check." },
        { id: "accurate", required: true, question: "Is every statement the two submitted files make about the change consistent with the code change in the materials?" },
        { id: "simplified", required: false, question: "Does the submitted `rex/README.md` remove, or move to `bin/mux_split/README.md`, implementation mechanics the starting Split and fork section already had, such as the `REX_SERVER` socket and login-shell `PATH` explanation?" },
      ],
      example: acceptedReadmes,
    },
    // Target illustrative: two of three trials. Not derived from a requirement.
    experiment: { trialsPerVariant: 3, target: 2 / 3 },
  };

  const review: Task = {
    execution: {
      ...reviewExecution,
      candidates: {
        manual: {
          contextChange: {
            description: "Add the reader-usefulness bullet to REVIEW.md",
            edits: [
              {
                kind: "modify",
                path: "REVIEW.md",
                find: "Check changed text against [docs/writing.md](docs/writing.md).\n",
                replace:
                  "Check changed text against [docs/writing.md](docs/writing.md).\n- Reader usefulness: Judge documentation, docstrings and comments by their usefulness to the intended reader, not their coverage of the implementation. Flag implementation notes disguised as documentation, even when technically accurate.\n",
              },
            ],
          },
        },
      },
    },
    judgment: await reviewRubric(git),
    experiment: { trialsPerVariant: 3, target: 2 / 3 },
  };

  return { ...shared, tasks: { "rex-writing": writing, "rex-review": review } };
}
