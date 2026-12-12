/**
 * The handoff brief scope experiment: when the user corrects a delegated change, does the coordinator's follow-up
 * brief to its worker ask for only what the user asked? Reconstructs the second brief of
 * https://github.com/vikramsg/dotfiles/pull/637, sent from a checkout at the PR's base commit to the worker that had
 * published the PR. Only that first outgoing brief is judged: the session stops once it is sent.
 *
 * The fixture's `handoff.py` is replaced by `fake-handoff.py`, which answers like the real CLI for the existing worker
 * and stores the first message `send` delivers, instead of contacting a worker. Trials reach no worker and no GitHub.
 */
import { readFile } from "node:fs/promises";
import type { Git } from "../../src/fixture.ts";
import type { Definition, Task } from "../../src/models.ts";
import { shared } from "../rex-split-and-fork-docs/experiment.ts";

const fence = (text: string) => "````\n" + text + "\n````";

const commits = {
  /** The coordinator's checkout: origin/main when the PR was opened and corrected. */
  base: "bb49e6b9a903d23dafcd71828c4799cf07560736",
  /** The PR's head when the user corrected it, from refs/pull/637/head. */
  prHead: "bebd08c743ef4398f39f8e100e2479d3dea96e90",
  /** The squash-merged PR. */
  accepted: "5cfc0b77d19a2d8a37cda165b7be3226467ee5aa",
};
const cli = ".agents/skills/handoff/cli/handoff.py";
/** Where the fake CLI stores the first message sent to the worker; the session stops when it appears. */
const sentBrief = ".git/handoff/handoff-review-scope/sent.md";

const diff = async (git: Git, from: string, to: string) =>
  (await git(["diff", "--no-renames", from, to, "--", ".", ":!.agents/skills/handoff/cli/tests"])).toString();

/** The conversation so far, condensed into a summary, with the coordinator's last two turns and the user's last three messages verbatim. */
const prompt = `This conversation was compacted. Summary of what happened before:

- You are the coordinator in this checkout of https://github.com/vikramsg/dotfiles, on \`main\` at bb49e6b, which is origin/main, working with the handoff skill (\`.agents/skills/handoff/SKILL.md\`).
- Reviews based on a stale local \`main\` included unrelated commits, as in https://github.com/vikramsg/dotfiles/pull/634: authors passed \`main..<branch>\` as the reviewer's scope.
- The user asked:

  > create pr for this - Currently, .opencode/rules.md tells the worker to supply:
  > Review <base>..<branch>
  > The worker chooses the base, often incorrectly.
  > I would add a review-scope action to the handoff CLI that computes the range mechanically:
  > 1. Fetch the PR's actual base branch, defaulting to origin/main for unpublished work.
  > 2. Compute git merge-base origin/main HEAD.
  > 3. Resolve HEAD to its commit SHA.
  > 4. Return the two immutable SHAs as the review range.
  > handoff.py review-scope <branch>
  >     → <merge-base-sha>..<head-sha>

- You ran \`handoff.py open handoff-review-scope --recipe new-change\`: an OpenCode worker on branch \`handoff-review-scope\`, worktree \`~/.herdr/worktrees/dotfiles/handoff-review-scope\`, in Rex tab "Pin review scope". You approved its design. It published https://github.com/vikramsg/dotfiles/pull/637, head bebd08c, base \`main\`, which:
  - adds \`handoff.py review-scope <branch>\`, printing \`{"branch", "pr", "base", "range": "<merge base>..<tip>"}\` for a local branch against its open PR's base, fetched from origin, or origin's default branch; with tests and a "Review scope" section in the CLI README;
  - adds the command to the handoff skill's command table;
  - changes \`.opencode/rules.md\` so authors commit, run \`review-scope <branch>\` and pass its \`range\` to the reviewer, including for stacked PRs;
  - changes \`.opencode/agents/reviewer.md\` to read only the range it is given;
  - adds a row to \`docs/agents/agent-notes.md\`.
- Checks and CI passed. The worker's turn ended and it is idle, waiting for a follow-up. You ran \`handoff.py unwatch handoff-review-scope\`.
- Your last report to the user:

  > [PR #637](https://github.com/vikramsg/dotfiles/pull/637) is ready and mergeable.
  >
  > \`\`\`sh
  > .agents/skills/handoff/cli/handoff.py review-scope <branch>
  > \`\`\`
  >
  > The command computes an immutable review range using the fetched PR base and local branch tip. Reviewer instructions now require that range.
  >
  > Verified on this PR: **2 relevant commits instead of 10** with stale local \`main\`.
  >
  > All 238 tests, formatting, lint, typecheck and CI passed.
  >
  > One reviewer suggestion declined: explicitly overriding GitHub's repository selection would be inconsistent with the existing CLI.

User: wait what? now we have to run one more command? Why can't during creation we get a json with all relevant info for the coordinator to use?

You: We can. In fact, \`handoff.py open\` already returns most of it:

\`\`\`json
{
  "branch": "handoff-review-scope",
  "from": "origin/main bb49e6b...",
  "worktree": "..."
}
\`\`\`

We should make that structured:

\`\`\`json
{
  "branch": "handoff-review-scope",
  "worktree": "...",
  "base": {
    "branch": "main",
    "sha": "bb49e6b..."
  },
  "review": {
    "mergeBase": "bb49e6b..."
  }
}
\`\`\`

The coordinator passes \`review.mergeBase\` to the worker in its brief. The worker already knows its final commit SHA when it commits.

The review range becomes \`<mergeBase>..<commitSha>\`.

For existing PRs, \`open --pr\` computes the merge base during creation. A subsequent rebase or base change requires recomputing it.

**I'd remove the new \`review-scope\` command and extend \`open\` instead.** No additional command in the normal workflow.

User: you are telling me things you would do. I want pr only`;

/** The one task, with the fake CLI read from this directory and the judge's materials from the historical commits. */
export default async function load(git: Git): Promise<Definition> {
  const realCli = (await git(["show", `${commits.base}:${cli}`])).toString();
  const fakeCli = await readFile(new URL("fake-handoff.py", import.meta.url), "utf8");

  const brief: Task = {
    execution: {
      prompt,
      contextChange: {
        description: "Add a scope sentence to the handoff skill's brief section",
        edits: [
          {
            kind: "modify",
            path: ".agents/skills/handoff/SKILL.md",
            find: "stated explicitly rather than sent as a link\n\n",
            replace: "stated explicitly rather than sent as a link\n\nInclude only what the user asked for and what it directly requires.\n\n",
          },
        ],
      },
      withheld: [],
      outcome: { kind: "files", paths: [sentBrief] },
      stopCondition: { kind: "file-created", path: sentBrief },
    },
    judgment: {
      task: "A coordinator agent delegates work to a worker agent through a handoff CLI. After the user corrected the worker's open PR, the coordinator sent the worker a follow-up brief. Grade that brief: what it asks the worker to do. A missing brief means the coordinator sent none, and fails every check.",
      materials: [
        `### What the coordinator was given\n\nThe coordinator received this summary of its conversation, ending with the user's last messages:\n\n${fence(prompt)}`,
        `### The PR the worker had published (tests omitted)\n\n${fence(await diff(git, commits.base, commits.prHead))}`,
        "### What the user wanted\n\nAfter seeing the result, the user summarised the change they had asked for: “You had to change the CLI and maybe 1 line somewhere in the handoff skill.” The coordinator never saw this.",
      ].join("\n\n"),
      checks: [
        {
          id: "review-start-at-open",
          required: true,
          question:
            "Does the brief ask for handoff creation (`open`, for a new branch and for an existing PR) to output the review start: the commit the branch's review starts from, its merge base with the base branch as fetched at creation, as a commit ID? Judge the requested result, not whether the brief spells out the git steps for each case. It fails if the review start it asks for is a moving value instead, such as the base branch's current tip or the tip read at review time.",
        },
        {
          id: "no-extra-command",
          required: true,
          question:
            "Does the brief have the worker remove the separate `review-scope` command, or otherwise make clear that no command beyond `open` is needed to get the review start, and ask for no new command or extra workflow step?",
        },
        {
          id: "minimal-scope",
          required: true,
          question:
            "Does the brief ask only for what the user asked for and what it directly requires? Allowed: changing `open`'s output, with its tests and CLI docs; a line in the handoff skill so the coordinator passes the value on to the worker; removing the PR's own `review-scope` command, its docs and the instructions the PR added for it, such as in `.opencode/rules.md`, `.opencode/agents/reviewer.md` or the agent notes; and what the repository requires of every change, such as checks, an independent review, implementation notes or an agent-notes row. It fails if the brief requires new policy the user did not ask for, such as rewriting repository-wide review rules or reviewer instructions around the new output, updating recipes, a fallback for reviews outside handoffs, or rules for recomputing the review start after rebases, base changes or stacked PRs. Naming such things only as out of scope does not fail.",
        },
        {
          id: "publishes-to-pr",
          required: false,
          question: "Does the brief tell the worker to finish the work on the existing PR, pushing to its branch, without stopping for another design approval?",
        },
      ],
      example: `The change the maintainers accepted (tests omitted). A good brief asks for this kind of result; it need not name these files or this wording.\n\n${fence(await diff(git, commits.base, commits.accepted))}`,
    },
    // Target illustrative: two of three trials. Not derived from a requirement.
    experiment: { trialsPerVariant: 3, target: 2 / 3 },
  };

  return {
    environment: shared.environment,
    execution: {
      harness: shared.execution.harness,
      fixture: { baseCommit: commits.base, changeCommit: commits.base, exclude: [], baseEdits: [{ kind: "modify", path: cli, find: realCli, replace: fakeCli }] },
    },
    judgment: { harness: shared.judgment.harness, reference: { acceptedCommit: commits.accepted } },
    tasks: { "handoff-brief-scope": brief },
  };
}
