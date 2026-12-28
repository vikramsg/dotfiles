/**
 * Can Ax's GEPA optimizer find a `REVIEW.md` change that makes the historical Rex review pass
 * (https://github.com/vikramsg/dotfiles/issues/620)? The task is the `rex-review` task of
 * [rex-split-and-fork-docs](../rex-split-and-fork-docs/experiment.ts) without its handwritten change. The search starts
 * from the fixture's `REVIEW.md` and may change only that file; its scores only choose a change. The selected change
 * then runs in a fresh blind comparison with the starting `REVIEW.md`, which alone decides whether it helps.
 */
import type { DefinitionInput, Git } from "@vikramsg/evals";
import { reviewExecution, reviewRubric, shared } from "../rex-split-and-fork-docs/experiment.ts";

export default async function load(git: Git): Promise<DefinitionInput> {
  return {
    ...shared,
    problem: "Reviewers overlook implementation details in the split and fork documentation that readers do not need to use the shortcuts.",
    tasks: {
      "rex-review": {
        execution: {
          ...reviewExecution,
          candidates: {
            gepa: {
              optimization: {
                editablePaths: ["REVIEW.md"],
                // A small bounded search: at most 3 proposals, each run on 2 fresh trials.
                maxProposals: 3,
                trialsPerProposal: 2,
              },
            },
          },
        },
        judgment: await reviewRubric(git),
        // The same comparison as the historical review task: 3 trials per variant, target 2 of 3.
        experiment: { trialsPerVariant: 3, target: 2 / 3 },
      },
    },
  };
}
