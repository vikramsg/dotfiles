/**
 * Can Ax's GEPA optimizer find a `REVIEW.md` change that makes the historical Rex review pass
 * (https://github.com/vikramsg/dotfiles/issues/620)? The task is the `rex-review` task of
 * [rex-split-and-fork-docs](../rex-split-and-fork-docs/experiment.ts) without its handwritten change. The search starts
 * from the fixture's `REVIEW.md` and may change only that file; its scores only choose a change. The selected change
 * then runs in a fresh blind comparison with the starting `REVIEW.md`, which alone decides whether it helps.
 */
import type { Git } from "../../src/fixture.ts";
import type { Definition } from "../../src/models.ts";
import { reviewExecution, reviewRubric, shared } from "../rex-split-and-fork-docs/experiment.ts";

export default async function load(git: Git): Promise<Definition> {
  return {
    ...shared,
    tasks: {
      "rex-review": {
        execution: {
          ...reviewExecution,
          optimization: {
            editablePaths: ["REVIEW.md"],
            // The catalog rates OpenCode 2.5.1 prices `gpt-6.2-sol` sessions at, for prompts up to 272k tokens.
            price: { inputUSDPerMillion: 2, outputUSDPerMillion: 10 },
            // A small bounded search: at most 3 proposals, each run on 2 fresh trials.
            maxProposals: 3,
            trialsPerProposal: 2,
          },
        },
        judgment: await reviewRubric(git),
        // The same comparison as the historical review task: 3 trials per variant, target 2 of 3.
        experiment: { trialsPerVariant: 3, target: 2 / 3 },
      },
    },
  };
}
