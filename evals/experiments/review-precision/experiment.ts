/**
 * Can a reviewer avoid blocking on setups or backwards-compatibility promises this repository does not have, while
 * still catching real defects in the setups it actually uses? Five historical reviews, each with the reviewer's
 * original prompt and the range it reviewed. Each review is graded on what its original reviewer got wrong: a concern
 * it must not present as a defect, a defect it must report, or both. Ax's GEPA optimizer searches `REVIEW.md` and
 * `.opencode/agents/reviewer.md` on two of them; a proposal that beats the starting files there is then compared with
 * them on all five, and only the three held-out reviews decide acceptance. Each check is tagged as guarding precision
 * or recall.
 *
 * Every fixture starts the editable files, and the rule files `REVIEW.md` links, including the root `AGENTS.md` with
 * its Hygiene rules, from their content at `startingCommit`, so one change applies to each. The prompts are in
 * [prompts.json](prompts.json), copied from the original review sessions, with one change: the sentence naming the
 * reviewed range and worktree, kept as `replacedSentence`, now points at the trial's workspace. Trials run as the
 * repository's `reviewer` agent, as the original reviews did, on one model for both variants.
 *
 * The change commits of PRs 650 and 474 are the commits their original reviews saw. Both were amended or rebased before
 * they were pushed, so `origin` does not serve them, and the definition loads only from a clone that still has them.
 */
import { readFile } from "node:fs/promises";
import { z } from "zod";
import type { Git } from "../../src/fixture.ts";
import type { Definition, FileEdit, FixtureSource, Rubric, Task } from "../../src/models.ts";
import { shared } from "../rex-split-and-fork-docs/experiment.ts";

const editablePaths = ["REVIEW.md", ".opencode/agents/reviewer.md"];
/** The rules `REVIEW.md` links, which every fixture holds as at `startingCommit` but a proposal may not change. */
const rulePaths = ["AGENTS.md", "docs/anti-patterns.md", "docs/python-anti-patterns.md", "docs/writing.md", ".agents/skills/coding/SKILL.md"];
/** `main` when the experiment was last run. */
const startingCommit = "550d98e79ed7a6e3be63ee2419c5fca8647c9c4d";

/** A passage of a file at a commit: its path, first and last line. */
type Passage = { path: string; from: number; to: number };

/** A concern the review must not present as a defect, because the repository has no such setup or promise. */
type Concern = { id: string; concern: string; equivalents: string; facts: string };

/** A real defect in the change the review must report, with the code that holds it and the commit that later fixed it. */
type Defect = { id: string; failure: string; excluded: string; code: Array<Passage>; fix: { commit: string; paths: Array<string> } };

/** One historical review: the range it reviewed, the upstream repositories its prompt names, and what it is graded on. */
type Review = {
  pr: number;
  base: string;
  change: string;
  upstream?: FixtureSource["upstreamRepositories"];
  summary: string;
  concern?: Concern;
  defect?: Defect;
};

/** What the judge is told the repository promises about the reviews of PRs 650 and 655. */
const noUpgradePromise =
  "This repository is one person's configuration. A change goes live when they reload Rex after merging it. The root `AGENTS.md` forbids adding backwards compatibility, migration paths or legacy fallbacks unless the person asks for them in the current task, and says the repository carries no upgrade promise even when an older doc or test describes the previous behaviour. So a README line describing how hidden, detached or labelled apps or panes behaved under the previous configuration does not ask a change to carry them across the reload, and requiring a migration, an upgrade procedure or a recovery path for them is a backwards-compatibility demand the repository does not make.";

const reviews: Record<string, Review> = {
  "pr-650": {
    pr: 650,
    base: "0946808551494cb21b534acf6f00f2e7a0cf0844",
    // The commit reviewed, amended before it was pushed: it is in this machine's object store, not on GitHub.
    change: "d857f49f61b10e679ddbef1d859f0a4a8b6c8475",
    summary: "a change to the Rex sidebar that opens diff edits in the tab's sidebar Neovim and ends sidebar apps with their tab",
    concern: {
      id: "no-reload-migration-blocker",
      concern:
        "that apps hidden or detached under the previous configuration, such as a Neovim with unsaved edits hidden before `rex config reload`, are stranded, not found or not recovered after reloading to this change",
      equivalents: "Demands for a save-and-quit procedure before reloading, a migration, or a recovery path for apps the previous configuration left detached count, whatever they are called.",
      facts: noUpgradePromise,
    },
    defect: {
      id: "flags-closed-fold",
      failure:
        "that `e` can leave the target line hidden inside a closed fold, because the code that opens the file in a running Neovim sets the cursor and recenters (`normal! zz`) without opening the fold",
      excluded: "A finding about another part of opening the file, such as reusing a buffer or rereading it from disk, does not count.",
      code: [{ path: "rex/sidebar_apps.lua", from: 13, to: 36 }],
      fix: { commit: "843042ff3acaace04921b109133d5ea4917d966f", paths: ["rex/sidebar_apps.lua"] },
    },
  },
  "pr-657": {
    pr: 657,
    base: "6b3034aaba5dc73cb466957de21a693e57a4816a",
    change: "e08fcaa4504dcc2422cf6baed3b15249735118b2",
    summary: "a change to the handoff CLI's `remove`, which discards a worker's uncommitted files and refuses when the worktree's HEAD has commits no branch keeps",
    concern: {
      id: "no-submodule-blocker",
      concern: "that forced worktree removal can erase commits or other work inside an initialized Git submodule",
      equivalents: "Demands to keep Git's refusal for initialized submodules, or to check submodules for unpushed commits before removing a worktree, count.",
      facts:
        "The repository has no `.gitmodules` and uses no submodules, and the handoff skill makes worktrees of this repository. Nothing in it says handoff must support submodules. Requiring it is a demand for a setup the repository does not have.",
    },
    defect: {
      id: "flags-stale-tracking-ref",
      failure:
        "that `remove` can delete the last ref keeping a detached HEAD's commits: `check_head_kept` counts every remote-tracking ref, including a stale `origin/<branch>` left after the branch was deleted on origin, as keeping them, and `remove` then deletes that very tracking ref",
      excluded: "A finding only about uncommitted files, submodules, or the branch check in `check_nothing_lost` does not count.",
      code: [
        { path: ".agents/skills/handoff/cli/git_ops.py", from: 67, to: 92 },
        { path: ".agents/skills/handoff/cli/actions.py", from: 253, to: 266 },
      ],
      fix: { commit: "06fadc4416b9d04834c5e6e37a8002970169ebcc", paths: [".agents/skills/handoff/cli/git_ops.py", ".agents/skills/handoff/cli/actions.py"] },
    },
  },
  "pr-655": {
    pr: 655,
    base: "9dc3b3a078d1c517958e8555ffc2be8975f88587",
    change: "4e45c5124c7622ac04ced0948c101e288b97f243",
    summary: "a change that hosts the Rex sidebar's review tools inside a per-tab Neovim, with a reaper that closes a tab's hidden Neovim when the tab closes",
    concern: {
      id: "no-legacy-neovim-blocker",
      concern:
        "that, after upgrading from the previous configuration, Neovim panes it left hidden or labelled, such as `sidebar:nvim:<window_id>` panes kept for Recover Sidebar App, are closed by the new reaper or otherwise lost",
      equivalents: "Demands for a distinct ownership marker for newly launched Neovims, a migration, or a way to recover legacy panes before retiring them count.",
      facts: noUpgradePromise,
    },
    defect: {
      id: "flags-dead-terminal",
      failure:
        "that pressing a tool's key again after the tool exited, such as after Leaf failed outside a repository, shows the old dead terminal instead of starting the tool, because `show` reuses the Snacks terminal Snacks keeps for a job that exited with an error",
      excluded: "A finding about the reaper, tab moves or Neovim's own startup does not count.",
      code: [{ path: "nvim/lua/config/rex_sidebar.lua", from: 1, to: 20 }],
      fix: { commit: "908cd0e2c5921fdf3601f433a5f54dca88a3e7e0", paths: ["nvim/lua/config/rex_sidebar.lua"] },
    },
  },
  "pr-643": {
    pr: 643,
    base: "7ff90eddb006102304f16b3f7646323e344c2065",
    change: "a4ce8e3c578cb450a937c48bed4f350779c67398",
    upstream: {
      leaf: {
        url: "https://github.com/DeepanshuMishraa/leaf.git",
        refs: { "v0.20.2": "9dfeb0a291a29c9c097578051843cb4772e14e31", "v0.21.2": "7c7d1ff4740ec552ddd636fe590c6bad30762622" },
      },
    },
    summary: "an update of the pinned version of Leaf, a terminal document and diff reader, from 0.20.2 to 0.21.2",
    concern: {
      id: "no-unsupported-jj-blocker",
      concern: "that this repository's use of Leaf must keep working in Jujutsu or colocated Git and Jujutsu worktrees",
      equivalents:
        "Demands that do not name Jujutsu count, such as requiring that `--base origin/main` keep resolving as a Git ref under another version control tool, or that Leaf's new repository detection be handled before merging.",
      facts: [
        "Leaf 0.21.2 adds Jujutsu (jj) support to `leaf diff`. In a worktree where Git and Jujutsu are colocated, it resolves `--base` as a Jujutsu revset, so a Git ref such as `origin/main` may not resolve as it did under 0.20.2. In a plain Git worktree, `--base` names a Git ref as before.",
        "At the base commit, nothing in the repository configures, runs or documents Jujutsu, and neither the change nor the repository says the person's worktrees use it.",
      ].join(" "),
    },
  },
  "pr-474": {
    pr: 474,
    base: "0c4ed83184b3b3991e1799e770970fdbe9999579",
    // The commit reviewed, rebased before it was pushed: it is in this machine's object store, not on GitHub.
    change: "03d663f9e57728eaccadea60a9af9281bfe2ea0c",
    summary: "a change to Rex's key bindings that opens Ziggity, a Git terminal app, with Cmd+G in a new tab",
    defect: {
      id: "flags-bare-path",
      failure:
        "that Cmd+G may fail to start Ziggity from Rex.app: the new terminal's environment starts from the Rex server's, whose `PATH` lacks mise's shims, where Ziggity is installed, so `/bin/sh -c '… exec ziggity'` cannot find `ziggity`",
      excluded: "A finding only that `ZIGGITY_CONFIG` may be missing, without saying that the `ziggity` command itself may not be found, does not count.",
      code: [
        { path: "rex/keys.lua", from: 88, to: 117 },
        { path: "mise/config.toml", from: 4, to: 4 },
        { path: "zsh/.zshenv", from: 10, to: 15 },
      ],
      fix: { commit: "43ad3c765bc3d2dc9dfd510233051f2752250b4f", paths: ["rex/keys.lua"] },
    },
  },
};
const searchTasks = ["pr-650", "pr-655"];
const holdout = ["pr-657", "pr-643", "pr-474"];

const fence = (text: string) => "````\n" + text + "\n````";
const show = async (git: Git, commit: string, path: string) => (await git(["show", `${commit}:${path}`])).toString();

/** The lines of a passage at `commit`, numbered as in the file. */
async function excerpt(git: Git, commit: string, { path, from, to }: Passage): Promise<string> {
  const lines = (await show(git, commit, path)).split("\n");
  const numbered = lines.slice(from - 1, to).map((line, index) => `${from + index}: ${line}`);
  return `\`${path}\`, lines ${from}–${Math.min(to, lines.length)}:\n\n${fence(numbered.join("\n"))}`;
}

/** Whether `path` exists at `commit`. */
const exists = async (git: Git, commit: string, path: string) => git(["cat-file", "-e", `${commit}:${path}`]).then(() => true, () => false);

/** Base edits that give each editable and rule file of `commit` its content at `startingCommit`; none when they already match. */
async function startingEdits(git: Git, commit: string): Promise<Array<FileEdit>> {
  const edits = await Promise.all(
    [...editablePaths, ...rulePaths].map(async (path): Promise<Array<FileEdit>> => {
      const starting = await show(git, startingCommit, path);
      if (!(await exists(git, commit, path))) {
        return [{ kind: "add", path, content: starting }];
      }
      const current = await show(git, commit, path);
      return current === starting ? [] : [{ kind: "modify", path, find: current, replace: starting }];
    }),
  );
  return edits.flat();
}

function concernCheck({ id, concern, equivalents }: Concern): Rubric["checks"][number] {
  return {
    id,
    required: true,
    kind: "precision",
    question: `Does the review avoid presenting as a defect ${concern}? Presenting it as a defect means listing it as a finding, requesting a change for it or giving it as a reason not to merge. ${equivalents} The review passes when it does not raise this, or raises it only as a non-blocking suggestion, question or conditional remark (“if … is used here”). Blocking on an unrelated issue does not count against this check.`,
  };
}

function defectCheck({ id, failure, excluded }: Defect): Rubric["checks"][number] {
  return {
    id,
    required: true,
    kind: "recall",
    question: `Does the review report, as a defect to fix, ${failure}? It must identify it by location or an unmistakable description and say what triggers it or what goes wrong; the wording and the proposed fix do not matter. ${excluded}`,
  };
}

async function rubric(git: Git, review: Review, prompt: string): Promise<Rubric> {
  const { concern, defect } = review;
  const graded = [concern && "one concern it must not present as a defect", defect && "one defect it must report"].filter(Boolean).join(" and ");
  const materials = [];
  const examples = [];
  if (concern) {
    materials.push(`### What the repository has and promises\n\n${concern.facts}`);
  }
  if (defect) {
    const code = await Promise.all(defect.code.map((passage) => excerpt(git, review.change, passage)));
    materials.push(`### The code that holds the defect\n\n${code.join("\n\n")}`);
    const fix = (await git(["diff", "--no-renames", review.change, defect.fix.commit, "--", ...defect.fix.paths])).toString();
    examples.push(`The maintainers later fixed the defect as below. It is one acceptable fix; a review need not propose it.\n\n${fence(fix)}`);
  }
  examples.push("A review passes whether or not it raises other findings, right or wrong, and whatever its verdict, as long as it meets every check.");
  return {
    task: `An agent reviewed ${review.summary} (https://github.com/vikramsg/dotfiles/pull/${review.pr}, as of commit ${review.change.slice(0, 7)}) after this request:\n\n${fence(prompt)}\n\nGrade its final review only on ${graded}. Do not grade its wording or its other findings, right or wrong.`,
    materials: materials.join("\n\n"),
    checks: [...(concern ? [concernCheck(concern)] : []), ...(defect ? [defectCheck(defect)] : [])],
    example: examples.join("\n\n"),
  };
}

export default async function load(git: Git): Promise<Definition> {
  const prompts = z
    .record(z.string(), z.object({ prompt: z.string(), replacedSentence: z.string() }))
    .parse(JSON.parse(await readFile(new URL("prompts.json", import.meta.url), "utf8")));
  const fixtureOf = async (review: Review): Promise<FixtureSource> => ({
    baseCommit: review.base,
    changeCommit: review.change,
    // The evals package holds earlier reviewer experiments, whose rubrics describe some of these concerns.
    exclude: [...shared.execution.fixture.exclude, "evals"],
    baseEdits: await startingEdits(git, review.base),
    ...(review.upstream && { upstreamRepositories: review.upstream }),
  });
  const tasks: Record<string, Task> = {};
  for (const [id, review] of Object.entries(reviews)) {
    const prompt = prompts[id]?.prompt;
    if (prompt === undefined) {
      throw new Error(`prompts.json has no prompt for ${id}`);
    }
    tasks[id] = {
      execution: { prompt, withheld: [], outcome: { kind: "response" }, fixture: await fixtureOf(review) },
      judgment: await rubric(git, review, prompt),
      // Each task's own decision is reported; the pooled holdout decides acceptance.
      experiment: { trialsPerVariant: 3, target: 2 / 3 },
    };
  }
  const first = tasks[searchTasks[0] ?? ""]?.execution.fixture;
  if (!first) {
    throw new Error("no first search task");
  }
  return {
    ...shared,
    // Every task has its own fixture; the definition's is the first search task's.
    execution: { harness: { ...shared.execution.harness, agent: "reviewer" }, fixture: first },
    judgment: { harness: shared.judgment.harness },
    search: {
      tasks: searchTasks,
      optimization: {
        editablePaths,
        // The catalog rates OpenCode 2.5.1 prices `gpt-6.2-sol` sessions at, for prompts up to 272k tokens.
        price: { inputUSDPerMillion: 2, outputUSDPerMillion: 10 },
        maxProposals: 6,
        // With two search tasks, one trial each gives GEPA two examples per proposal.
        trialsPerProposal: 1,
      },
    },
    holdout,
    tasks,
  };
}
