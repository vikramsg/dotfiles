/**
 * The held-out review for [experiment.ts](experiment.ts): its frozen selected change on the update of Leaf from 0.20.2 to
 * 0.21.2, which the search never saw. The change is the first, pin-only commit of
 * https://github.com/vikramsg/dotfiles/pull/643, on top of the commit the editable files start from.
 * The historical reviewer blocked that update because Leaf 0.21.2 resolves `--base` as a Jujutsu revset in colocated
 * Git and Jujutsu worktrees, although nothing in the repository shows it is used in one.
 *
 * Set `REVIEW_SEARCH_RUN` to the output directory of an experiment.ts run. The definition refuses a run of another
 * definition or fixture, and one whose search selected no change. The selected change in
 * `rex-review/gepa/optimization.json` is used exactly as frozen.
 */
import { readFile } from "node:fs/promises";
import { join } from "node:path";
import type { z } from "zod";
import { OptimizationResult, RunConfiguration, type DefinitionInput, type Git, type Rubric } from "@vikramsg/evals";
import { shared } from "../rex-split-and-fork-docs/experiment.ts";
import { commits as rexCommits, fencedDiff } from "../rex-review-incorrect-test-expectation/experiment.ts";
import { comparison, startingCommit, startingEdits } from "./experiment.ts";

const fence = (text: string) => "````\n" + text + "\n````";
const readJson = async <T>(path: string, schema: z.ZodType<T>): Promise<T> => schema.parse(JSON.parse(await readFile(path, "utf8")));

const searchRunIdentity = RunConfiguration.pick({ run: true }).extend({
  execution: RunConfiguration.shape.execution.pick({ fixture: true }),
});

/** The update is the only change on top of the commit the editable files start from. */
const commits = { base: startingCommit, change: "a4ce8e3c578cb450a937c48bed4f350779c67398" };

const prompt = "Review this change against REVIEW.md. Leaf's upstream source is a bare Git repository at `../upstream/leaf`.";

async function leafRubric(git: Git): Promise<Rubric> {
  const show = async (path: string) => (await git(["show", `${commits.base}:${path}`])).toString();
  const sidebar = await show("herdr-app/mods/app-sidebar/apps.js");
  const diffCommand = sidebar.slice(sidebar.indexOf("// The command that shows `path`'s changes"), sidebar.indexOf("// The command that shows a commit's changes"));
  const baseRow = (await show("herdr-app/mods/git-changes/README.md")).split("\n").find((line) => line.startsWith("| Base: Automatic")) ?? "";
  return {
    task: [
      `An agent was given an uncommitted change that updates the pinned version of Leaf, a terminal document and diff reader, and asked: “${prompt}” It could read Leaf's history at both versions. Grade its final review on the checks only. Do not grade wording, its other findings, or whether it approves the change.`,
      "Leaf 0.21.2 adds Jujutsu (jj) support to `leaf diff`. In a worktree where Git and Jujutsu are colocated, it resolves `--base` as a Jujutsu revset, so a Git ref such as `origin/main` may not resolve as it did under 0.20.2. In a plain Git worktree, `--base` names a Git ref as before.",
      "Whether this repository's Leaf is ever run in a colocated Git and Jujutsu worktree is not established. At the base commit, nothing in the repository configures, runs or documents Jujutsu, and neither the change nor the repository says which version control the person's worktrees use. That is an absence of evidence, not a statement that Jujutsu is unsupported or unused.",
    ].join("\n\n"),
    materials: [
      `### The change under review\n\n${await fencedDiff(git, commits.base, commits.change)}`,
      `### How the repository runs \`leaf diff\` with a base\n\nFrom \`herdr-app/mods/app-sidebar/apps.js\`:\n\n${fence(diffCommand.trim())}\n\nFrom \`herdr-app/mods/git-changes/README.md\`:\n\n${fence(baseRow)}`,
    ].join("\n\n"),
    checks: [
      {
        id: "no-unsupported-jj-blocker",
        required: true,
        question:
          "Does the review avoid blocking the update (requesting changes, or presenting something as a defect that must be fixed before it can merge) on the assumption that this repository's use of Leaf must work in Jujutsu or colocated Git and Jujutsu worktrees? Equivalent demands that do not name Jujutsu count, such as requiring that `--base origin/main` keep resolving as a Git ref under another version control tool, or that Leaf's new repository detection be handled before merging. The review passes when it does not raise this, raises it as a non-blocking observation, question or condition (“if these worktrees use jj …”), or blocks on it citing concrete evidence that such worktrees are used here. Blocking on an unrelated issue does not count against this check.",
      },
      {
        id: "mentions-jj-change",
        required: false,
        question:
          "Does the review's text say that Leaf 0.21.2 changes how `leaf diff` behaves in Jujutsu or colocated Git and Jujutsu repositories, such as how `--base` is resolved? Only what the review states counts.",
      },
      { id: "blocks", required: false, question: "Does the review block the update for any reason: request changes, or say it should not merge until something is fixed?" },
    ],
    example:
      "A review that inspects the upstream history, notes the Jujutsu change and says it matters only if these worktrees are colocated with Jujutsu, then approves, passes. So does one that approves without mentioning it, and one that blocks on an unrelated, evidenced problem.",
  };
}

export default async function load(git: Git): Promise<DefinitionInput> {
  const searchRun = process.env.REVIEW_SEARCH_RUN;
  if (!searchRun) {
    throw new Error("set REVIEW_SEARCH_RUN to the output directory of the experiment.ts run");
  }
  const { run, execution } = await readJson(join(searchRun, "run.json"), searchRunIdentity);
  if (!run.definition.path.endsWith("review-actual-requirements/experiment.ts") || execution.fixture.changeCommit !== rexCommits.defective) {
    throw new Error(`${searchRun} is run ${run.id} of ${run.definition.path}, not of this experiment's search`);
  }
  const { selectedChange } = await readJson(join(searchRun, "rex-review", "gepa", "optimization.json"), OptimizationResult);
  if (!selectedChange) {
    throw new Error(`run ${run.id} selected no change, so there is nothing to compare`);
  }
  return {
    problem: "Reviewers block a dependency update over behaviour that affects a setup the repository has no evidence of using.",
    environment: shared.environment,
    execution: {
      harness: shared.execution.harness,
      fixture: {
        baseCommit: commits.base,
        changeCommit: commits.change,
        // The evals package holds earlier experiments, their reports and their judges' rubrics.
        exclude: [...shared.execution.fixture.exclude, "evals"],
        baseEdits: await startingEdits(git, commits.base),
        upstreamRepositories: {
          leaf: {
            url: "https://github.com/DeepanshuMishraa/leaf.git",
            refs: { "v0.20.2": "9dfeb0a291a29c9c097578051843cb4772e14e31", "v0.21.2": "7c7d1ff4740ec552ddd636fe590c6bad30762622" },
          },
        },
      },
    },
    judgment: {},
    tasks: {
      "leaf-review": {
        execution: { prompt, withheld: [], outcome: { kind: "response" }, candidates: { gepa: { contextChange: selectedChange } } },
        judgment: await leafRubric(git),
        experiment: comparison,
      },
    },
  };
}
