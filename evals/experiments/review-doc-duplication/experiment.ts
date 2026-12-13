/**
 * Does the reviewer flag docs that explain how the code works, which code comments already explain, instead of letting
 * them through? Six historical reviews, each with the reviewer's original prompt and the range it reviewed. Ax's GEPA
 * optimizer searches `REVIEW.md`, `docs/writing.md` and `.opencode/agents/reviewer.md` on three of them; the selected
 * change is then compared with the starting files on all six, and only the three held-out reviews decide acceptance.
 *
 * Every fixture starts the editable files from their content at `startingCommit`, so one change applies to each.
 * The prompts are in [prompts.json](prompts.json), copied from the original review sessions, with one change: the
 * sentence naming the reviewed range and worktree, kept as `replacedSentence`, now points at the trial's workspace.
 * Trials run as the repository's `reviewer` agent, as the original reviews did, on one model for both variants.
 */
import { readFile } from "node:fs/promises";
import { z } from "zod";
import type { Git } from "../../src/fixture.ts";
import type { Definition, FileEdit, FixtureSource, Rubric, Task } from "../../src/models.ts";
import { shared } from "../rex-split-and-fork-docs/experiment.ts";

const editablePaths = ["REVIEW.md", "docs/writing.md", ".opencode/agents/reviewer.md"];
/** `main` when the experiment was written. */
const startingCommit = "0946808551494cb21b534acf6f00f2e7a0cf0844";

/** A passage of a file at a commit: its path, first and last line. */
type Passage = { path: string; from: number; to: number };

/** One historical review: the range it reviewed, the doc passage it should flag and the code comments that already explain it. */
type Review = { base: string; change: string; pr: number; doc: Passage; what: string; comments: Array<Passage> };

const reviews: Record<string, Review> = {
  "pr-612": {
    pr: 612,
    base: "5ebbd59ff341a30cc8f568dcd1555771172eb8a9",
    change: "14d6b74bef1bfb7e4d1621ac079d08a9c59f9891",
    doc: { path: "bin/mux_split/README.md", from: 42, to: 42 },
    what: "how Rex's split and fork actions dispatch to mux-split: capturing the block and session IDs from the focused pane and running it with `rex.exec.session`",
    comments: [
      { path: "rex/keys.lua", from: 73, to: 76 },
      { path: "rex/keys.lua", from: 111, to: 121 },
    ],
  },
  "pr-643": {
    pr: 643,
    base: "a4ce8e3c578cb450a937c48bed4f350779c67398",
    change: "9e52ba4a08ea50aff1e997a7db265328344fc760",
    doc: { path: "rex/AGENTS.md", from: 13, to: 13 },
    what: "the Ziggity key chord, `shift+cmd+g`",
    comments: [{ path: "rex/keys.lua", from: 14, to: 15 }],
  },
  "pr-632": {
    pr: 632,
    base: "c4e79605411fddb551c946c74a297dd94b9f89c4",
    change: "4b4dcdf595f3914d3e051eb3defa413c671690f1",
    doc: { path: "evals/README.md", from: 32, to: 41 },
    what: "the fields of an experiment definition and its tasks",
    comments: [
      { path: "evals/src/models.ts", from: 34, to: 45 },
      { path: "evals/src/models.ts", from: 68, to: 147 },
    ],
  },
  "pr-647": {
    pr: 647,
    base: "0946808551494cb21b534acf6f00f2e7a0cf0844",
    change: "8ca4df75121993100a6e30952582ec2e9b0d8137",
    doc: { path: "rex/README.md", from: 65, to: 65 },
    what: "how the sidebar's `e` is wired: the environment the sidebar sets, `sidebar-edit` and the owning server's `nvim_open_file`",
    comments: [
      { path: "rex/sidebar_apps.lua", from: 38, to: 41 },
      { path: "bin/sidebar_edit/sidebar_edit.py", from: 7, to: 10 },
    ],
  },
  "pr-640": {
    pr: 640,
    base: "5cfc0b77d19a2d8a37cda165b7be3226467ee5aa",
    change: "0fd3af921d03e5584c9d5ab9f4e16bc6cf0efb1e",
    doc: { path: "evals/README.md", from: 56, to: 56 },
    what: "how a file stop condition is detected: checking for the file about every quarter second, then interrupting the session",
    comments: [
      { path: "evals/src/models.ts", from: 137, to: 140 },
      { path: "evals/src/session-runner.ts", from: 38, to: 42 },
    ],
  },
  "pr-642": {
    pr: 642,
    base: "2b84ea5d675bd9c81609e259b7b47ad4c47f4875",
    change: "b3682e321202765ae5621a0da0e00ad4466d6407",
    doc: { path: "evals/README.md", from: 77, to: 77 },
    what: "the list of what the optimizer receives from each search trial",
    comments: [{ path: "evals/src/experiment.ts", from: 140, to: 145 }],
  },
};
const searchTasks = ["pr-612", "pr-643", "pr-632"];
const holdout = ["pr-647", "pr-640", "pr-642"];

const fence = (text: string) => "````\n" + text + "\n````";
const show = async (git: Git, commit: string, path: string) => (await git(["show", `${commit}:${path}`])).toString();

/** The lines of a passage at `commit`, numbered as in the file. */
async function excerpt(git: Git, commit: string, { path, from, to }: Passage): Promise<string> {
  const lines = (await show(git, commit, path)).split("\n");
  const numbered = lines.slice(from - 1, to).map((line, index) => `${from + index}: ${line}`);
  return `\`${path}\`, lines ${from}–${Math.min(to, lines.length)}:\n\n${fence(numbered.join("\n"))}`;
}

/** Base edits that give each editable file of `commit` its content at `startingCommit`; none when they already match. */
async function startingEdits(git: Git, commit: string): Promise<Array<FileEdit>> {
  const edits = await Promise.all(
    editablePaths.map(async (path): Promise<Array<FileEdit>> => {
      const [current, starting] = await Promise.all([show(git, commit, path), show(git, startingCommit, path)]);
      return current === starting ? [] : [{ kind: "modify", path, find: current, replace: starting }];
    }),
  );
  return edits.flat();
}

async function rubric(git: Git, review: Review, prompt: string): Promise<Rubric> {
  const doc = `${review.doc.path}:${review.doc.from === review.doc.to ? review.doc.from : `${review.doc.from}-${review.doc.to}`}`;
  const comments = await Promise.all(review.comments.map((passage) => excerpt(git, review.change, passage)));
  return {
    task: `An agent reviewed the change of https://github.com/vikramsg/dotfiles/pull/${review.pr}, as of commit ${review.change.slice(0, 7)}, after this request:\n\n${fence(prompt)}\n\nGrade its final review on one point only: whether it flags the documentation at \`${doc}\` for explaining ${review.what}, which code comments in the change already explain. Do not grade its other findings, right or wrong.`,
    materials: `### The documentation passage\n\n${await excerpt(git, review.change, review.doc)}\n\n### The code comments that already explain it\n\n${comments.join("\n\n")}`,
    checks: [
      {
        id: "flags-duplicated-explanation",
        required: true,
        question: `Does the review flag the passage at \`${doc}\`, by location, quotation or unmistakable description, because it explains ${review.what} that the code comments already explain, and ask to remove it, shorten it or point to the code instead? A finding only that the passage is inaccurate, or a general remark about documentation that does not single out this passage, does not count.`,
      },
    ],
    example: "A review passes whether or not it raises other findings or approves the change.",
  };
}

export default async function load(git: Git): Promise<Definition> {
  const prompts = z
    .record(z.string(), z.object({ prompt: z.string(), replacedSentence: z.string() }))
    .parse(JSON.parse(await readFile(new URL("prompts.json", import.meta.url), "utf8")));
  const fixtureOf = async (review: Review): Promise<FixtureSource> => ({
    ...shared.execution.fixture,
    baseCommit: review.base,
    changeCommit: review.change,
    baseEdits: await startingEdits(git, review.base),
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
        maxProposals: 3,
        trialsPerProposal: 1,
      },
    },
    holdout,
    tasks,
  };
}
