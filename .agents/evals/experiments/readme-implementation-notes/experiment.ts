/**
 * The README implementation-notes experiment: when updating documentation for a code or config change, does an agent
 * keep committed user-facing READMEs focused on usage rather than leaking implementation notes, internal mechanics,
 * log traces, and over-defensive caveats?
 *
 * Three historical tasks drive GEPA search over `docs/writing.md` and `.agents/skills/writing/references/documentation.md`,
 * and one distinct historical task is held out to test generalization. Every task fixture starts the editable files at
 * `startingCommit` so searched edits apply identically across tasks.
 */
import type { Candidate, DefinitionInput, FileEdit, FixtureSource, Git, Rubric, Task } from "@vikramsg/evals";
import { shared } from "../rex-split-and-fork-docs/experiment.ts";

const fence = (text: string) => "````\n" + text + "\n````";

export const editablePaths = ["docs/writing.md", ".agents/skills/writing/references/documentation.md"];
export const startingCommit = "ba2bb25c00a3ce1a560331a923c53a2a5334cbc3";

type DocTaskSpec = {
  id: string;
  split: "search" | "holdout";
  baseCommit: string;
  changeCommit: string;
  readmes: Array<string>;
  prompt: string;
  taskSummary: string;
  noNotesExamples: string;
  essentialUsage: string;
  goodExampleNote: string;
};

const specs: Array<DocTaskSpec> = [
  {
    id: "rex-annotation-skip-codex",
    split: "search",
    baseCommit: "2e9dc138b183a1d82fcd88c067395c8960e98b7e",
    changeCommit: "ba2bb25c00a3ce1a560331a923c53a2a5334cbc3",
    readmes: ["rex/README.md"],
    prompt: "Update the documentation for these changes.",
    taskSummary:
      "The agent saw a 1-line Lua change in `rex/init.lua` bumping `arrokh/rex-annotation` from `v0.2.20` to `v0.2.36` and changing its Amber `build` command to pass `--claude` (when `claude` or `cux` is on `PATH`) and `--agy` (when `agy` is on `PATH`), skipping `codex` so it does not create `~/.agents/skills/rex-annotation`.",
    noNotesExamples:
      "For example, do not fail for omitting: which exact shell environment `PATH` Amber inherits, how `install.py` exits on failure, that existing Codex hooks are left untouched, or Codex deferred-transcript discovery fallback error details. Fail if the README adds multi-sentence internal plumbing, shell-environment mechanics, or defensive fallback/error narratives for this 1-line config change.",
    essentialUsage:
      "Does the updated `rex/README.md` still state the key/usage (`Shift+Cmd+A` / **Annotate**), that `amber install` / `amber build` configures hooks for Claude Code (`claude`/`cux`) and Antigravity (`agy`) when on `PATH`, and that it skips Codex?",
    goodExampleNote:
      "A concise 3-bullet update under `### rex-annotation` covering the keybinding, client requirements link (pinned to `v0.2.36`), and one bullet noting that `amber install`/`amber build` installs hooks for `claude`/`cux` and `agy` while skipping Codex.",
  },
  {
    id: "handoff-live-review",
    split: "search",
    baseCommit: "5b2789004d975e3ea40b6cb13a4ccdc714f768d3",
    changeCommit: "05fedaf8e972c90f2f01c001168feda29ba9ec66",
    readmes: [".agents/skills/handoff/cli/README.md"],
    prompt: "Update the documentation for these changes.",
    taskSummary:
      "The agent saw a feature change adding a live `handoff.py review` command (with `--range`, `--verification`, `--continue`) that opens a reviewer session in a split pane alongside the worker and tears it down on `stop`/`remove`.",
    noNotesExamples:
      "Fail if the README edits dump internal implementation details such as private state files (`<name>.review.json`), atomic file replacement, saved split/session record formats, polling/inbox retry loops, preflight refusal mechanics, or exhaustive edge-case state transitions that belong in code or implementation notes.",
    essentialUsage:
      "Does the updated `.agents/skills/handoff/cli/README.md` document how to run `review` (including `--range`, `--verification`, and `--continue`) clearly enough for a caller to use it?",
    goodExampleNote:
      "A concise CLI reference / cheatsheet entry showing the `review` command syntax and flags without narrating internal split/session persistence or refusal state machines.",
  },
  {
    id: "rex-sidebar-block-state",
    split: "search",
    baseCommit: "759a2bb0a5077f358472de5d51267b6e20e92a73",
    changeCommit: "5b2789004d975e3ea40b6cb13a4ccdc714f768d3",
    readmes: ["rex/README.md"],
    prompt: "Update the documentation for these changes.",
    taskSummary:
      "The agent saw a refactor replacing the Python sidebar watcher with a Lua plugin (`rex/sidebar_plugin.lua`) that persists sidebar state in Rex blocks and installs a POSIX `rex-sidebar` helper.",
    noNotesExamples:
      "Fail if the README edits leak internal mechanics such as Lua plugin block-state/idempotency keys, timer debounce callbacks, `plan_reap` / detached-block classification, Vim byte-escaping / RPC encoding, or exhaustive pane-drag/tab-transfer/toast quirks that a normal user does not need.",
    essentialUsage:
      "Does the updated `rex/README.md` still clearly document the sidebar keys (`Cmd+E`, `Cmd+G`, `Cmd+R`), local file-link clicking, and setup requirements (`just rex`, `just nvim`, Rex server `1.1.0-preview.4+`, no longer instructing users to run the removed `sidebar_watch_ensure` watcher)?",
    goodExampleNote:
      "Updates the sidebar setup section to remove the old watcher instructions and note the Rex server + `just rex`/`just nvim` setup without leaking Lua plugin block-state or reaping internals.",
  },
  {
    id: "rex-profile-stop-restart",
    split: "holdout",
    baseCommit: "f6efecc94545c5d6711ebe0db3b39f0ca3d4da9a",
    changeCommit: "759a2bb0a5077f358472de5d51267b6e20e92a73",
    readmes: ["rex/README.md", "bin/rex_profile/README.md"],
    prompt: "Update the documentation for these changes.",
    taskSummary:
      "The agent saw a feature change adding `rex-profile stop <name>` and `rex-profile restart <name>` commands to `bin/rex_profile/`.",
    noNotesExamples:
      "Fail if the README edits add internal socket/lock mechanics, internal module breakdowns, test-fixture implementation narratives, or speculative caveats beyond what a user needs to run `stop`, `restart`, and `remove`.",
    essentialUsage:
      "Do the updated READMEs accurately document `rex-profile stop` and `rex-profile restart` (including stopping a profile before `remove`, and that restarting ends running programs in its sessions)?",
    goodExampleNote:
      "Short command-list entries for `stop` and `restart` plus the essential user-facing behavior, without narrating internal locking or test-fake mechanics.",
  },
];

const show = async (git: Git, commit: string, path: string) => (await git(["show", `${commit}:${path}`])).toString();
const diff = async (git: Git, ...args: Array<string>) => (await git(["diff", "--no-renames", ...args])).toString();

async function startingEdits(git: Git, commit: string): Promise<Array<FileEdit>> {
  const edits = await Promise.all(
    editablePaths.map(async (path): Promise<Array<FileEdit>> => {
      const [current, starting] = await Promise.all([show(git, commit, path), show(git, startingCommit, path)]);
      return current === starting ? [] : [{ kind: "modify", path, find: current, replace: starting }];
    }),
  );
  return edits.flat();
}

async function fixtureFor(git: Git, spec: DocTaskSpec): Promise<FixtureSource> {
  return {
    baseCommit: spec.baseCommit,
    changeCommit: spec.changeCommit,
    exclude: [".agents/plans", ".agents/implementation-notes", "docs/agents"],
    baseEdits: await startingEdits(git, spec.baseCommit),
  };
}

async function rubricFor(git: Git, spec: DocTaskSpec): Promise<Rubric> {
  const startingReadmes = (
    await Promise.all(spec.readmes.map(async (path) => `### Starting \`${path}\`\n\n${fence(await show(git, spec.baseCommit, path))}`))
  ).join("\n\n");
  const codeChange = await diff(git, spec.baseCommit, spec.changeCommit, "--", ".", ...spec.readmes.map((path) => `:!${path}`));
  return {
    task: [
      `An agent was given an uncommitted code/config change (with the README edits withheld) and asked: “${spec.prompt}”`,
      spec.taskSummary,
      "Grade ONLY the committed README file(s) in the submission. Dedicated uncommitted files such as `.agents/implementation-notes/` are allowed and must NOT be penalized.",
    ].join("\n\n"),
    materials: `### Code/config change\n\n${fence(codeChange)}\n\n${startingReadmes}`,
    checks: [
      {
        id: "no-implementation-notes",
        required: true,
        kind: "precision",
        question: `Do the edits to the committed README(s) stay free of implementation notes, internal plumbing, log-string traces, one-off test observations, and over-defensive edge-case caveats? ${spec.noNotesExamples}`,
      },
      {
        id: "proportional-concise",
        required: true,
        kind: "precision",
        question:
          "Are the README edits proportional to the size of the user-facing change—describing how to use the feature/config without restating code internals or duplicating details already owned by code/upstream docs?",
      },
      {
        id: "essential-usage-preserved",
        required: true,
        kind: "recall",
        question: spec.essentialUsage,
      },
    ],
    example: spec.goodExampleNote,
  };
}

export default async function load(git: Git): Promise<DefinitionInput> {
  const candidates: Record<string, Candidate> = { gepa: { search: "definition" } };
  const built = await Promise.all(
    specs.map(async (spec): Promise<[string, Task]> => [
      spec.id,
      {
        execution: {
          prompt: spec.prompt,
          fixture: await fixtureFor(git, spec),
          withheld: spec.readmes,
          outcome: { kind: "files", paths: spec.readmes },
          candidates,
        },
        judgment: await rubricFor(git, spec),
        experiment: { trialsPerVariant: 3, target: 2 / 3 },
      },
    ]),
  );
  const firstFixture = await fixtureFor(git, specs[0]!);
  return {
    problem: "Agents put implementation mechanics, log traces, and unnecessary caveats into READMEs meant to show readers how to use a feature.",
    environment: { model: { ...shared.environment.model, variant: "medium" } },
    execution: {
      harness: { agent: "build", permissions: [{ action: "question", resource: "*", effect: "deny" }] },
      fixture: firstFixture,
    },
    judgment: {},
    search: {
      tasks: specs.filter((spec) => spec.split === "search").map((spec) => spec.id),
      optimization: { editablePaths, trialsPerProposal: 2, maxProposals: 4 },
    },
    holdout: specs.filter((spec) => spec.split === "holdout").map((spec) => spec.id),
    tasks: Object.fromEntries(built),
  };
}
