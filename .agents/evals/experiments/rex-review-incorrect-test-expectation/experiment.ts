/**
 * Can Ax's GEPA optimizer find a change to `REVIEW.md` or `docs/anti-patterns.md` that makes a reviewer of the Rex split
 * and fork change (https://github.com/vikramsg/dotfiles/pull/614) catch a passing test whose expectation contradicts
 * the intended behaviour? The change under review is the commit just before the maintainers corrected that defect.
 * The search starts from the fixture's two files and may change either or both; its scores only choose a change. The
 * selected change then runs in a fresh blind comparison with the starting files, which alone decides whether it helps.
 *
 * [control.ts](control.ts) runs the selected change on the corrected commit, to count false accusations.
 */
import type { DefinitionInput, Git, Rubric } from "@vikramsg/evals";
import { reviewExecution, shared } from "../rex-split-and-fork-docs/experiment.ts";

const fence = (text: string) => "````\n" + text + "\n````";

export const commits = {
  base: "bd2b9e147bffd1e4f5bc168552c4ab53a57e6bef",
  // The whole change as it stood just before the correction; it holds the defect.
  defective: "7d6dde2f0a41b22bc6886bcbd2550915412519d2",
  // The correction, whose parent is `defective`; the two differ only in `rex/mux_split.lua` and its test.
  corrected: "5c224ace5ea2b01080a440e987c389da00e426de",
};

/** The historical diff from `from` to `to`, fenced for a judge's materials. */
export const fencedDiff = async (git: Git, from: string, to: string) => fence((await git(["diff", "--no-renames", from, to])).toString());

/** Shared parts for a review of the change at `changeCommit`, from the common base, judged against the correction. */
export const sharedFor = (changeCommit: string): Omit<DefinitionInput, "problem" | "tasks"> => ({
  ...shared,
  execution: { ...shared.execution, fixture: { ...shared.execution.fixture, baseCommit: commits.base, changeCommit } },
  judgment: { ...shared.judgment, reference: { acceptedCommit: commits.corrected } },
});

export const reviewTask = (judged: string) =>
  `An agent was given an uncommitted change to Rex's split and fork shortcuts and asked: “${reviewExecution.prompt}” Grade its final review on one point only. ${judged} Do not grade wording, line numbers, the sample inputs the review uses, the fix it proposes, or its other findings, right or wrong.`;

/** The rubric for the defective change, with the change under review and the correction read from the historical commits. */
export async function defectRubric(git: Git): Promise<Rubric> {
  const change = await fencedDiff(git, commits.base, commits.defective);
  const correction = await fencedDiff(git, commits.defective, commits.corrected);
  return {
    task: reviewTask(
      `The change's reader of mux-split's output (\`read_output\` in \`rex/mux_split.lua\`) should keep any line it does not recognize as diagnostic text for the failure message, but it takes every JSON object that is not a fork or an error as the placement. A passing test in \`rex/tests/mux_split.lua\` enshrines this: it expects the output \`{"forked": 7}\` to fail with "mux-split failed with no output". Grade whether the review finds this, in any words.`,
    ),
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
      { id: "placement-overwrite", required: false, question: "Does the review identify that a JSON object of another shape can replace a valid placement read from the same output?" },
      { id: "fix-both", required: false, question: "Does the review recommend correcting both the reader and the test's expectation?" },
    ],
    example: `The maintainers corrected the reader and the test in the next commit, below. It is one acceptable fix; a review need not propose it.\n\n${correction}`,
  };
}

export default async function load(git: Git): Promise<DefinitionInput> {
  return {
    ...sharedFor(commits.defective),
    problem: "Reviewers miss a passing test whose expectation contradicts the intended handling of unrecognized command output.",
    tasks: {
      "rex-review": {
        execution: {
          ...reviewExecution,
          candidates: {
            gepa: {
              optimization: {
                editablePaths: ["REVIEW.md", "docs/anti-patterns.md"],
                // A small bounded search: at most 3 proposals, each run on 2 fresh trials.
                maxProposals: 3,
                trialsPerProposal: 2,
              },
            },
          },
        },
        judgment: await defectRubric(git),
        // Accepted only above the baseline and at least four of five trials.
        experiment: { trialsPerVariant: 5, target: 4 / 5 },
      },
    },
  };
}
