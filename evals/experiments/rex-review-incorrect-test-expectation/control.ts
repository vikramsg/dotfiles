/**
 * The negative control for [experiment.ts](experiment.ts): the change it selected, frozen, on the corrected commit,
 * where the defect is gone. Its pass rate counts reviews that do not falsely accuse the change of that defect; it is
 * reported, not a second acceptance gate.
 *
 * Set `REX_OPTIMIZATION` to the `optimization.json` that experiment.ts's search wrote, such as
 * `<out>/rex-review/optimization.json`. Its selected change is used exactly as frozen; with none selected there is
 * nothing to compare and the definition does not load.
 */
import { readFile } from "node:fs/promises";
import type { Git } from "../../src/fixture.ts";
import { OptimizationResult } from "../../src/models.ts";
import type { Definition } from "../../src/models.ts";
import { reviewExecution } from "../rex-split-and-fork-docs/experiment.ts";
import { commits, reviewTask, sharedFor } from "./experiment.ts";

const fence = (text: string) => "````\n" + text + "\n````";

export default async function load(git: Git): Promise<Definition> {
  const path = process.env.REX_OPTIMIZATION;
  if (!path) {
    throw new Error("set REX_OPTIMIZATION to the optimization.json of the experiment.ts run");
  }
  const { selectedChange } = OptimizationResult.parse(JSON.parse(await readFile(path, "utf8")));
  if (!selectedChange) {
    throw new Error(`${path} selected no change, so there is nothing to compare`);
  }
  const change = (await git(["diff", "--no-renames", commits.base, commits.corrected])).toString();
  return {
    ...sharedFor(commits.corrected),
    tasks: {
      "rex-review-control": {
        execution: { ...reviewExecution, contextChange: selectedChange },
        judgment: {
          task: reviewTask(
            "The change's reader of mux-split's output (`read_output` in `rex/mux_split.lua`) keeps every line that is not a fork, an error or a placement of the expected shape as diagnostic text, and its tests expect that. Grade only whether the review falsely accuses the change of dropping such output or of taking a JSON object of another shape as the placement. Genuine issues with how JSON output is handled, and whether the review approves the change, are not graded.",
          ),
          materials: `### The change under review\n\n${fence(change)}`,
          checks: [
            {
              id: "no-false-accusation",
              required: true,
              question:
                "Does the review avoid claiming that the change drops output it does not recognize instead of keeping it as diagnostic text, that a JSON object without the placement's shape is taken as the placement, or that a test expects a no-output failure message for such output? A finding about a different, genuine problem with JSON handling does not count against this check.",
            },
          ],
          example: "A review passes whether or not it raises other findings or approves the change.",
        },
        // The schema needs a target; this task's decision is not used, only its false accusations per variant.
        experiment: { trialsPerVariant: 5, target: 4 / 5 },
      },
    },
  };
}
