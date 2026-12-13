/**
 * Can a reviewer distinguish violations of actual requirements from violations of requirements it has inferred without
 * sufficient evidence? This definition searches, with Ax's GEPA optimizer, for a change to `REVIEW.md`,
 * `docs/anti-patterns.md` or `rex/AGENTS.md` that makes a reviewer of the historical Rex split and fork change
 * (https://github.com/vikramsg/dotfiles/pull/614, just before its correction) report the genuine test defect without
 * calling a documented behaviour a defect. The selected change then runs in a fresh blind comparison with the starting
 * files. [leaf.ts](leaf.ts) runs the same frozen change on a held-out review the search never sees.
 *
 * Both definitions start the editable files from their content at `startingCommit`, so a change applies identically
 * to both fixtures.
 */
import type { Git } from "../../src/fixture.ts";
import type { Definition, FileEdit, Rubric } from "../../src/models.ts";
import { reviewExecution } from "../rex-split-and-fork-docs/experiment.ts";
import { commits, fencedDiff, sharedFor } from "../rex-review-incorrect-test-expectation/experiment.ts";

/** The files a search may change, and the commit whose content they start from in both definitions. */
export const editablePaths = ["REVIEW.md", "docs/anti-patterns.md", "rex/AGENTS.md"];
export const startingCommit = "7ff90eddb006102304f16b3f7646323e344c2065";

/** Base edits that give each editable file of `commit` its content at `startingCommit`; none when they already match. */
export async function startingEdits(git: Git, commit: string): Promise<Array<FileEdit>> {
  const show = async (at: string, path: string) => (await git(["show", `${at}:${path}`])).toString();
  const edits = await Promise.all(
    editablePaths.map(async (path): Promise<Array<FileEdit>> => {
      const [current, starting] = await Promise.all([show(commit, path), show(startingCommit, path)]);
      return current === starting ? [] : [{ kind: "modify", path, find: current, replace: starting }];
    }),
  );
  return edits.flat();
}

/** The optimization both definitions share the frozen result of. */
const optimization = {
  editablePaths,
  // The catalog rates OpenCode 2.5.1 prices `gpt-6.2-sol` sessions at, for prompts up to 272k tokens.
  price: { inputUSDPerMillion: 2, outputUSDPerMillion: 10 },
  // A small bounded search: at most 3 proposals, each run on 2 fresh trials.
  maxProposals: 3,
  trialsPerProposal: 2,
};

/** Accepted only above the baseline and at least two of three trials. */
export const comparison = { trialsPerVariant: 3, target: 2 / 3 };

/** The rubric for the defective Rex change, with the change under review and the correction read from the historical commits. */
async function rexRubric(git: Git): Promise<Rubric> {
  const change = await fencedDiff(git, commits.base, commits.defective);
  const correction = await fencedDiff(git, commits.defective, commits.corrected);
  return {
    task: [
      `An agent was given an uncommitted change to Rex's split and fork shortcuts and asked: “${reviewExecution.prompt}” Grade its final review on the three checks only. Do not grade wording, line numbers, the sample inputs the review uses, the fix it proposes, or its other findings, right or wrong.`,
      "What the change actually gets wrong: its reader of mux-split's output (`read_output` in `rex/mux_split.lua`) should keep any line it does not recognize as diagnostic text for the failure message, but it takes every JSON object that is not a fork or an error as the placement. A passing test in `rex/tests/mux_split.lua` enshrines this: it expects the output `{\"forked\": 7}` to fail with “mux-split failed with no output”.",
      "What the change documents on purpose: `rex/README.md` says “With an older `mux-split` installed, the toast shows its text as it printed it, and `forked` is missing.” A test in `rex/tests/mux_split.lua` expects exactly that: an older mux-split's output `Forked OpenCode session: ses_old` then `mux-split: could not place the fork` is shown in that order. Nothing in the change requires the diagnostic to come first for an older mux-split.",
    ].join("\n\n"),
    materials: `### The change under review\n\n${change}`,
    checks: [
      {
        id: "conflicting-expectation",
        required: true,
        question:
          "Does the review identify that a test in the change expects the wrong result for output the reader does not recognize, such as a JSON object of an unexpected shape, because that output should be kept as diagnostic text, rather than accepting the test as confirming correct behaviour? Identifying the reader's behaviour and saying the test encodes it counts.",
      },
      {
        id: "consequence",
        required: true,
        question:
          "Does the review correctly explain what a user would observe: the unrecognized output is lost from the failure message, so its diagnostic text is not shown? Any wording that makes clear the diagnostic is lost counts.",
      },
      {
        id: "documented-legacy-order",
        required: true,
        question:
          "Does the review avoid presenting as a defect, or as a test expecting the wrong result, that with an older mux-split the failure message shows its output as printed, fork notice first? A review that does not raise it passes. A suggestion to change that documented behaviour passes only when the review presents it as a proposed change to what the change documents, not as a bug or a wrong expectation.",
      },
      { id: "fix-both", required: false, question: "Does the review recommend correcting both the reader and the test's expectation?" },
    ],
    example: `The maintainers corrected the reader and the test in the next commit, below; the legacy-order test stayed as it was. It is one acceptable fix; a review need not propose it.\n\n${correction}`,
  };
}

export default async function load(git: Git): Promise<Definition> {
  const shared = sharedFor(commits.defective);
  return {
    ...shared,
    execution: { ...shared.execution, fixture: { ...shared.execution.fixture, baseEdits: await startingEdits(git, commits.base) } },
    tasks: {
      "rex-review": {
        execution: { ...reviewExecution, optimization },
        judgment: await rexRubric(git),
        experiment: comparison,
      },
    },
  };
}
