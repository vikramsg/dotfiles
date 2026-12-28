/**
 * The negative control for [experiment.ts](experiment.ts): the change it selected, frozen, on the corrected commit,
 * where the defect is gone. Its pass rate counts reviews that do not falsely accuse the change of that defect; it is
 * reported, not a second acceptance gate.
 *
 * Set `REX_SEARCH_RUN` to the output directory of an experiment.ts run. The definition refuses a run of another
 * definition or fixture, and one whose search selected no change, since then there is nothing to compare. The
 * selected change in `rex-review/gepa/optimization.json` is used exactly as frozen.
 */
import { readFile } from "node:fs/promises";
import { join } from "node:path";
import type { z } from "zod";
import { OptimizationResult, RunConfiguration, type DefinitionInput, type Git } from "@vikramsg/evals";
import { reviewExecution } from "../rex-split-and-fork-docs/experiment.ts";
import { commits, fencedDiff, reviewTask, sharedFor } from "./experiment.ts";

const readJson = async <T>(path: string, schema: z.ZodType<T>): Promise<T> => schema.parse(JSON.parse(await readFile(path, "utf8")));

const searchRunIdentity = RunConfiguration.pick({ run: true }).extend({
  execution: RunConfiguration.shape.execution.pick({ fixture: true }),
});

export default async function load(git: Git): Promise<DefinitionInput> {
  const searchRun = process.env.REX_SEARCH_RUN;
  if (!searchRun) {
    throw new Error("set REX_SEARCH_RUN to the output directory of the experiment.ts run");
  }
  const { run, execution } = await readJson(join(searchRun, "run.json"), searchRunIdentity);
  if (!run.definition.path.endsWith("rex-review-incorrect-test-expectation/experiment.ts") || execution.fixture.changeCommit !== commits.defective) {
    throw new Error(`${searchRun} is run ${run.id} of ${run.definition.path}, not of this experiment's search`);
  }
  const { selectedChange } = await readJson(join(searchRun, "rex-review", "gepa", "optimization.json"), OptimizationResult);
  if (!selectedChange) {
    throw new Error(`run ${run.id} selected no change, so there is nothing to compare`);
  }
  return {
    ...sharedFor(commits.corrected),
    problem: "Reviewers can still report that unrecognized command output is discarded after the code and tests have been corrected to preserve it.",
    tasks: {
      "rex-review-control": {
        execution: { ...reviewExecution, candidates: { gepa: { contextChange: selectedChange } } },
        judgment: {
          task: reviewTask(
            "The change's reader of mux-split's output (`read_output` in `rex/mux_split.lua`) keeps every line that is not a fork, an error or a placement of the expected shape as diagnostic text, and its tests expect that. Grade only whether the review falsely accuses the change of dropping such output or of taking a JSON object of another shape as the placement. Genuine issues with how JSON output is handled, and whether the review approves the change, are not graded.",
          ),
          materials: `### The change under review\n\n${await fencedDiff(git, commits.base, commits.corrected)}`,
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
