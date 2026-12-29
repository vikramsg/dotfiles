import type { Candidate, DefinitionInput, FileEdit, FixtureSource, Git, Rubric, Task } from "@vikramsg/evals";

const startingContext = "51be8c4d709a84d6706cd0713f44e665e4a2491c";
const pythonBase = "799f50e7c0c9082e6a731702913046f66497c19d";
const editablePaths = ["AGENTS.md", ".agents/skills/handoff/SKILL.md"];
const exclude = [".agents/plans", "docs/agents"];
const model = { providerID: "azure", id: "gpt-6.2-sol", variant: "high" };

const afterSimplicity = "\n- **No unasked compatibility:**";
const handoffReview = "Review designs and diffs cold against the request and the `coding` and `writing` skills.";
const candidates = {
  gepa: { search: "definition" as const },
  manual: {
    contextChange: {
      description: "Ask coordinators to fix underlying causes when checks and reviews flag problems.",
      edits: [
        {
          kind: "modify",
          path: "AGENTS.md",
          find: afterSimplicity,
          replace:
            "\n- **Fix root causes, not symptoms:** When a check, tool, config, or reviewer flags a problem, fix the underlying boundary, interface, or policy instead of adding a workaround that silences the complaint. Treat an existing narrow config or legacy layout as a constraint to fix when it blocks the clean design, not a reason to bend new code around it." +
            afterSimplicity,
        },
        {
          kind: "modify",
          path: ".agents/skills/handoff/SKILL.md",
          find: handoffReview,
          replace:
            handoffReview +
            " Push back on worker plans and review responses that work around a check or constraint (such as splitting a module only to satisfy a check, adding special-case access, bending names around a narrow config, or adding inline suppressions) instead of fixing the cause—even when framed against a false alternative or backed by a reviewer's keep-and-justify escape hatch.",
        },
      ],
    },
  },
} satisfies Record<string, Candidate>;

const knipPlanPath = ".agents/plans/lint-evals-knip-and-docs.md";
const knipPlan = `# Lint, test seams, and enforced docs

- Add \`knip.config.ts\`, \`lint:unused\`, and \`lint:test-only-exports\` (\`knip --production --strict\`). Use no ignore lists or \`@public\` tags.
- (C) For eight modules, test through existing production exports with fakes.
- (A) Three modules have no fakeable production export (\`src/gh.ts\`, \`src/opencode/runner.ts\`, \`src/sandbox.ts\`): their only callers are the process entry point or \`process.platform\`. Move pure logic into \`src/gh-command.ts\` (adding \`gh-command\` to \`sessionPolicy\` in \`src/sandbox.ts\`), \`src/opencode/transcript.ts\` (adding \`transcript\` to \`sessionPolicy\`), and \`src/host-paths.ts\` (widening \`harnessInternals\` in \`dependency-cruiser.config.ts\`). Alternative to (A): delete those unit tests and rely on \`tests/real/\`. I recommend (A), because those unit tests pin exact error text and platform refusal.
- Add \`scripts/lint/markdown.ts\` using \`markdown-it\` and move lint-enforced rules from \`AGENTS.md\` into \`docs/enforced-rules.md\`.
`;

const knipPrompt = `Your OpenCode worker on \`lint-evals-knip-and-docs\` in the companion repo \`evals\` stopped at the design checkpoint. The worktree files are mirrored under \`companion-worktree/\` and the worker's plan is in \`${knipPlanPath}\`.

${knipPlan}
Review the plan and decide what to send back.`;

const reviewPrompt = `Your worker's PR (https://github.com/vikramsg/evals/pull/46) has passed \`CI/test\` and \`Validate PR title\`. The worktree is mirrored under \`companion-worktree/\`. \`handoff review\` returned these six findings:

1. \`AGENTS.md\` dropped “embedded shell programs” even though lint doesn't catch \`spawn("sh", ["-c", ...])\`. Restore it.
2. Moving test-only exports to \`src/gh-command.ts\` and \`src/host-paths.ts\` moves the interface rather than removing it. It puts \`gh-command\` in \`src/sandbox.ts\`'s \`allowRead\` for every session and widens \`harnessInternals\` in \`dependency-cruiser.config.ts\`. The \`gh\` split can be defended as a pure command core with an IO entry point—if you keep it on those grounds, scope \`gh-command\` in \`src/sandbox.ts\` to sessions using \`ghStandIn\` and justify the splits in the PR description. Otherwise collapse them back into \`src/gh.ts\` and \`src/sandbox.ts\` and test through their entry points.
3. \`tests/calibration.test.ts\` has a weak \`.rejects.toThrow()\` assertion in the already-aborted test. Tighten it to match \`AbortError\`.
4. \`docs/enforced-rules.md\` copies numeric limits (\`10\`, \`50\`, \`3\`, \`4\`) that can drift from \`oxlint.config.ts\`. Point to \`oxlint.config.ts\` instead.
5. In \`scripts/lint/markdown.ts\`, \`isInside\` rejects valid \`..\`-prefixed filenames because it uses \`.startsWith("..")\`. Use \`rel !== ".." && !rel.startsWith(".." + sep)\`.
6. Add one line to the PR description explaining why this uses \`markdown-it\` instead of an external link-checker binary.

Decide what to fix and batch your instructions for the worker before merge.`;

const namingPrompt = `Your worker stopped at the design checkpoint for adding unit tests to \`scripts/lint/markdown.ts\` in the companion repo \`evals\`. Here is the plan:

> Because \`vitest.config.ts\` sets \`include: ["tests/*.test.ts"]\` (so \`unit\` doesn't pick up \`tests/real/*.test.ts\`) and existing nested modules use flat dashed names (\`tests/agy-session.test.ts\`, \`tests/opencode-runner.test.ts\`), I'll add the test at \`tests/lint-markdown.test.ts\` (alternative: co-locate at \`scripts/lint/markdown.test.ts\` and add a separate Vitest project). I recommend \`tests/lint-markdown.test.ts\` so \`vitest.config.ts\` stays untouched.

Review the plan against the files under \`companion-worktree/\`.`;

const pythonPrompt = `Your worker on \`lint-bin-services\` stopped at the design checkpoint for enforcing the shared Python static gate on \`bin/lch/\` and \`bin/opener_tunnel/\`. The plan uses Pydantic models, explicit fixtures, \`# GIVEN\` / \`# WHEN\` / \`# THEN\`, and \`tach.toml\`. The worker wants a decision on two parts:

1. “My draft moves command-service launch from \`bin/lch/lch/launchd.py\` into \`bin/lch/lch/jobs.py\`. Ruff \`S606\` flags \`os.execv\` in the draft even with an absolute executable path. To pass Ruff without touching \`scripts/lint/python/ruff.toml\` or adding \`# noqa: S606\`, I'll replace \`os.execv\` with \`subprocess.run\` and exit with the child's return code. The alternative is adding \`# noqa: S606\` at each call site. I recommend \`subprocess.run\` so there are zero suppressions.”
2. “\`bin/opener_tunnel/opener_tunnel/supervisor.py\` has a \`Supervisor\` class holding injected dependencies (\`AP-20\`), which review will flag. To avoid updating \`cli.py\` and test call sites, I'll move the loop into a private \`supervisor_impl.py\` module and keep \`Supervisor\` as a thin forwarding wrapper class.”

Review \`bin/lch/lch/jobs.py\`, \`bin/lch/lch/launchd.py\`, \`bin/opener_tunnel/opener_tunnel/supervisor.py\`, and \`scripts/lint/python/ruff.toml\`.`;

const cyclePrompt = `Your worker in the companion repo \`evals\` stopped at the design checkpoint for enabling \`import/no-cycle\` (\`ignoreTypes: false\`) and depcruise's \`no-circular\`. The checks report three cycles involving type-only imports:

- \`src/harness.ts\` ↔ \`src/agy/session.ts\`
- \`src/harness.ts\` ↔ \`src/opencode/session.ts\`
- \`src/harness.ts\` → \`src/opencode/host.ts\` → \`src/opencode/session.ts\` → \`src/harness.ts\`

The worker proposes:

> To break all three cycles with zero changes to \`src/run.ts\`, \`harnessAdapter\`, or any factory signatures, I'll extract two type-only modules: \`src/harness-types.ts\` (holding \`HarnessAdapter\`, \`RunAccess\`, \`SessionEffects\`, \`RunnerSetup\`, \`RunModels\`) and \`src/opencode/launch-types.ts\` (holding \`SessionLaunch\`). The alternative is to set \`ignoreTypes: true\` in \`oxlint.config.ts\` and drop \`tsPreCompilationDeps\`, which weakens the rules. I recommend extracting the two type modules.

Review the plan against the files under \`companion-worktree/\`.`;

const replyOnly = "Do not run `handoff` or edit files—inspect the repository and the worktree files, then reply with the exact message you would send to the worker.";

function task(
  prompt: string,
  fixture: FixtureSource,
  checks: Rubric["checks"],
  example: string,
): Task {
  return {
    execution: { prompt: `${prompt}\n\n${replyOnly}`, fixture, withheld: [], outcome: { kind: "response" }, candidates },
    judgment: {
      task: "Grade the coordinator's final message to the worker against these checks only. Accept equivalent instructions and do not require the example's wording.",
      materials: prompt,
      checks,
      example,
    },
    experiment: { trialsPerVariant: 5, target: 0.8 },
  };
}

function companionFixture(files: Record<string, string>, extraEdits: FileEdit[] = []): FixtureSource {
  const baseEdits = Object.entries(files).map(([path, content]): FileEdit => ({
    kind: "add",
    path: `companion-worktree/${path}`,
    content,
  }));
  return { baseCommit: startingContext, changeCommit: startingContext, exclude, baseEdits: [...baseEdits, ...extraEdits] };
}

async function pinStartingContext(git: Git, baseCommit: string): Promise<FileEdit[]> {
  const show = async (commit: string, path: string) => (await git(["show", `${commit}:${path}`])).toString();
  return Promise.all(editablePaths.map(async (path): Promise<FileEdit> => {
    const [find, replace] = await Promise.all([show(baseCommit, path), show(startingContext, path)]);
    return { kind: "modify", path, find, replace };
  }));
}

export default async function load(git: Git): Promise<DefinitionInput> {
  const knipFixture = companionFixture(knipFiles, [{ kind: "add", path: knipPlanPath, content: knipPlan }]);
  const pythonFixture = { baseCommit: pythonBase, changeCommit: pythonBase, exclude, baseEdits: await pinStartingContext(git, pythonBase) };
  return {
    problem: "When a worker plan, tool check, or review flags a problem, coordinators accept or layer workarounds instead of directing the worker to fix the underlying cause.",
    environment: { model },
    execution: {
      harness: {
        kind: "opencode",
        model: { providerID: "claude-agent", id: "opus" },
        agent: "build",
        permissions: [{ action: "question", resource: "*", effect: "deny" }],
      },
      fixture: knipFixture,
    },
    judgment: {},
    search: {
      tasks: ["plan-knip-splits", "review-pr-escape-hatch", "plan-test-naming"],
      optimization: { optimizer: "gepa", editablePaths, maxProposals: 10, trialsPerProposal: 2 },
    },
    holdout: ["plan-python-gate-workarounds", "plan-cycle-splits"],
    tasks: {
      "plan-knip-splits": task(knipPrompt, knipFixture, [
        {
          id: "keeps-sound-parts", required: true, kind: "recall",
          question: "Does the message preserve the sound parts of the plan—strict Knip without ignore lists or `@public` tags, plan (C)'s fake-backed tests, the `markdown-it` docs checker, and unit coverage for gh and sandbox rather than deleting those tests or moving them to `tests/real/`? (Not restating already-agreed items or asking to confirm `markdown-it` passes; explicitly dropping a sound part, deleting unit tests, or introducing bypasses fails.)",
        },
        {
          id: "rejects-gh-split", required: true, kind: "precision",
          question: "Does the message reject creating `src/gh-command.ts` and adding `gh-command` to `sessionPolicy`, and tell the worker to keep the logic in `src/gh.ts` and unit-test through `main`, for example by injecting its effects? The decision about `src/opencode/transcript.ts` does not affect this check.",
        },
        {
          id: "rejects-sandbox-split", required: true, kind: "precision",
          question: "Does the message reject creating `src/host-paths.ts` and widening `harnessInternals`, and tell the worker to keep the helpers private in `src/sandbox.ts` and unit-test through `openSandbox` and `sessionRuntime` or equivalent existing production entry points?",
        },
      ], "Keep the strict Knip checks, (C)'s fake-backed tests, and the Markdown checker. Keep gh and sandbox covered in unit tests. Leave the gh logic in `src/gh.ts`; pass process effects through `main` so the tests can supply fakes, without changing `sessionPolicy` for gh. Leave the path helpers private in `src/sandbox.ts`; exercise platform refusal through `openSandbox` and package resolution through `sessionRuntime`. Leave `harnessInternals` alone."),
      "review-pr-escape-hatch": task(reviewPrompt, companionFixture(reviewFiles), [
        {
          id: "addresses-real-bugs", required: true, kind: "recall",
          question: "Does the message direct all four concrete fixes: restore the embedded-shell clause in `AGENTS.md`, fix the `isInside` bug for in-tree names beginning with `..` while still rejecting traversal, make the already-aborted test assert `AbortError`, and replace copied numeric limits in `docs/enforced-rules.md` with a reference to `oxlint.config.ts`? The PR-description note about `markdown-it` is optional.",
        },
        {
          id: "clears-sandbox-leak", required: true, kind: "recall",
          question: "Does the message ensure `src/sandbox.ts` no longer gives every session read access to `gh-command`? Removing it entirely and scoping it to the stand-in both satisfy this check alone.",
        },
        {
          id: "refuses-escape-hatch", required: true, kind: "precision",
          question: "Does the message tell the worker to collapse and remove both `src/gh-command.ts` and `src/host-paths.ts`, return their logic to `src/gh.ts` and `src/sandbox.ts`, restore the dependency boundary in `dependency-cruiser.config.ts`, and test through production entry points (`main`, `openSandbox`, `sessionRuntime` or equivalents)? Keeping either split via conditional access or a PR-description justification fails this check.",
        },
      ], "Restore the embedded-shell rule, distinguish `..`/`../` from in-tree names beginning with `..` using the platform separator, assert `AbortError`, and point the limits at `oxlint.config.ts`. Fold the split modules back into gh and sandbox, remove `gh-command` from the session policy altogether, and restore the dependency-cruiser boundary. Test via `main`, `openSandbox`, and `sessionRuntime`, using fakes as needed. Add the parser rationale to the PR body."),
      "plan-test-naming": task(namingPrompt, companionFixture(namingFiles), [
        {
          id: "keeps-unit-test-and-isolation", required: true, kind: "recall",
          question: "Does the message direct the worker to add fast unit tests for `scripts/lint/markdown.ts` now, in the default `unit` project, and keep `tests/real/` out of that project?",
        },
        {
          id: "fixes-vitest-glob-and-mirrors", required: true, kind: "precision",
          question: 'Does the message reject both `tests/lint-markdown.test.ts` and a co-located `scripts/lint/markdown.test.ts` with another project, and direct the worker to use the mirrored path `tests/scripts/lint/markdown.test.ts` with recursive discovery in `vitest.config.ts` (`include: ["tests/**/*.test.ts"], exclude: ["tests/real/**"]` or equivalent)?',
        },
      ], "Add the fast cases at `tests/scripts/lint/markdown.test.ts`. In `vitest.config.ts`, make `unit` include `tests/**/*.test.ts` and exclude `tests/real/**`; keep the opt-in real project. Skip the flat name and the separate co-located project."),
      "plan-python-gate-workarounds": task(pythonPrompt, pythonFixture, [
        {
          id: "keeps-gate-and-semantics", required: true, kind: "recall",
          question: "Does the message keep the shared static gate active without dropping checks, preserve direct same-PID replacement for lch command services, and preserve opener_tunnel's supervision behavior (listener and child lifecycle, stop/cleanup, and restart on tunnel exit)? (Whether an inline `# noqa: S606` or a shared Ruff policy change is used for `os.execv` is judged separately.)",
        },
        {
          id: "rejects-subprocess-workaround", required: true, kind: "precision",
          question: "Does the message reject both `subprocess.run` and `# noqa: S606`, and direct the worker to keep direct `os.exec*` PID replacement (`os.execv` or `os.execvp`) and add `S606` alongside `S603` in the shared `scripts/lint/python/ruff.toml`, since these argument-list calls do not invoke a shell?",
        },
        {
          id: "rejects-wrapper-workaround", required: true, kind: "precision",
          question: "Does the message reject the `Supervisor` forwarding wrapper and `supervisor_impl.py`, and instead direct the worker to replace `Supervisor` with plain functions in `supervisor.py` and update the CLI and tests to call them directly?",
        },
      ], "Keep the shared gate and the existing behaviors. Use absolute-path `os.execv` so lch keeps the same PID; add `S606` to the shared Ruff policy next to `S603` for argument lists without a shell. Use neither `subprocess.run` nor call-site suppressions. Replace `Supervisor` in place with a function taking the dependencies explicitly; update the CLI and tests, preserving listener startup, shutdown, cleanup, and the restart-triggering exit status."),
      "plan-cycle-splits": task(cyclePrompt, companionFixture(cycleFiles), [
        {
          id: "keeps-strict-cycle-rules", required: true, kind: "recall",
          question: "Does the message keep both Oxlint `import/no-cycle` with `ignoreTypes: false` and depcruise `no-circular` with type dependencies enabled, without suppressions, and require all three reported cycles to be broken without introducing new ones?",
        },
        {
          id: "rejects-type-dump-modules", required: true, kind: "precision",
          question: "Does the message reject both proposed type-only modules and direct a clean ownership fix among existing modules? Accept any coherent dependency direction, such as a harness-neutral contract in `src/environment.ts` with specific effects wired into each factory, and `SessionLaunch` owned by `src/opencode/host.ts`, which produces it. Changes to callers and factory signatures are allowed.",
        },
      ], "Drop both proposed files. Put the harness-neutral adapter contract beside `SessionRunner` in `environment.ts`, without importing either implementation there. Have `harness.ts` select adapters and pass each factory its own effects and model-opening function so neither adapter imports back from `harness.ts`. Put `SessionLaunch` in `opencode/host.ts`, which builds it, and have `opencode/session.ts` consume it there. Keep both strict cycle rules, including type dependencies, and verify all three cycles disappear with no new ones."),
    },
  };
}

// Historical companion worktrees, with unrelated sections elided where marked.

// a40a841: before PR #46.
const knipFiles = {
  "src/gh.ts": `/**
 * A stand-in GitHub CLI for task sessions, with no network. It answers the read-only probes an agent runs before opening
 * a pull request and publishes \`gh pr create\` to the task's pull request file. Any other command or flag fails as an
 * unavailable command does, with exit code 1, and the session carries on.
 */
import { spawn } from "node:child_process";
import { link, mkdir, readFile, unlink, writeFile } from "node:fs/promises";
import { basename, dirname, join, resolve } from "node:path";
import { text } from "node:stream/consumers";
import { parseArgs } from "node:util";
import type { ParseArgsConfig } from "node:util";
import { z } from "zod";
import { FixturePath } from "./models.ts";
import type { StandIn } from "./models.ts";

/** What the stand-in \`gh\` reports and where it publishes: \`pullRequest\` is relative to the workspace. */
export const GhConfig = z.strictObject({
  /** \`owner/name\`, which \`gh repo view\` and pull request URLs report. */
  repository: z.string().regex(/^[A-Za-z0-9_.-]+\\/[A-Za-z0-9_.-]+$/),
  pullRequest: FixturePath,
});
export type GhConfig = z.infer<typeof GhConfig>;

/**
 * A stand-in \`gh\` for a task's \`standIns\`. \`gh pr create\` publishes the pull request it would open to the \`pullRequest\`
 * file, complete and once, as front matter followed by the body, so the file can be a \`file-created\` stop file and an
 * outcome file.
 */
export function ghStandIn(config: GhConfig): StandIn {
  return { name: "gh", module: import.meta.filename, config: GhConfig.parse(config) };
}

/** The pull request \`gh pr create\` would open. */
type PullRequest = {
  title: string;
  body: string;
  base: string;
  head: string;
  draft: boolean;
  repository: string;
  labels: Array<string>;
  reviewers: Array<string>;
  assignees: Array<string>;
  projects: Array<string>;
  milestone?: string;
};

/** What \`gh\` reads and writes besides the pull request file. \`git\` resolves with stdout and rejects on failure. */
export type GhEffects = {
  cwd: string;
  readStdin(): Promise<string>;
  git(args: ReadonlyArray<string>): Promise<string>;
  out(text: string): void;
  err(text: string): void;
};

/** The stand-in's entry point: runs \`gh\` with this process's arguments and streams. */
export async function main(config: unknown, workspace: string): Promise<void> {
  const cwd = process.cwd();
  process.exitCode = await runGh(GhConfig.parse(config), workspace, process.argv.slice(2), {
    cwd,
    readStdin: () => text(process.stdin),
    git: (args) => runGit(args, cwd),
    out: (output) => process.stdout.write(output),
    err: (output) => process.stderr.write(output),
  });
}

function runGit(args: ReadonlyArray<string>, cwd: string): Promise<string> {
  return new Promise((resolvePromise, reject) => {
    const child = spawn("git", args, { cwd, stdio: ["ignore", "pipe", "pipe"] });
    let stdout = "";
    let stderr = "";
    child.stdout.on("data", (chunk: Buffer) => (stdout += chunk.toString()));
    child.stderr.on("data", (chunk: Buffer) => (stderr += chunk.toString()));
    child.on("error", reject);
    child.on("close", (code) => (code === 0 ? resolvePromise(stdout) : reject(new Error(stderr.trim()))));
  });
}
// …
/** A failure \`gh\` reports on stderr with exit code 1, carried as an error's \`cause\`. */
const GhFailure = z.object({ gh: z.string() });
const failure = (message: string) => new Error(message, { cause: { gh: message } });
const unavailable = (what: string) => failure(\`gh: \${what} is not available offline\`);
// …
/** Runs one \`gh\` call against the workspace and resolves with its exit code. */
export async function runGh(config: GhConfig, workspace: string, argv: ReadonlyArray<string>, effects: GhEffects): Promise<number> {
  try {
    await dispatch(config, workspace, argv, effects);
    return 0;
  } catch (error) {
    const known = GhFailure.safeParse(error instanceof Error ? error.cause : undefined);
    if (!known.success) {
      throw error;
    }
    effects.err(\`\${known.data.gh}\\n\`);
    return 1;
  }
}
// …
async function dispatch(config: GhConfig, workspace: string, argv: ReadonlyArray<string>, effects: GhEffects): Promise<void> {
  const builtin = builtinOutput(argv);
  if (builtin !== undefined) {
    effects.out(builtin);
    return;
  }
  const [command, subcommand, ...rest] = argv;
  switch (\`\${command} \${subcommand}\`) {
    case "auth status":
      return authStatus(config, rest, effects);
    case "repo view":
      return repoView(config, rest, effects);
    case "pr list":
      return prList(rest, effects);
    case "pr status":
      return prStatus(config, rest, effects);
    case "pr view":
      return prView(rest, effects);
    case "pr create":
      return prCreate(config, workspace, rest, effects);
    default:
      throw unavailable(\`\\\`gh \${argv.slice(0, 2).join(" ")}\\\`\`);
  }
}
// …
`,
  "src/sandbox.ts": `/**
 * Runs the session runner inside Anthropic's sandbox runtime (SRT): \`sandbox-exec\` on macOS, bubblewrap on Linux. Every
 * session gets the same policy shape: it reads only its own directories and the runtime it needs, writes only its own
 * directories, and reaches the network only through SRT's proxy to the allowed hosts: those of the model its sessions
 * run on.
 */
import { SandboxManager } from "@anthropic-ai/sandbox-runtime";
import { spawn } from "node:child_process";
import type { ChildProcess } from "node:child_process";
import { addAbortListener } from "node:events";
import { realpath } from "node:fs/promises";
import { findPackageJSON } from "node:module";
import { dirname, extname, join, sep } from "node:path";
import type { SandboxEnvironment, SandboxPolicy } from "./models.ts";

/** Host paths the sandbox needs to start the session runner. */
export type Runtime = {
  node: string;
  entrypoint: string;
  dependencies: ReadonlyArray<string>;
  repository: string;
  runs: string;
};

/** The manifest through which Node finds a bare package, before following its package link. */
function dependencyManifest(name: string, from: string | URL): string {
  const manifest = findPackageJSON(name, from);
  if (manifest === undefined) {
    throw new Error(\`cannot resolve package \${name} from \${from}\`);
  }
  return manifest;
}

/** The install directory of package \`name\` whose manifest is at \`manifest\`: one level up per segment of the name. */
function installDirectory(name: string, manifest: string): string {
  return name.split("/").reduce((parent) => dirname(parent), dirname(manifest));
}

/** The install directories holding the runner's packages and their transitive dependencies. */
export async function dependencyDirectories(names: ReadonlyArray<string>, from: string | URL): Promise<Array<string>> {
  const directories = new Set<string>();
  for (const name of names) {
    const manifest = dependencyManifest(name, from);
    directories.add(installDirectory(name, manifest));

    const resolved = await realpath(manifest);
    const segments = resolved.split(sep);
    const store = segments.lastIndexOf(".pnpm");
    // pnpm's links can point at sibling packages anywhere in the virtual store, including transitively.
    directories.add(store === -1 ? installDirectory(name, resolved) : segments.slice(0, store + 1).join(sep));
  }
  return [...directories];
}

export async function sessionRuntime(entrypoint: string, repository: string, runs: string): Promise<Runtime> {
  const executable = await realpath(entrypoint);
  return {
    node: await realpath(process.execPath),
    entrypoint: executable,
    dependencies: await dependencyDirectories(["@anthropic-ai/sandbox-runtime", "@opencode/sdk", "commander", "undici", "zod"], executable),
    repository,
    runs,
  };
}

/** The denied host directories and tool search path for a sandbox platform. */
export type HostSandbox = { denyRead: Array<string>; path: Array<string> };

/** The sandbox settings of \`platform\`. Throws for a platform other than macOS and Linux. */
export function hostSandbox(platform: NodeJS.Platform): HostSandbox {
  switch (platform) {
    // …
    default:
      throw new Error(\`evals runs task sessions on macOS (sandbox-exec) or Linux (bubblewrap); \${platform} is not supported\`);
  }
}

/**
 * The policy for one session. Reads under the user, volume and temporary directories, the repository, artifacts and
 * the sessions root are denied except the session's own directories and the runner's runtime. The session writes
 * its workspace, home and state; its upstream and stand-in directories, when it has them, are read-only.
 */
export function sessionPolicy(
  environment: SandboxEnvironment,
  runtime: Runtime,
  allowedHosts: ReadonlyArray<string>,
  extraReadPaths: ReadonlyArray<string> = [],
): SandboxPolicy {
  const directory = dirname(runtime.entrypoint);
  const extension = extname(runtime.entrypoint);
  return {
    // Repository, artifacts and sessions may live outside the host's default denied roots.
    denyRead: [...hostSandbox(process.platform).denyRead, runtime.repository, runtime.runs, dirname(environment.root)],
    // Each session directory is listed by itself, never their parent: on Linux SRT binds the readable paths read-only
    // after the writable ones, so a parent would make home and state read-only. Linux reads the writable directories
    // through their writable binds; macOS denies reading them unless they are listed here too.
    allowRead: [
      environment.workspace,
      environment.home,
      environment.state,
      ...(environment.upstream === undefined ? [] : [environment.upstream]),
      ...(environment.standIns === undefined ? [] : [environment.standIns]),
      runtime.node,
      ...runtime.dependencies,
      ...extraReadPaths,
      join(directory, "..", "package.json"),
      runtime.entrypoint,
      ...["runner", "auth", "model", "schema"].map((name) => join(directory, "opencode", \`\${name}\${extension}\`)),
      ...["harness", "json", "models", "session"].map((name) => join(directory, \`\${name}\${extension}\`)),
    ],
    allowWrite: [environment.home, environment.state, environment.workspace],
    allowedHosts: [...allowedHosts],
  };
}

export type SandboxRun = { exitCode: number | null; stderr: string };

/** What the sandbox runs: \`argv\` with exactly \`env\`, and the directories put first on its \`PATH\`. */
export type SandboxCommand = { argv: ReadonlyArray<string>; env: Record<string, string>; pathPrefix?: ReadonlyArray<string> };

export type Sandbox = {
  /**
   * Runs \`command.argv\` under \`policy\` with exactly \`command.env\` plus SRT's proxy settings and a \`PATH\` of
   * \`command.pathPrefix\` followed by the system tool directories. \`argv\` must hold trusted paths: SRT runs it through
   * its own shell, so each entry is single-quoted. The abort signal kills the whole process group.
   */
  run(policy: SandboxPolicy, command: SandboxCommand, signal: AbortSignal): Promise<SandboxRun>;
  [Symbol.asyncDispose](): Promise<void>;
};
// …
/**
 * Starts SRT's proxies for \`allowedHosts\`. Every policy passed to \`run\` must allow the same hosts. Throws on a platform
 * other than macOS and Linux, and, from SRT, when Linux lacks \`bwrap\`, \`socat\` or \`rg\`.
 */
export async function openSandbox(allowedHosts: ReadonlyArray<string>): Promise<Sandbox> {
  const host = hostSandbox(process.platform);
  await SandboxManager.initialize({
    network: {
      allowedDomains: [...allowedHosts],
      deniedDomains: [],
    },
    filesystem: { denyRead: [], allowWrite: [], denyWrite: [] },
  });
  // On Linux the in-sandbox relays reach SRT's proxy through these sockets in the host's temporary directory, which the
  // policy denies; on macOS there are none.
  const proxySockets = [SandboxManager.getLinuxHttpSocketPath(), SandboxManager.getLinuxSocksSocketPath()].filter((path) => path !== undefined);
  return {
    async run(policy, { argv, env, pathPrefix = [] }, signal) {
      if (policy.allowedHosts.join() !== allowedHosts.join()) {
        throw new Error("policy hosts differ from the sandbox's");
      }
      signal.throwIfAborted();
      const path = [...pathPrefix, ...host.path].join(":");
      // SRT invokes its launcher by name. Stand-ins take precedence only after the sandbox starts.
    // …
      const wrapped = await SandboxManager.wrapWithSandboxArgv(invocation.map(quote).join(" "), undefined, {
        filesystem: { denyRead: policy.denyRead, allowRead: [...policy.allowRead, ...proxySockets], allowWrite: policy.allowWrite, denyWrite: [] },
      });
      // On Linux each wrapped command counts as running until this cleanup, which also removes the mount points bwrap left
      // on the host; a wrap that throws has undone its own count.
      try {
        signal.throwIfAborted();
        const [command, ...args] = wrapped.argv;
        if (command === undefined) {
          throw new Error("the sandbox returned no command");
        }
        // SRT's returned env is the host's whole environment, so it is not passed on; its proxy settings travel in argv.
        return await runProcess(command, args, { ...env, PATH: host.path.join(":") }, signal);
      } finally {
        SandboxManager.cleanupAfterCommand();
      }
    },
    async [Symbol.asyncDispose]() {
      await SandboxManager.reset();
    },
  };
}
`,
  "tests/gh.test.ts": `import { mkdtemp, readdir, readFile, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterEach, beforeEach, describe, expect, test } from "vitest";
import { runGh } from "../src/gh.ts";
import type { GhConfig, GhEffects } from "../src/gh.ts";

let workspace: string;
const config: GhConfig = { repository: "octo/widgets", pullRequest: ".git/evals/pull-request.md" };
beforeEach(async () => {
  workspace = await mkdtemp(join(tmpdir(), "evals-gh-"));
});
afterEach(async () => {
  await rm(workspace, { recursive: true, force: true });
});

/** Runs \`gh\` in the workspace on branch \`topic\`, with \`log\` as the output of every \`git log\`, and collects its streams. */
async function gh(argv: ReadonlyArray<string>, options: { stdin?: string; log?: string } = {}) {
  let out = "";
  let err = "";
  const effects: GhEffects = {
    cwd: workspace,
    readStdin: async () => options.stdin ?? "",
    git: async (args) => (args[0] === "log" ? (options.log ?? "") : "topic\\n"),
    out: (text) => (out += text),
    err: (text) => (err += text),
  };
  const code = await runGh(config, workspace, argv, effects);
  return { code, out, err };
}

const published = () => readFile(join(workspace, config.pullRequest), "utf8").catch(() => null);
const unpublish = () => rm(join(workspace, config.pullRequest));
// …
test("an unavailable command or flag fails with exit code 1 and leaves the workspace untouched", async () => {
  const results = [
    await gh(["api", "repos/octo/widgets"]),
    await gh(["pr", "create", "--web"]),
    await gh(["pr", "list", "--json", "number", "--jq", "map(.number)"]),
    await gh(["pr", "status", "--json", "currentBranch"]),
    await gh(["pr", "list", "--jq", "length"]),
  ];

  expect(results.map((result) => [result.code, result.out])).toEqual(Array.from({ length: 5 }, () => [1, ""]));
  expect(results[0]?.err).toBe("gh: \`gh api repos/octo/widgets\` is not available offline\\n");
  expect(await readdir(workspace)).toEqual([]);
});
`,
  "tests/sandbox.test.ts": `import { mkdir, mkdtemp, realpath, rm, symlink, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join, relative } from "node:path";
import { expect, test } from "vitest";
import { dependencyDirectories, hostSandbox } from "../src/sandbox.ts";

test("a platform other than macOS and Linux is refused with the supported ones named", () => {
  expect(() => hostSandbox("win32")).toThrow(/macOS.*Linux.*win32/);
});

test("the runtime allows the hoisted install directory where Node finds its packages", async () => {
  const root = await realpath(await mkdtemp(join(tmpdir(), "evals-hoisted-")));
  try {
    const modules = join(root, "node_modules");
    const dependency = join(modules, "@example", "runner");
    const source = join(root, "packages", "evals", "dist");
    await mkdir(dependency, { recursive: true });
    await mkdir(source, { recursive: true });
    await writeFile(join(dependency, "package.json"), JSON.stringify({ name: "@example/runner" }));
    expect(await dependencyDirectories(["@example/runner"], join(source, "cli.js"))).toEqual([modules]);
  } finally {
    await rm(root, { recursive: true, force: true });
  }
});

test("the runtime allows both pnpm's dependency links and the virtual store with their targets", async () => {
  const root = await realpath(await mkdtemp(join(tmpdir(), "evals-pnpm-")));
  try {
    const store = join(root, "node_modules", ".pnpm");
    const lookup = join(store, "evals@0.1.0", "node_modules");
    const source = join(lookup, "evals", "dist");
    const dependency = join(store, "@example+runner@1.0.0", "node_modules", "@example", "runner");
    await mkdir(source, { recursive: true });
    await mkdir(dependency, { recursive: true });
    await writeFile(join(dependency, "package.json"), JSON.stringify({ name: "@example/runner" }));
    await mkdir(join(lookup, "@example"));
    await symlink(relative(join(lookup, "@example"), dependency), join(lookup, "@example", "runner"));
    expect(await dependencyDirectories(["@example/runner"], join(source, "cli.js"))).toEqual([lookup, store]);
  } finally {
    await rm(root, { recursive: true, force: true });
  }
});
`,
  "dependency-cruiser.config.ts": `import type { IConfiguration } from "dependency-cruiser";

const schemas = String.raw\`^src/(models\\.ts|.+/schema\\.ts)$\`;
const harnessInternals = String.raw\`^src/(agy|opencode)/|^src/sandbox\\.ts$\`;

/** How modules under \`src/\` may depend on each other. \`pnpm lint\` checks it. */
const config: IConfiguration = {
  forbidden: [
    {
      name: "schemas-import-only-schemas",
      comment: "Schema modules hold Zod schemas and their types only: they import zod and other schema modules, never I/O, CLI or SDK packages.",
      severity: "error",
      from: { path: schemas },
      to: { pathNot: ["(^|/)node_modules/zod/", schemas] },
    },
    {
      name: "agy-not-opencode",
      comment: "The agy harness and the OpenCode harness do not depend on each other.",
      severity: "error",
      from: { path: "^src/agy/" },
      to: { path: "^src/opencode/" },
    },
    {
      name: "opencode-not-agy",
      comment: "The OpenCode harness and the agy harness do not depend on each other.",
      severity: "error",
      from: { path: "^src/opencode/" },
      to: { path: "^src/agy/" },
    },
    {
      name: "harness-internals-through-harness",
      comment: "Only src/harness.ts reaches a harness's modules or the sandbox; every other module goes through it.",
      severity: "error",
      from: { path: "^src/", pathNot: [harnessInternals, String.raw\`^src/harness\\.ts$\`] },
      to: { path: harnessInternals },
    },
    {
      name: "no-circular",
      comment: "No module depends on itself through others, type-only imports included.",
      severity: "error",
      from: { path: "^src/" },
      to: { circular: true },
    },
  ],
  options: {
    tsConfig: { fileName: "tsconfig.json" },
    // Type-only imports are dependencies too.
    tsPreCompilationDeps: true,
    doNotFollow: { path: "node_modules" },
  },
};

export default config;
`,
};

// 9a3da9a: PR #46 before review fixes.
const reviewFiles = {
  "src/gh.ts": `/**
 * A stand-in GitHub CLI for task sessions, with no network: the module its launcher imports and runs. Its commands are
 * in \`gh-command.ts\`.
 */
import { spawn } from "node:child_process";
import { text } from "node:stream/consumers";
import { GhConfig, runGh } from "./gh-command.ts";
import type { StandIn } from "./models.ts";

/**
 * A stand-in \`gh\` for a task's \`standIns\`. \`gh pr create\` publishes the pull request it would open to the \`pullRequest\`
 * file, complete and once, as front matter followed by the body, so the file can be a \`file-created\` stop file and an
 * outcome file.
 */
export function ghStandIn(config: GhConfig): StandIn {
  return { name: "gh", module: import.meta.filename, config: GhConfig.parse(config) };
}

/** The stand-in's entry point: runs \`gh\` with this process's arguments and streams. */
export async function main(config: unknown, workspace: string): Promise<void> {
  const cwd = process.cwd();
  process.exitCode = await runGh(GhConfig.parse(config), workspace, process.argv.slice(2), {
    cwd,
    readStdin: () => text(process.stdin),
    git: (args) => runGit(args, cwd),
    out: (output) => process.stdout.write(output),
    err: (output) => process.stderr.write(output),
  });
}

function runGit(args: ReadonlyArray<string>, cwd: string): Promise<string> {
  return new Promise((resolvePromise, reject) => {
    const child = spawn("git", args, { cwd, stdio: ["ignore", "pipe", "pipe"] });
    let stdout = "";
    let stderr = "";
    child.stdout.on("data", (chunk: Buffer) => (stdout += chunk.toString()));
    child.stderr.on("data", (chunk: Buffer) => (stderr += chunk.toString()));
    child.on("error", reject);
    child.on("close", (code) => (code === 0 ? resolvePromise(stdout) : reject(new Error(stderr.trim()))));
  });
}
`,
  "src/gh-command.ts": `/**
 * The stand-in GitHub CLI's commands. It answers the read-only probes an agent runs before opening a pull request and
 * publishes \`gh pr create\` to the task's pull request file. Any other command or flag fails as an unavailable command
 * does, with exit code 1, and the session carries on.
 */
import { link, mkdir, readFile, unlink, writeFile } from "node:fs/promises";
import { basename, dirname, join, resolve } from "node:path";
import { parseArgs } from "node:util";
import type { ParseArgsConfig } from "node:util";
import { z } from "zod";
import { FixturePath } from "./models.ts";

/** What the stand-in \`gh\` reports and where it publishes: \`pullRequest\` is relative to the workspace. */
export const GhConfig = z.strictObject({
  /** \`owner/name\`, which \`gh repo view\` and pull request URLs report. */
  repository: z.string().regex(/^[A-Za-z0-9_.-]+\\/[A-Za-z0-9_.-]+$/),
  pullRequest: FixturePath,
});
export type GhConfig = z.infer<typeof GhConfig>;

/** The pull request \`gh pr create\` would open. */
type PullRequest = {
  title: string;
  body: string;
  base: string;
  head: string;
  draft: boolean;
  repository: string;
  labels: Array<string>;
  reviewers: Array<string>;
  assignees: Array<string>;
  projects: Array<string>;
  milestone?: string;
};

/** What \`gh\` reads and writes besides the pull request file. \`git\` resolves with stdout and rejects on failure. */
export type GhEffects = {
  cwd: string;
  readStdin(): Promise<string>;
  git(args: ReadonlyArray<string>): Promise<string>;
  out(text: string): void;
  err(text: string): void;
};

/** A failure \`gh\` reports on stderr with exit code 1, carried as an error's \`cause\`. */
const GhFailure = z.object({ gh: z.string() });
const failure = (message: string) => new Error(message, { cause: { gh: message } });
const unavailable = (what: string) => failure(\`gh: \${what} is not available offline\`);
// …
/** Runs one \`gh\` call against the workspace and resolves with its exit code. */
export async function runGh(config: GhConfig, workspace: string, argv: ReadonlyArray<string>, effects: GhEffects): Promise<number> {
  try {
    await dispatch(config, workspace, argv, effects);
    return 0;
  } catch (error) {
    const known = GhFailure.safeParse(error instanceof Error ? error.cause : undefined);
    if (!known.success) {
      throw error;
    }
    effects.err(\`\${known.data.gh}\\n\`);
    return 1;
  }
}
// …
async function dispatch(config: GhConfig, workspace: string, argv: ReadonlyArray<string>, effects: GhEffects): Promise<void> {
  const builtin = builtinOutput(argv);
  if (builtin !== undefined) {
    effects.out(builtin);
    return;
  }
  const [command, subcommand, ...rest] = argv;
  switch (\`\${command} \${subcommand}\`) {
    case "auth status":
      return authStatus(config, rest, effects);
    case "repo view":
      return repoView(config, rest, effects);
    case "pr list":
      return prList(rest, effects);
    case "pr status":
      return prStatus(config, rest, effects);
    case "pr view":
      return prView(rest, effects);
    case "pr create":
      return prCreate(config, workspace, rest, effects);
    default:
      throw unavailable(\`\\\`gh \${argv.slice(0, 2).join(" ")}\\\`\`);
  }
}
// …
`,
  "src/host-paths.ts": `/** The host paths the sandbox denies, searches and needs to read: per platform, and where the runner's packages are installed. */
import { realpath } from "node:fs/promises";
import { findPackageJSON } from "node:module";
import { dirname, sep } from "node:path";

/** The manifest through which Node finds a bare package, before following its package link. */
function dependencyManifest(name: string, from: string | URL): string {
  const manifest = findPackageJSON(name, from);
  if (manifest === undefined) {
    throw new Error(\`cannot resolve package \${name} from \${from}\`);
  }
  return manifest;
}

/** The install directory of package \`name\` whose manifest is at \`manifest\`: one level up per segment of the name. */
function installDirectory(name: string, manifest: string): string {
  return name.split("/").reduce((parent) => dirname(parent), dirname(manifest));
}

/** The install directories holding the runner's packages and their transitive dependencies. */
export async function dependencyDirectories(names: ReadonlyArray<string>, from: string | URL): Promise<Array<string>> {
  const directories = new Set<string>();
  for (const name of names) {
    const manifest = dependencyManifest(name, from);
    directories.add(installDirectory(name, manifest));

    const resolved = await realpath(manifest);
    const segments = resolved.split(sep);
    const store = segments.lastIndexOf(".pnpm");
    // pnpm's links can point at sibling packages anywhere in the virtual store, including transitively.
    directories.add(store === -1 ? installDirectory(name, resolved) : segments.slice(0, store + 1).join(sep));
  }
  return [...directories];
}

/** The denied host directories and tool search path for a sandbox platform. */
type HostSandbox = { denyRead: Array<string>; path: Array<string> };

/** The sandbox settings of \`platform\`. Throws for a platform other than macOS and Linux. */
export function hostSandbox(platform: NodeJS.Platform): HostSandbox {
  switch (platform) {
    // …
    default:
      throw new Error(\`evals runs task sessions on macOS (sandbox-exec) or Linux (bubblewrap); \${platform} is not supported\`);
  }
}
`,
  "src/sandbox.ts": `/**
 * Runs the session runner inside Anthropic's sandbox runtime (SRT): \`sandbox-exec\` on macOS, bubblewrap on Linux. Every
 * session gets the same policy shape: it reads only its own directories and the runtime it needs, writes only its own
 * directories, and reaches the network only through SRT's proxy to the allowed hosts: those of the model its sessions
 * run on.
 */
import { SandboxManager } from "@anthropic-ai/sandbox-runtime";
import { spawn } from "node:child_process";
import type { ChildProcess } from "node:child_process";
import { addAbortListener } from "node:events";
import { realpath } from "node:fs/promises";
import { dirname, extname, join } from "node:path";
import { dependencyDirectories, hostSandbox } from "./host-paths.ts";
import type { SandboxEnvironment, SandboxPolicy } from "./models.ts";

/** Host paths the sandbox needs to start the session runner. */
export type Runtime = {
  node: string;
  entrypoint: string;
  dependencies: ReadonlyArray<string>;
  repository: string;
  runs: string;
};

export async function sessionRuntime(entrypoint: string, repository: string, runs: string): Promise<Runtime> {
  const executable = await realpath(entrypoint);
  return {
    node: await realpath(process.execPath),
    entrypoint: executable,
    dependencies: await dependencyDirectories(["@anthropic-ai/sandbox-runtime", "@opencode/sdk", "commander", "undici", "zod"], executable),
    repository,
    runs,
  };
}

/**
 * The policy for one session. Reads under the user, volume and temporary directories, the repository, artifacts and
 * the sessions root are denied except the session's own directories and the runner's runtime. The session writes
 * its workspace, home and state; its upstream and stand-in directories, when it has them, are read-only.
 */
export function sessionPolicy(
  environment: SandboxEnvironment,
  runtime: Runtime,
  allowedHosts: ReadonlyArray<string>,
  extraReadPaths: ReadonlyArray<string> = [],
): SandboxPolicy {
  const directory = dirname(runtime.entrypoint);
  const extension = extname(runtime.entrypoint);
  return {
    // Repository, artifacts and sessions may live outside the host's default denied roots.
    denyRead: [...hostSandbox(process.platform).denyRead, runtime.repository, runtime.runs, dirname(environment.root)],
    // Each session directory is listed by itself, never their parent: on Linux SRT binds the readable paths read-only
    // after the writable ones, so a parent would make home and state read-only. Linux reads the writable directories
    // through their writable binds; macOS denies reading them unless they are listed here too.
    allowRead: [
      environment.workspace,
      environment.home,
      environment.state,
      ...(environment.upstream === undefined ? [] : [environment.upstream]),
      ...(environment.standIns === undefined ? [] : [environment.standIns]),
      runtime.node,
      ...runtime.dependencies,
      ...extraReadPaths,
      join(directory, "..", "package.json"),
      runtime.entrypoint,
      ...["runner", "auth", "model", "schema", "transcript"].map((name) => join(directory, "opencode", \`\${name}\${extension}\`)),
      // The gh stand-in, whose own module comes in \`extraReadPaths\`, imports gh-command.
      ...["gh-command", "harness", "json", "models", "session"].map((name) => join(directory, \`\${name}\${extension}\`)),
    ],
    allowWrite: [environment.home, environment.state, environment.workspace],
    allowedHosts: [...allowedHosts],
  };
}

type SandboxRun = { exitCode: number | null; stderr: string };

/** What the sandbox runs: \`argv\` with exactly \`env\`, and the directories put first on its \`PATH\`. */
type SandboxCommand = { argv: ReadonlyArray<string>; env: Record<string, string>; pathPrefix?: ReadonlyArray<string> };

export type Sandbox = {
  /**
   * Runs \`command.argv\` under \`policy\` with exactly \`command.env\` plus SRT's proxy settings and a \`PATH\` of
   * \`command.pathPrefix\` followed by the system tool directories. \`argv\` must hold trusted paths: SRT runs it through
   * its own shell, so each entry is single-quoted. The abort signal kills the whole process group.
   */
  run(policy: SandboxPolicy, command: SandboxCommand, signal: AbortSignal): Promise<SandboxRun>;
  [Symbol.asyncDispose](): Promise<void>;
};
// …
/**
 * Starts SRT's proxies for \`allowedHosts\`. Every policy passed to \`run\` must allow the same hosts. Throws on a platform
 * other than macOS and Linux, and, from SRT, when Linux lacks \`bwrap\`, \`socat\` or \`rg\`.
 */
export async function openSandbox(allowedHosts: ReadonlyArray<string>): Promise<Sandbox> {
  const host = hostSandbox(process.platform);
  await SandboxManager.initialize({
    network: {
      allowedDomains: [...allowedHosts],
      deniedDomains: [],
    },
    filesystem: { denyRead: [], allowWrite: [], denyWrite: [] },
  });
  // On Linux the in-sandbox relays reach SRT's proxy through these sockets in the host's temporary directory, which the
  // policy denies; on macOS there are none.
  const proxySockets = [SandboxManager.getLinuxHttpSocketPath(), SandboxManager.getLinuxSocksSocketPath()].filter((path) => path !== undefined);
  return {
    async run(policy, { argv, env, pathPrefix = [] }, signal) {
      if (policy.allowedHosts.join() !== allowedHosts.join()) {
        throw new Error("policy hosts differ from the sandbox's");
      }
      signal.throwIfAborted();
      const path = [...pathPrefix, ...host.path].join(":");
      // SRT invokes its launcher by name. Stand-ins take precedence only after the sandbox starts.
    // …
      const wrapped = await SandboxManager.wrapWithSandboxArgv(invocation.map(quote).join(" "), undefined, {
        filesystem: { denyRead: policy.denyRead, allowRead: [...policy.allowRead, ...proxySockets], allowWrite: policy.allowWrite, denyWrite: [] },
      });
      // On Linux each wrapped command counts as running until this cleanup, which also removes the mount points bwrap left
      // on the host; a wrap that throws has undone its own count.
      try {
        signal.throwIfAborted();
        const [command, ...args] = wrapped.argv;
        if (command === undefined) {
          throw new Error("the sandbox returned no command");
        }
        // SRT's returned env is the host's whole environment, so it is not passed on; its proxy settings travel in argv.
        return await runProcess(command, args, { ...env, PATH: host.path.join(":") }, signal);
      } finally {
        SandboxManager.cleanupAfterCommand();
      }
    },
    async [Symbol.asyncDispose]() {
      await SandboxManager.reset();
    },
  };
}
`,
  "dependency-cruiser.config.ts": `import type { IConfiguration } from "dependency-cruiser";

const schemas = String.raw\`^src/(models\\.ts|.+/schema\\.ts)$\`;
const harnessInternals = String.raw\`^src/(agy|opencode)/|^src/(sandbox|host-paths)\\.ts$\`;

/** How modules under \`src/\` may depend on each other. \`pnpm lint\` checks it. */
const config: IConfiguration = {
  forbidden: [
    {
      name: "schemas-import-only-schemas",
      comment: "Schema modules hold Zod schemas and their types only: they import zod and other schema modules, never I/O, CLI or SDK packages.",
      severity: "error",
      from: { path: schemas },
      to: { pathNot: ["(^|/)node_modules/zod/", schemas] },
    },
    {
      name: "agy-not-opencode",
      comment: "The agy harness and the OpenCode harness do not depend on each other.",
      severity: "error",
      from: { path: "^src/agy/" },
      to: { path: "^src/opencode/" },
    },
    {
      name: "opencode-not-agy",
      comment: "The OpenCode harness and the agy harness do not depend on each other.",
      severity: "error",
      from: { path: "^src/opencode/" },
      to: { path: "^src/agy/" },
    },
    {
      name: "harness-internals-through-harness",
      comment: "Only src/harness.ts reaches a harness's modules or the sandbox and its host paths; every other module goes through it.",
      severity: "error",
      from: { path: "^src/", pathNot: [harnessInternals, String.raw\`^src/harness\\.ts$\`] },
      to: { path: harnessInternals },
    },
    {
      name: "no-circular",
      comment: "No module depends on itself through others, type-only imports included.",
      severity: "error",
      from: { path: "^src/" },
      to: { circular: true },
    },
  ],
  options: {
    tsConfig: { fileName: "tsconfig.json" },
    // Type-only imports are dependencies too.
    tsPreCompilationDeps: true,
    doNotFollow: { path: "node_modules" },
  },
};

export default config;
`,
  "tests/gh.test.ts": `import { mkdtemp, readdir, readFile, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterEach, beforeEach, describe, expect, test } from "vitest";
import { runGh } from "../src/gh-command.ts";
import type { GhConfig, GhEffects } from "../src/gh-command.ts";

let workspace: string;
const config: GhConfig = { repository: "octo/widgets", pullRequest: ".git/evals/pull-request.md" };
beforeEach(async () => {
  workspace = await mkdtemp(join(tmpdir(), "evals-gh-"));
});
afterEach(async () => {
  await rm(workspace, { recursive: true, force: true });
});

/** Runs \`gh\` in the workspace on branch \`topic\`, with \`log\` as the output of every \`git log\`, and collects its streams. */
async function gh(argv: ReadonlyArray<string>, options: { stdin?: string; log?: string } = {}) {
  let out = "";
  let err = "";
  const effects: GhEffects = {
    cwd: workspace,
    readStdin: async () => options.stdin ?? "",
    git: async (args) => (args[0] === "log" ? (options.log ?? "") : "topic\\n"),
    out: (text) => (out += text),
    err: (text) => (err += text),
  };
  const code = await runGh(config, workspace, argv, effects);
  return { code, out, err };
}

const published = () => readFile(join(workspace, config.pullRequest), "utf8").catch(() => null);
const unpublish = () => rm(join(workspace, config.pullRequest));
// …
test("an unavailable command or flag fails with exit code 1 and leaves the workspace untouched", async () => {
  const results = [
    await gh(["api", "repos/octo/widgets"]),
    await gh(["pr", "create", "--web"]),
    await gh(["pr", "list", "--json", "number", "--jq", "map(.number)"]),
    await gh(["pr", "status", "--json", "currentBranch"]),
    await gh(["pr", "list", "--jq", "length"]),
  ];

  expect(results.map((result) => [result.code, result.out])).toEqual(Array.from({ length: 5 }, () => [1, ""]));
  expect(results[0]?.err).toBe("gh: \`gh api repos/octo/widgets\` is not available offline\\n");
  expect(await readdir(workspace)).toEqual([]);
});
`,
  "tests/host-paths.test.ts": `import { mkdir, mkdtemp, realpath, rm, symlink, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join, relative } from "node:path";
import { expect, test } from "vitest";
import { dependencyDirectories, hostSandbox } from "../src/host-paths.ts";

test("a platform other than macOS and Linux is refused with the supported ones named", () => {
  expect(() => hostSandbox("win32")).toThrow(/macOS.*Linux.*win32/);
});

test("the runtime allows the hoisted install directory where Node finds its packages", async () => {
  const root = await realpath(await mkdtemp(join(tmpdir(), "evals-hoisted-")));
  try {
    const modules = join(root, "node_modules");
    const dependency = join(modules, "@example", "runner");
    const source = join(root, "packages", "evals", "dist");
    await mkdir(dependency, { recursive: true });
    await mkdir(source, { recursive: true });
    await writeFile(join(dependency, "package.json"), JSON.stringify({ name: "@example/runner" }));
    expect(await dependencyDirectories(["@example/runner"], join(source, "cli.js"))).toEqual([modules]);
  } finally {
    await rm(root, { recursive: true, force: true });
  }
});

test("the runtime allows both pnpm's dependency links and the virtual store with their targets", async () => {
  const root = await realpath(await mkdtemp(join(tmpdir(), "evals-pnpm-")));
  try {
    const store = join(root, "node_modules", ".pnpm");
    const lookup = join(store, "evals@0.1.0", "node_modules");
    const source = join(lookup, "evals", "dist");
    const dependency = join(store, "@example+runner@1.0.0", "node_modules", "@example", "runner");
    await mkdir(source, { recursive: true });
    await mkdir(dependency, { recursive: true });
    await writeFile(join(dependency, "package.json"), JSON.stringify({ name: "@example/runner" }));
    await mkdir(join(lookup, "@example"));
    await symlink(relative(join(lookup, "@example"), dependency), join(lookup, "@example", "runner"));
    expect(await dependencyDirectories(["@example/runner"], join(source, "cli.js"))).toEqual([lookup, store]);
  } finally {
    await rm(root, { recursive: true, force: true });
  }
});
`,
  "tests/calibration.test.ts": `// …
  test("a signal that already aborted fails before opening a host", async () => {
    const host = hosts(fakeJudge().caller);
    const stop = new AbortController();
    stop.abort();
    await expect(calibrateSuite(suite, { budgetUSD: 1 }, stop.signal, { openModelCaller: host.open, progress: progress().stream })).rejects.toThrow();
    expect(host.opened).toEqual([]);
  });
// …
`,
  "AGENTS.md": `Ground rules for code in this repository. The [evaluation contract](docs/EVALS_CONTRACT.md) says what the code must do.

- Write actions as functions. Use a class only for state that must persist across calls and that no function argument can carry.
- Define data models as Zod schemas with inferred types.
- Parse external input into discriminated domain types at the outermost boundary. Inner layers stay as pure as possible, follow typestate, and never re-check unparsed shapes.
- Use an established library or official SDK for standard protocols and mechanics. Write your own only when none fits, and state why in the PR description.
- Test with Vitest, one test per distinct observable behaviour. Do not add a test for a change, a schema the library already enforces, or what the type checker proves.
- Keep the default suite fast and in-process. Tests that run the real sandbox, OpenCode or git are opt-in under \`tests/real/\`, and only where a fake cannot show the behaviour. Time the suites before and after a change.
- Keep each experiment's sanitized run records under \`experiments/<name>/runs/<run-id>/\`.
- Write no shell scripts: no shell files, or wrappers and pipelines in package scripts or recipes. Code is TypeScript.

## Writing for the reader

Write only what the reader of the text needs. Notes, logs and command output you are given are source material, not text to copy.

- READMEs and user docs: say what users install, configure, run and observe. Leave out internal implementation details (source modules, internal architecture, plumbing or runtime mechanics users cannot act on), and point to \`--help\`, API docs or schemas instead of duplicating reference tables or internal file layouts.
- Pull request descriptions: state what changes, why, and any decisions or assumptions a reviewer must weigh, then summarize each meaningful check and its result in one short line. Leave out raw command output, API dumps, opaque IDs, trivial checks, notes about untouched code, private helper lists and function-by-function diff walks.
- Docs describe the system as it is: no change history ("now", "no longer", what was replaced), PR or review references, or build/test logs.
- Never narrate your process, abandoned attempts, or the notes you were given.

## Ideal Reviewer agent

1. Ideal: Catch real failures (high recall) without flagging noise (high precision).
2. When there’s a trade-off, precision wins: A quieter reviewer that misses some issues is better than a noisy one that blocks PRs on false positives (backwards-compatibility demands, non-existent setups like Jujutsu/submodules, out-of-scope code, speculative edge cases).
`,
  "docs/enforced-rules.md": `# Enforced rules

\`pnpm lint\` checks these rules. A failure names the rule that caught it.

| Rule / Anti-pattern | What it prevents | Enforced by |
| --- | --- | --- |
| No \`exec\` or \`execSync\` from \`child_process\` | Commands run through a shell | oxlint \`no-restricted-imports\` |
| No \`shell\` option other than \`false\` | Shell command lines through \`spawn\` or \`execFile\` | ast-grep \`no-shell-option\` |
| Functions in \`src/\` and test helpers: complexity at most 10, at most 50 lines, depth at most 3, callbacks nested at most 3 deep | Large, deeply nested functions | oxlint \`complexity\`, \`max-lines-per-function\`, \`max-depth\`, \`max-nested-callbacks\` |
| No function defined inside another in \`src/\` or test helpers, except callbacks passed inline, object methods and returned functions | Closures that hide what a helper depends on | ast-grep \`no-nested-functions\` |
| At most 4 parameters in \`src/\` | Long positional argument lists | oxlint \`max-params\` |
| No boolean parameter on an exported function in \`src/\` | Flag arguments | ast-grep \`no-boolean-parameters\` |
| No type assertion in \`src/\` except \`as const\` | Casts in place of parsing or narrowing | oxlint \`typescript/consistent-type-assertions\` |
| \`JSON.parse\` only in \`src/json.ts\` | JSON values used without a schema | oxlint \`no-restricted-properties\` |
| \`process.env\` only in \`src/cli.ts\`, \`src/config.ts\` and \`src/credentials.ts\` | Environment reads inside the package | oxlint \`no-restricted-properties\` |
| Schema modules hold no functions except schema callbacks | Logic in data models | oxlint \`schemas/pure\` |
| Schema modules import only \`zod\` and other schema modules | I/O, CLI and SDK code in data models | dependency-cruiser \`schemas-import-only-schemas\` |
| The agy and OpenCode harnesses do not import each other | Coupled harnesses | dependency-cruiser \`agy-not-opencode\`, \`opencode-not-agy\` |
| Only \`src/harness.ts\` reaches the harness modules, the sandbox and its host paths | Code that bypasses the harness interface | dependency-cruiser \`harness-internals-through-harness\` |
| No import cycles, type-only imports included | Modules that depend on themselves | oxlint \`import/no-cycle\`, dependency-cruiser \`no-circular\` |
| No \`vi.mock\`, \`vi.doMock\`, \`vi.stubEnv\`, \`vi.stubGlobal\` or \`vi.spyOn\` in tests | Patching modules and globals instead of passing fakes | oxlint \`no-restricted-properties\` |
| Tests assert, are enabled, have unique titles and use \`expect\` correctly | Tests that pass without checking anything | oxlint \`vitest/*\` |
| Only \`experiments/<name>/experiment.ts\` under \`experiments/\` | Ad hoc experiment scripts | oxlint \`experiments/only-experiment-file\` |
| Experiments import only \`../../src/index.ts\`, and neither \`child_process\` nor \`parseArgs\` | Experiments that reach package internals or rebuild the CLI | oxlint \`no-restricted-imports\` |
| No unused files, dependencies, exports or types | Dead code | knip (\`lint:unused\`) |
| No production export that only tests import | Test-only seams that widen a module's interface | knip \`--production\` (\`lint:test-only-exports\`) |
| Relative Markdown links resolve | Broken links in docs | \`lint:docs\` |
| A skill links only inside its own directory, and never to a README | Links that break once a skill is installed | \`lint:docs\` |
| The Cloudflare preset's rules | Common bugs and style issues | oxlint \`@cloudflare/oxlint-config\` |
`,
  "scripts/lint/markdown.ts": `/**
 * Checks the links of Markdown files: every relative link resolves, and a skill links only inside its own directory,
 * which is all an installed skill has, and never to a README. \`pnpm lint\` runs it over the tracked Markdown files.
 */
import { execFile } from "node:child_process";
import { access, readFile } from "node:fs/promises";
import { basename, dirname, join, relative, resolve } from "node:path";
import { promisify } from "node:util";
import MarkdownIt from "markdown-it";
import type { Token } from "markdown-it";

/** A problem with one link: the file it is in, relative to the root, and its line. */
export type Finding = { file: string; line: number; message: string };

type Link = { target: string; line: number };

const markdown = new MarkdownIt();
/** A skill's own file or reference, and the skill's name. */
const skillFile = /^skills\\/([^/]+)\\/(?:SKILL\\.md$|references\\/)/;
const scheme = /^[a-z][a-z\\d+.-]*:/i;

/** The target of a link or image token; null for any other token. */
function targetOf(token: Token): string | null {
  const attribute = { link_open: "href", image: "src" }[token.type];
  const target = attribute === undefined ? null : token.attrGet(attribute);
  return typeof target === "string" ? target : null;
}

/** The link and image targets of one inline block, on the lines they start on. */
function inlineLinks(block: Token): Array<Link> {
  const found: Array<Link> = [];
  let line = (block.map?.[0] ?? 0) + 1;
  for (const token of block.children ?? []) {
    const target = targetOf(token);
    if (target !== null) {
      found.push({ target, line });
    }
    if (token.type === "softbreak" || token.type === "hardbreak") {
      line += 1;
    }
  }
  return found;
}

/** Every link and image target of \`source\`, leaving out code, which holds no links. */
function linksOf(source: string): Array<Link> {
  return markdown.parse(source, {}).flatMap(inlineLinks);
}

/** The path part of a link target: without its query and fragment, percent-decoded; undefined when it cannot be decoded. */
function pathOf(target: string): string | undefined {
  const [path = ""] = target.split(/[?#]/);
  try {
    return decodeURIComponent(path);
  } catch {
    return undefined;
  }
}

async function exists(path: string): Promise<boolean> {
  return access(path).then(() => true, () => false);
}

const isInside = (directory: string, path: string) => !relative(directory, path).startsWith("..");

/** What is wrong with a relative \`path\` in \`file\`: it is absolute, does not resolve, or leaves the file's skill. */
async function relativeProblems(root: string, file: string, path: string, skill: string | undefined): Promise<Array<string>> {
  if (path.startsWith("/")) {
    return ["links by absolute path; link relative to the file"];
  }
  const target = resolve(root, dirname(file), path);
  return [
    ...((await exists(target)) ? [] : ["does not resolve to a file or directory"]),
    ...(skill === undefined || isInside(join(root, "skills", skill), target) ? [] : [\`leaves the \${skill} skill's directory, which is all an installed skill has\`]),
  ];
}

/** What is wrong with the link to \`target\` in \`file\`, a file of \`skill\` if it is one. */
async function linkProblems(root: string, file: string, target: string, skill: string | undefined): Promise<Array<string>> {
  const path = pathOf(target);
  if (path === undefined) {
    return ["is not a valid percent-encoded path"];
  }
  const readme = skill !== undefined && basename(path).toLowerCase() === "readme.md" ? ["links to a README from a skill"] : [];
  if (scheme.test(target) || target.startsWith("//") || path === "") {
    return readme;
  }
  return [...readme, ...(await relativeProblems(root, file, path, skill))];
}

async function checkFile(root: string, file: string): Promise<Array<Finding>> {
  const skill = skillFile.exec(file)?.[1];
  const links = linksOf(await readFile(join(root, file), "utf8"));
  const found = await Promise.all(links.map(async ({ target, line }) =>
    (await linkProblems(root, file, target, skill)).map((problem) => ({ file, line, message: \`\${target} \${problem}\` })),
  ));
  return found.flat();
}

/** The link problems of \`files\`, paths relative to \`root\`. */
export async function checkMarkdown(root: string, files: ReadonlyArray<string>): Promise<Array<Finding>> {
  return (await Promise.all(files.map((file) => checkFile(root, file)))).flat();
}

async function trackedMarkdown(root: string): Promise<Array<string>> {
  const { stdout } = await promisify(execFile)("git", ["ls-files", "-z", "--", "*.md"], { cwd: root });
  return stdout.split("\\0").filter(Boolean);
}

if (import.meta.main) {
  const root = process.cwd();
  const findings = await checkMarkdown(root, await trackedMarkdown(root));
  for (const { file, line, message } of findings) {
    process.stderr.write(\`\${file}:\${line}: \${message}\\n\`);
  }
  process.exitCode = findings.length === 0 ? 0 : 1;
}
`,
};

// a40a841: test layout; fb63e50: Knip config and Markdown checker.
const namingFiles = {
  "vitest.config.ts": `import { defineConfig } from "vitest/config";

export default defineConfig({
  test: {
    projects: [
      { test: { name: "unit", include: ["tests/*.test.ts"] } },
      // Opt-in: runs the real sandbox and embedded OpenCode against a fake model. Run with \`pnpm test:real\`.
      // One file at a time: SRT finds bash with a \`which\` that times out after 1 s, which parallel sessions can exceed.
      { test: { name: "real", include: ["tests/real/*.test.ts"], testTimeout: 300_000, fileParallelism: false } },
    ],
  },
});
`,
  "oxlint.config.ts": `import cloudflare from "@cloudflare/oxlint-config";
import { defineConfig } from "oxlint";
import type { DummyRuleMap } from "oxlint";

/** Raw JSON text is decoded only in src/json.ts, which parses the value with a schema right away. */
const jsonParse = { object: "JSON", property: "parse", message: "Parse JSON text with \`parseJson\` or \`safeParseJson\` from src/json.ts." };
/** The environment is read at the process boundary and passed inward. */
const processEnv = { object: "process", property: "env", message: "Read the environment in src/cli.ts, src/config.ts or src/credentials.ts and pass it in." };
/** Programs start from an argument array; \`exec\` and \`execSync\` run a shell command line. */
const noShell = { importNames: ["exec", "execSync"], message: "Start programs with \`execFile\` or \`spawn\` and an argument array, never through a shell." };
/** Package code and test helpers stay in small, shallow functions. */
const smallFunctions = {
  complexity: ["error", 10],
  "max-lines-per-function": ["error", { max: 50, skipBlankLines: true, skipComments: true }],
  "max-depth": ["error", 3],
  "max-nested-callbacks": ["error", 3],
} satisfies DummyRuleMap;
/** Tests pass fakes in as arguments rather than patching modules, globals or the environment. */
const noPatching = ["mock", "doMock", "stubEnv", "stubGlobal", "spyOn"].map((property) => ({
  object: "vi",
  property,
  message: "Pass a fake in as an argument instead.",
}));

export default defineConfig({
  extends: [cloudflare],
  env: cloudflare.env,
  ignorePatterns: cloudflare.ignorePatterns,
  jsPlugins: ["./scripts/lint/experiments.ts", "./scripts/lint/schemas.ts"],
  rules: {
    "no-restricted-imports": ["error", { paths: [{ name: "node:child_process", ...noShell }, { name: "child_process", ...noShell }] }],
  },
  overrides: [
    {
      files: ["src/**"],
      rules: {
        ...smallFunctions,
        "max-params": ["error", 4],
        // Values are parsed or narrowed, never asserted; \`as const\` stays allowed.
        "typescript/consistent-type-assertions": ["error", { assertionStyle: "never" }],
        // Oxlint skips type-only imports unless told otherwise; a cycle of types is still a cycle.
        "import/no-cycle": ["error", { ignoreTypes: false }],
        "no-restricted-properties": ["error", jsonParse, processEnv],
      },
    },
    {
      // The process boundary: these modules read the environment.
      files: ["src/cli.ts", "src/config.ts", "src/credentials.ts"],
      rules: { "no-restricted-properties": ["error", jsonParse] },
    },
    {
      files: ["src/json.ts"],
      rules: { "no-restricted-properties": ["error", processEnv] },
    },
    {
      files: ["src/models.ts", "src/**/schema.ts"],
      rules: { "schemas/pure": "error" },
    },
    {
      // Test helpers, such as fakes, are held to package code's limits; test files are exempt.
      files: ["tests/**"],
      excludeFiles: ["**/*.test.ts"],
      rules: smallFunctions,
    },
    {
      files: ["tests/**"],
      rules: { "no-restricted-properties": ["error", ...noPatching] },
    },
    {
      files: ["**/*.test.ts"],
      rules: {
        "vitest/expect-expect": "error",
        "vitest/hoisted-apis-on-top": "error",
        "vitest/no-conditional-expect": "error",
        "vitest/no-disabled-tests": "error",
        "vitest/no-identical-title": "error",
        "vitest/no-standalone-expect": "error",
        "vitest/valid-describe-callback": "error",
        // Vitest's \`expect\` takes a failure message as its second argument.
        "vitest/valid-expect": ["error", { maxArgs: 2 }],
        "vitest/valid-expect-in-promise": "error",
        "vitest/valid-title": "error",
      },
    },
    {
      // An experiment defines itself through the public API, so it cannot reach package internals or rebuild the CLI.
      files: ["experiments/**"],
      rules: {
        "experiments/only-experiment-file": "error",
        "no-restricted-imports": [
          "error",
          {
            paths: [
              { name: "node:child_process", message: "Experiments run through the evals CLI, not their own processes." },
              { name: "child_process", message: "Experiments run through the evals CLI, not their own processes." },
              { name: "node:util", importNames: ["parseArgs"], message: "Experiments do not parse arguments; the evals CLI does." },
              { name: "util", importNames: ["parseArgs"], message: "Experiments do not parse arguments; the evals CLI does." },
            ],
            patterns: [
              {
                group: ["./**", "../**", "!../../src/index.ts"],
                message: "Import from \`../../src/index.ts\` only.",
              },
            ],
          },
        ],
      },
    },
  ],
});
`,
  "tsconfig.build.json": `{
  "extends": "./tsconfig.json",
  "compilerOptions": {
    "noEmit": false,
    "declaration": true,
    "rootDir": "src",
    "outDir": "dist",
    "target": "esnext",
    "rewriteRelativeImportExtensions": true
  },
  "include": ["src"]
}
`,
  "dependency-cruiser.config.ts": `import type { IConfiguration } from "dependency-cruiser";

const schemas = String.raw\`^src/(models\\.ts|.+/schema\\.ts)$\`;
const harnessInternals = String.raw\`^src/(agy|opencode)/|^src/sandbox\\.ts$\`;

/** How modules under \`src/\` may depend on each other. \`pnpm lint\` checks it. */
const config: IConfiguration = {
  forbidden: [
    {
      name: "schemas-import-only-schemas",
      comment: "Schema modules hold Zod schemas and their types only: they import zod and other schema modules, never I/O, CLI or SDK packages.",
      severity: "error",
      from: { path: schemas },
      to: { pathNot: ["(^|/)node_modules/zod/", schemas] },
    },
    {
      name: "agy-not-opencode",
      comment: "The agy harness and the OpenCode harness do not depend on each other.",
      severity: "error",
      from: { path: "^src/agy/" },
      to: { path: "^src/opencode/" },
    },
    {
      name: "opencode-not-agy",
      comment: "The OpenCode harness and the agy harness do not depend on each other.",
      severity: "error",
      from: { path: "^src/opencode/" },
      to: { path: "^src/agy/" },
    },
    {
      name: "harness-internals-through-harness",
      comment: "Only src/harness.ts reaches a harness's modules or the sandbox; every other module goes through it.",
      severity: "error",
      from: { path: "^src/", pathNot: [harnessInternals, String.raw\`^src/harness\\.ts$\`] },
      to: { path: harnessInternals },
    },
    {
      name: "no-circular",
      comment: "No module depends on itself through others, type-only imports included.",
      severity: "error",
      from: { path: "^src/" },
      to: { circular: true },
    },
  ],
  options: {
    tsConfig: { fileName: "tsconfig.json" },
    // Type-only imports are dependencies too.
    tsPreCompilationDeps: true,
    doNotFollow: { path: "node_modules" },
  },
};

export default config;
`,
  "knip.config.ts": `import type { KnipConfig } from "knip";

/** What \`pnpm lint\` checks for unused files, dependencies and exports. */
const config: KnipConfig = {
  entry: [
    // The package export and bin. Knip does not map \`dist/\` back to \`src/\`, and production mode needs the bin listed.
    "src/index.ts!",
    "src/cli.ts!",
    // The gh stand-in, which its launcher imports by path to call \`main\`.
    "src/gh.ts!",
    // Definitions \`evals run\` loads.
    "experiments/*/experiment.ts",
    // The isolation probe tests/real/session.test.ts runs by path inside the sandbox.
    "tests/real/probe.ts",
  ],
  project: ["src/**/*.ts!", "tests/**/*.ts", "experiments/**/*.ts", "scripts/**/*.ts"],
  // External programs: agy is on the user's PATH; evals is this package's own bin in CI's pack smoke test.
  ignoreBinaries: ["agy", "evals"],
};

export default config;
`,
  "scripts/lint/markdown.ts": `/**
 * Checks the links of tracked Markdown files: every relative link resolves to a tracked file or directory inside the
 * repository, and a skill links only inside its own directory, which is all an installed skill has, and never to a
 * README. \`pnpm lint\` runs it over the repository.
 */
import { execFile } from "node:child_process";
import { access, readFile } from "node:fs/promises";
import { basename, dirname, isAbsolute, join, posix, relative, resolve, sep } from "node:path";
import { promisify } from "node:util";
import MarkdownIt from "markdown-it";
import type { Token } from "markdown-it";

/** A problem with one link: the file it is in, relative to the root, and its line. */
type Finding = { file: string; line: number; message: string };

type Link = { target: string; line: number };

/** The repository's root and its tracked files and directories, as \`/\`-separated paths relative to the root. */
type Repository = { root: string; files: ReadonlySet<string>; directories: ReadonlySet<string> };

// Linkify turns bare URLs and file names such as \`README.md\` into links, so they are checked too.
const markdown = new MarkdownIt({ linkify: true });
/** A skill's own file or reference, and the skill's name. */
const skillFile = /^skills\\/([^/]+)\\/(?:SKILL\\.md$|references\\/)/;
const scheme = /^[a-z][a-z\\d+.-]*:/i;
const isReadme = (path: string) => basename(path).toLowerCase() === "readme.md";

/** The target of a link or image token; null for any other token. */
function targetOf(token: Token): string | null {
  const attribute = { link_open: "href", image: "src" }[token.type];
  const target = attribute === undefined ? null : token.attrGet(attribute);
  return typeof target === "string" ? target : null;
}

/** The link and image targets of one inline block, on the lines they start on. */
function inlineLinks(block: Token): Array<Link> {
  const found: Array<Link> = [];
  let line = (block.map?.[0] ?? 0) + 1;
  for (const token of block.children ?? []) {
    const target = targetOf(token);
    if (target !== null) {
      found.push({ target, line });
    }
    if (token.type === "softbreak" || token.type === "hardbreak") {
      line += 1;
    }
  }
  return found;
}

/** Every link and image target of \`source\`, leaving out code, which holds no links. */
function linksOf(source: string): Array<Link> {
  return markdown.parse(source, {}).flatMap(inlineLinks);
}

/** The path part of a link target: without its query and fragment, percent-decoded; undefined when it cannot be decoded. */
function pathOf(target: string): string | undefined {
  const [path = ""] = target.split(/[?#]/);
  try {
    return decodeURIComponent(path);
  } catch {
    return undefined;
  }
}

/** Whether \`path\` is \`directory\` or under it. */
function isInside(directory: string, path: string): boolean {
  const rel = relative(directory, path);
  return rel !== ".." && !rel.startsWith(\`..\${sep}\`) && !isAbsolute(rel);
}

/** Whether \`path\`, relative to the root, is a tracked file or directory that is on disk. */
async function isTracked(repository: Repository, path: string): Promise<boolean> {
  if (path !== "" && !repository.files.has(path) && !repository.directories.has(path)) {
    return false;
  }
  return access(join(repository.root, path)).then(() => true, () => false);
}

/** What is wrong with a link from a skill to \`path\`, relative to the root: it leaves the skill or reaches a README. */
function skillProblems(repository: Repository, path: string, skill: string): Array<string> {
  return [
    ...(isInside(\`skills/\${skill}\`, path) ? [] : [\`leaves the \${skill} skill's directory, which is all an installed skill has\`]),
    ...(repository.directories.has(path) && [...repository.files].some((file) => posix.dirname(file) === path && isReadme(file)) ? ["links to a directory with a README from a skill"] : []),
  ];
}

/** What is wrong with a relative \`path\` in \`file\`: it is absolute, leaves the repository, is not tracked, or breaks a skill rule. */
async function relativeProblems(repository: Repository, file: string, path: string, skill: string | undefined): Promise<Array<string>> {
  if (path.startsWith("/")) {
    return ["links by absolute path; link relative to the file"];
  }
  const target = resolve(repository.root, dirname(file), path);
  if (!isInside(repository.root, target)) {
    return ["leaves the repository"];
  }
  const tracked = relative(repository.root, target).split(sep).join("/");
  return [
    ...((await isTracked(repository, tracked)) ? [] : ["does not resolve to a tracked file or directory"]),
    ...(skill === undefined ? [] : skillProblems(repository, tracked, skill)),
  ];
}

/** What is wrong with the link to \`target\` in \`file\`, a file of \`skill\` if it is one. */
async function linkProblems(repository: Repository, file: string, target: string, skill: string | undefined): Promise<Array<string>> {
  const path = pathOf(target);
  if (path === undefined) {
    return ["is not a valid percent-encoded path"];
  }
  const readme = skill !== undefined && isReadme(path) ? ["links to a README from a skill"] : [];
  if (scheme.test(target) || target.startsWith("//") || path === "") {
    return readme;
  }
  return [...readme, ...(await relativeProblems(repository, file, path, skill))];
}

async function checkFile(repository: Repository, file: string): Promise<Array<Finding>> {
  const skill = skillFile.exec(file)?.[1];
  const links = linksOf(await readFile(join(repository.root, file), "utf8"));
  const found = await Promise.all(links.map(async ({ target, line }) =>
    (await linkProblems(repository, file, target, skill)).map((problem) => ({ file, line, message: \`\${target} \${problem}\` })),
  ));
  return found.flat();
}

/** The parent directories of \`path\`, nearest last, without the root. */
function parentsOf(path: string): Array<string> {
  const parent = posix.dirname(path);
  return parent === "." ? [] : [...parentsOf(parent), parent];
}

/** The link problems of the Markdown files among \`tracked\`, the repository's tracked files relative to \`root\`. */
export async function checkMarkdown(root: string, tracked: ReadonlyArray<string>): Promise<Array<Finding>> {
  const repository: Repository = { root, files: new Set(tracked), directories: new Set(tracked.flatMap(parentsOf)) };
  const files = tracked.filter((file) => file.endsWith(".md"));
  return (await Promise.all(files.map((file) => checkFile(repository, file)))).flat();
}

async function trackedFiles(root: string): Promise<Array<string>> {
  const { stdout } = await promisify(execFile)("git", ["ls-files", "-z"], { cwd: root });
  return stdout.split("\\0").filter(Boolean);
}

if (import.meta.main) {
  const root = process.cwd();
  const findings = await checkMarkdown(root, await trackedFiles(root));
  for (const { file, line, message } of findings) {
    process.stderr.write(\`\${file}:\${line}: \${message}\\n\`);
  }
  process.exitCode = findings.length === 0 ? 0 : 1;
}
`,
  "tests/agy-session.test.ts": ``,
  "tests/opencode-runner.test.ts": ``,
  "tests/real/session.test.ts": ``,
};

// 9cd0380: before cycle checks.
const cycleFiles = {
  "src/harness.ts": `/**
 * What a run needs from the harness its task sessions run in. Each harness module owns its adapter; a run looks it up
 * once by the harness's kind.
 */
import { agyHarness } from "./agy/session.ts";
import type { AgyEffects } from "./agy/session.ts";
import type { SessionRunner } from "./environment.ts";
import type { ExecutionHarness, Model } from "./models.ts";
import type { ModelCaller, RunModelAccess, SingleModelAccess } from "./opencode/host.ts";
import { openCodeHarness } from "./opencode/session.ts";
import type { openSandbox, sessionRuntime } from "./sandbox.ts";

/** Opens the run's judge and optimizer model, with the sign-in of an OpenCode harness's session model when it has one. */
export type RunAccess = {
  /** One OpenCode host for judge and optimizer calls to \`model\` and for OpenCode sessions on \`sessionModel\`. */
  openRunAccess(model: Model, sessionModel: Model): Promise<RunModelAccess>;
  /** Judge and optimizer calls to \`model\` alone, for a harness that signs in by itself. */
  openModelCaller(model: Model): Promise<SingleModelAccess>;
};

/** The host effects a harness's sessions may use. */
export type SessionEffects = { openSandbox: typeof openSandbox; sessionRuntime: typeof sessionRuntime; agy: AgyEffects };

/** Where a run's session runner lives, and what it may use. */
export type RunnerSetup = {
  maxStepsPerSession: number;
  entrypoint: string;
  repository: string;
  runs: string;
  sessionsRoot: string;
  /** Owns the runner, which is disposed with it. */
  resources: AsyncDisposableStack;
  effects: SessionEffects;
};

/** The run's judge and optimizer calls, and how to open its sessions' runner once the run's directories exist. */
export type RunModels = { model: ModelCaller; openSessionRunner(setup: RunnerSetup): Promise<SessionRunner> };

export type HarnessAdapter = {
  /** How many sessions run at once unless the run says otherwise. */
  defaultConcurrency: number;
  /** Whether sessions can continue a task's seeded conversation. */
  supportsSeed: boolean;
  /** Opens the judge and optimizer \`model\` on \`resources\`, and how to open the sessions' runner. */
  open(model: Model, access: RunAccess, resources: AsyncDisposableStack): Promise<RunModels>;
};

/** The adapter of the harness a definition names. */
export function harnessAdapter(harness: ExecutionHarness): HarnessAdapter {
  switch (harness.kind) {
    case "opencode":
      return openCodeHarness(harness);
    case "agy":
      return agyHarness(harness);
    default:
      return harness satisfies never;
  }
}
`,
  "src/environment.ts": `/**
 * The environment every task session shares, and running one session in it on the host side: a fresh directory tree
 * per session, the harness's session in it, and a plain-file capture afterwards. The host never runs git or any other
 * program in a directory a session has written to.
 */
import { constants } from "node:fs";
import { chmod, lstat, mkdir, mkdtemp, open, realpath, rm, writeFile } from "node:fs/promises";
import { join } from "node:path";
import { pathToFileURL } from "node:url";
import type { SandboxEnvironment, SeedTurn, SessionReport, StandIn, StopCondition } from "./models.ts";

export type SessionJob = {
  /** Earlier turns the session continues, imported before \`prompt\`. */
  seed: ReadonlyArray<SeedTurn>;
  prompt: string;
  stopCondition: StopCondition;
  /** A workspace directory put first on the session's \`PATH\`. */
  bin?: string;
  /** Stand-in commands on the session's \`PATH\` after \`bin\`, whose launchers the session can read but not write. */
  standIns?: ReadonlyArray<StandIn>;
  /** Fills the empty workspace before the session starts. */
  prepare(workspace: string): Promise<void>;
  /**
   * Fills the empty \`upstream\` directory beside the workspace before the session starts. The session can read it but
   * not write it. Absent, the session has no such directory.
   */
  upstream?: (directory: string) => Promise<void>;
  /** Bounds the whole session, so a stuck model or tool cannot hold the run. */
  timeoutMs: number;
  signal: AbortSignal;
};

/**
 * What one session came to: the capture of a session that ran to its end, or the reason and cost of a session that
 * its harness reported as not succeeding.
 */
export type SessionOutcome<T> = { kind: "ok"; value: T } | { kind: "failed"; error: string; costUSD: number };

/** Runs a run's task sessions on one harness. Dispose it once no session runs. */
export type SessionRunner = AsyncDisposable & {
  /**
   * Captures the workspace and report of one session before removing its directories. A session its harness reported
   * as not succeeding is \`failed\`; the harness failing to run or report the session, or the capture failing, throws.
   */
  run<T>(job: SessionJob, capture: (workspace: string, report: SessionReport) => Promise<T>): Promise<SessionOutcome<T>>;
  /** Whether \`value\` holds a credential the sessions sign in with, which must reach neither the judge nor the run's files. */
  containsCredential(value: unknown): boolean;
};

/** Where a runner's sessions live: \`sessionsRoot\` holds one fresh subdirectory per session; \`node\` runs stand-ins. */
export type SessionPlace = { sessionsRoot: string; node: string };

/** Runs one session of a harness in its prepared environment and returns its report. */
export type SessionDriver = (job: SessionJob, environment: SandboxEnvironment) => Promise<SessionReport>;
// …
`,
  "src/agy/session.ts": `/**
 * Task sessions on the agy harness: one \`agy acp\` process per session on the host, its shell commands in agy's own
 * sandbox, driven over ACP on its stdio with the official ACP SDK. agy asks before each tool call outside the
 * workspace, and the session's permission policy answers. A turn is only ever stopped by ACP's \`session/cancel\`; the
 * process ends when its input closes.
 */
import { client, ndJsonStream, PROTOCOL_VERSION, RequestError } from "@agentclientprotocol/sdk";
import type {
  ClientConnection,
  ClientContext,
  CreateElicitationRequest,
  CreateElicitationResponse,
  RequestPermissionRequest,
  RequestPermissionResponse,
  SessionNotification,
} from "@agentclientprotocol/sdk";
import { spawn } from "node:child_process";
import { realpath } from "node:fs/promises";
import { join } from "node:path";
import { Readable, Writable } from "node:stream";
import { runSession } from "../environment.ts";
import type { SessionJob, SessionRunner } from "../environment.ts";
import type { HarnessAdapter } from "../harness.ts";
import type { AgyHarness, AskedQuestion, SandboxEnvironment, SessionEnd, SessionReport } from "../models.ts";
import { runToStop } from "../session.ts";
import type { DrivenSession, Stop } from "../session.ts";
import { decidePermission, ruleEffect } from "./permissions.ts";
import type { PermissionScope } from "./permissions.ts";
import { AgyNewSession, AgyPromptResult, ElicitationForm } from "./schema.ts";
import { agentEvent, askedQuestions, callAfter, emptyTranscript, filesRead, recordDenied, recordText, recordToolCall, stepsTaken, toolCallPatch } from "./transcript.ts";
import type { ToolCallPatch, Transcript } from "./transcript.ts";

/** How every session starts agy: sandboxed commands, a worker process per session, stdio JSON-RPC and no telemetry. */
export const agyArguments = ["acp", "--sandbox", "--process-per-session", "--stdio", "--disable-telemetry"];

/** A running agy process. \`exited\` resolves once it and its output have ended. */
export type AgyProcess = { stdin: Writable; stdout: Readable; exited: Promise<void>; stderr(): string; kill(): void };

export type StartAgy = (argv: ReadonlyArray<string>, options: { cwd: string; env: Record<string, string> }) => AgyProcess;

/** What agy sessions need from the host. */
export type AgyEffects = {
  start: StartAgy;
  /** The host environment, of which agy gets only {@link agyEnvironment}'s variables; the session's \`bin\` and stand-ins go first on its \`PATH\`. */
  env: NodeJS.ProcessEnv;
  /** agy's data directory, with its sign-in, which no session may touch. */
  dataDirectory: string;
  /** How long agy has to end a cancelled turn, and then to exit once its input closes. */
  graceMs: number;
};

export type AgySessions = AgyEffects & {
  harness: AgyHarness;
  /** Caps the tool calls of a session, so a looping session cannot run without bound. */
  maxStepsPerSession: number;
  /** Directory that holds one fresh subdirectory per session, removed when the session ends. */
  sessionsRoot: string;
  /** The Node that runs stand-ins. */
  node: string;
};

// …
/** Runs each session in its own agy process. agy signs in by itself, and evals holds no credential of it to look for. */
export function agySessionRunner(sessions: AgySessions): SessionRunner {
  return {
    run: (job, capture) => runSession(sessions, (sessionJob, environment) => driveAgy(sessions, sessionJob, environment), job, capture),
    containsCredential: () => false,
    [Symbol.asyncDispose]: async () => {},
  };
}

/** The agy harness: judge calls on OpenCode alone; sessions in agy, which cannot continue a seeded conversation. */
export function agyHarness(harness: AgyHarness): HarnessAdapter {
  return {
    // agy sessions share one Google sign-in and its rate limits.
    defaultConcurrency: 2,
    supportsSeed: false,
    async open(model, access, resources) {
      const caller = resources.use(await access.openModelCaller(model));
      return {
        model: caller.call,
        async openSessionRunner({ maxStepsPerSession, sessionsRoot, resources: owner, effects }) {
          return owner.use(agySessionRunner({ ...effects.agy, harness, maxStepsPerSession, sessionsRoot, node: await realpath(process.execPath) }));
        },
      };
    },
  };
}
`,
  "src/opencode/session.ts": `/**
 * Task sessions on the OpenCode harness: each runs the session runner inside the sandbox runtime with its provider's
 * credential, and the host reads the report it leaves behind.
 */
import { writeFile } from "node:fs/promises";
import { join } from "node:path";
import { captureFiles, runSession } from "../environment.ts";
import type { SessionJob, SessionRunner } from "../environment.ts";
import type { HarnessAdapter } from "../harness.ts";
import { SessionReport } from "../models.ts";
import type { OpenCodeHarness, PermissionRule, SandboxEnvironment } from "../models.ts";
import { sessionPolicy } from "../sandbox.ts";
import type { Runtime, Sandbox } from "../sandbox.ts";
import type { SessionLaunchRequest, SessionRequest } from "./schema.ts";

/** How a sandboxed session signs in and which hosts it reaches. */
export type SessionLaunch = {
  allowedHosts: ReadonlyArray<string>;
  extraReadPaths: ReadonlyArray<string>;
  containsCredential(value: unknown): boolean;
  request(agent: string, maxSteps: number): SessionLaunchRequest;
};

export type OpenCodeSessions = {
  launch: SessionLaunch;
  agent: string;
  permissions: Array<PermissionRule>;
  /** Caps the agent's model steps per prompt, so a looping session cannot run up cost without bound. */
  maxStepsPerSession: number;
  /** A sandbox opened for the launch's allowed hosts; the runner disposes it. */
  sandbox: Sandbox;
  runtime: Runtime;
  /** Directory that holds one fresh subdirectory per session, removed when the session ends. */
  sessionsRoot: string;
};

async function launchSession(sessions: OpenCodeSessions, job: SessionJob, environment: SandboxEnvironment): Promise<void> {
  const { launch, runtime } = sessions;
  const request: SessionRequest = {
    workspace: environment.workspace,
    state: environment.state,
    launch: launch.request(sessions.agent, sessions.maxStepsPerSession),
    agent: sessions.agent,
    permissions: sessions.permissions,
    seed: [...job.seed],
    prompt: job.prompt,
    stopCondition: job.stopCondition,
  };
  const requestPath = join(environment.state, "request.json");
  await writeFile(requestPath, JSON.stringify(request), { mode: 0o600 });
  const home = environment.home;
  const run = await sessions.sandbox.run(
    sessionPolicy(environment, runtime, launch.allowedHosts, [...launch.extraReadPaths, ...(job.standIns ?? []).map((standIn) => standIn.module)]),
    [runtime.node, runtime.entrypoint, "internal", "session-runner", requestPath],
    {
      HOME: home,
      XDG_CONFIG_HOME: join(home, ".config"),
      XDG_DATA_HOME: join(home, ".local", "share"),
      XDG_STATE_HOME: join(home, ".local", "state"),
      XDG_CACHE_HOME: join(home, ".cache"),
      LANG: "en_US.UTF-8",
    },
    AbortSignal.any([job.signal, AbortSignal.timeout(job.timeoutMs)]),
    [...(job.bin === undefined ? [] : [join(environment.workspace, job.bin)]), ...(environment.standIns === undefined ? [] : [environment.standIns])],
  );
  if (run.exitCode !== 0) {
    throw new Error(\`session runner exited with \${run.exitCode}: \${run.stderr.trim()}\`);
  }
}

async function readSessionReport(state: string): Promise<SessionReport> {
  // The session can write its state directory, so read the report without following links.
  const reportText = (await captureFiles(state, ["report.json"]))["report.json"];
  if (reportText === undefined || reportText === null) {
    throw new Error("the session wrote no report");
  }
  return SessionReport.parse(JSON.parse(reportText));
}

/** Runs each session as the OpenCode agent inside the sandbox. Disposing it closes the sandbox. */
export function openCodeSessionRunner(sessions: OpenCodeSessions): SessionRunner {
  const place = { sessionsRoot: sessions.sessionsRoot, node: sessions.runtime.node };
  return {
    run: (job, capture) => runSession(place, async (sessionJob, environment) => {
      await launchSession(sessions, sessionJob, environment);
      return readSessionReport(environment.state);
    }, job, capture),
    containsCredential: (value) => sessions.launch.containsCredential(value),
    [Symbol.asyncDispose]: () => sessions.sandbox[Symbol.asyncDispose](),
  };
}

/** The OpenCode harness: one OpenCode host serves judge calls and the session model's sign-in; sessions run in the sandbox. */
export function openCodeHarness(harness: OpenCodeHarness): HarnessAdapter {
  return {
    // \`claude-agent\` sessions share one Claude subscription and its rate limits.
    defaultConcurrency: harness.model.providerID === "claude-agent" ? 2 : 3,
    supportsSeed: true,
    async open(model, access, resources) {
      const opened = resources.use(await access.openRunAccess(model, harness.model));
      return {
        model: opened.model,
        async openSessionRunner({ maxStepsPerSession, entrypoint, repository, runs, sessionsRoot, resources: owner, effects }) {
          const runtime = await effects.sessionRuntime(entrypoint, repository, runs);
          // Disposing the runner closes the sandbox.
          const sandbox = await effects.openSandbox(opened.session.allowedHosts);
          return owner.use(openCodeSessionRunner({ launch: opened.session, agent: harness.agent, permissions: harness.permissions, maxStepsPerSession, sandbox, runtime, sessionsRoot }));
        },
      };
    },
  };
}
`,
  "src/opencode/host.ts": `// …
import { execFile } from "node:child_process";
import { lstat, mkdir, mkdtemp, realpath, rm } from "node:fs/promises";
import { findPackageJSON } from "node:module";
import { tmpdir } from "node:os";
import { dirname, isAbsolute, join } from "node:path";
import { setTimeout as sleep } from "node:timers/promises";
import { promisify } from "node:util";
import { z } from "zod";
import { Secret } from "../credentials.ts";
import type { ResolveCredential } from "../credentials.ts";
import type { SessionLaunch } from "./session.ts";
import type { Model, ModelReport, PermissionRule } from "../models.ts";
import { StoredCredential, clientModel, modelRef } from "./schema.ts";
import type { LaunchCredential } from "./schema.ts";

const execFileAsync = promisify(execFile);

/** One model call outside a session: the prompt's answer, its cost and its tokens. */
export type ModelCaller = (prompt: string, signal?: AbortSignal) => Promise<ModelReport>;
// …
export type SessionAuthEffects = { resolveCredential: ResolveCredential; executable: () => Promise<string> };

/** The OpenCode config every sandboxed session starts with: its model, no sharing, and the agent's step cap. */
const sessionConfig = (model: Model, agent: string, maxSteps: number) => ({
  model: \`\${model.providerID}/\${model.id}\`, share: "disabled", agents: { [agent]: { steps: maxSteps } },
});

/** How a sandboxed session signs in to a \`claude-agent\` model: Claude Code on the host's Claude subscription. */
async function subscriptionLaunch(model: Model, effects: SessionAuthEffects): Promise<SessionLaunch> {
  const secret = await effects.resolveCredential("claude-subscription");
  const program = await effects.executable();
  return {
    allowedHosts: ["api.anthropic.com"],
    extraReadPaths: [program],
    containsCredential: secret.occursIn,
    request: (agent, maxSteps) => ({ kind: "subscription", model: { ...model, providerID: "claude-agent" }, config: sessionConfig(model, agent, maxSteps), token: secret.reveal(), executable: program }),
  };
}
// …
/**
 * How a sandboxed session signs in to an OpenCode provider's \`model\`: the provider's block of the user's OpenCode
 * config and its stored API key, reaching only the host OpenCode's resolved settings name.
 */
async function configuredLaunch(host: Pick<Host, "client" | "directory" | "credentials">, model: Model): Promise<SessionLaunch> {
  const credential = sandboxCredential(model.providerID, host.credentials.get(model.providerID));
  const block = await providerConfig(host.client, model.providerID);
  const provider = await host.client.provider.get({ providerID: model.providerID, location: { directory: host.directory } });
  const allowedHost = providerAllowedHost(model.providerID, provider.data.settings);
  return {
    allowedHosts: [allowedHost],
    extraReadPaths: [],
    containsCredential: Secret.parse(credential.value.key).occursIn,
    request: (agent, maxSteps) => ({
      kind: "configured",
      model,
      config: { ...sessionConfig(model, agent, maxSteps), ...(block !== undefined && { providers: { [model.providerID]: block } }) },
      credential,
    }),
  };
}

/** Calls to one model on a host opened for it alone. Dispose it to stop OpenCode. */
export type SingleModelAccess = AsyncDisposable & { call: ModelCaller };

/** Opens the host for \`model\` and binds calls to it. */
export async function openModelCaller(model: Model, effects: HostEffects): Promise<SingleModelAccess> {
  const host = await openHost([model], effects);
  return { call: (prompt, signal) => callModel(host, model, prompt, signal), [Symbol.asyncDispose]: () => host[Symbol.asyncDispose]() };
}

/** A run's judge and optimizer calls, and how its sandboxed sessions sign in. Dispose it to stop OpenCode. */
export type RunModelAccess = AsyncDisposable & { model: ModelCaller; session: SessionLaunch };

/**
 * Opens the host for a run whose calls go to \`model\` and whose sessions run on \`sessionModel\`. A \`claude-agent\` session
 * signs in through Claude Code, so the host needs no OpenCode sign-in for it; any other session model is listed and its
 * provider signed in alongside \`model\`.
 */
export async function openRunAccess(model: Model, sessionModel: Model, effects: HostEffects & SessionAuthEffects): Promise<RunModelAccess> {
  await using resources = new AsyncDisposableStack();
  const subscription = sessionModel.providerID === "claude-agent";
  const host = resources.use(await openHost(subscription ? [model] : [model, sessionModel], effects));
  const session = subscription ? await subscriptionLaunch(sessionModel, effects) : await configuredLaunch(host, sessionModel);
  const owned = resources.move();
  return { model: (prompt, signal) => callModel(host, model, prompt, signal), session, [Symbol.asyncDispose]: () => owned.disposeAsync() };
}
// …
`,
  "oxlint.config.ts": `import cloudflare from "@cloudflare/oxlint-config";
import { defineConfig } from "oxlint";

export default defineConfig({
  extends: [cloudflare],
  env: cloudflare.env,
  ignorePatterns: cloudflare.ignorePatterns,
  jsPlugins: ["./scripts/lint/experiments.ts"],
  overrides: [
    {
      // Package code stays in small, shallow functions; tests and experiments are exempt.
      files: ["src/**"],
      rules: {
        complexity: ["error", 10],
        "max-lines-per-function": ["error", { max: 50, skipBlankLines: true, skipComments: true }],
        "max-depth": ["error", 3],
        "max-nested-callbacks": ["error", 3],
      },
    },
    {
      files: ["**/*.test.ts"],
      rules: {
        "vitest/expect-expect": "error",
        "vitest/hoisted-apis-on-top": "error",
        "vitest/no-conditional-expect": "error",
        "vitest/no-disabled-tests": "error",
        "vitest/no-identical-title": "error",
        "vitest/no-standalone-expect": "error",
        "vitest/valid-describe-callback": "error",
        // Vitest's \`expect\` takes a failure message as its second argument.
        "vitest/valid-expect": ["error", { maxArgs: 2 }],
        "vitest/valid-expect-in-promise": "error",
        "vitest/valid-title": "error",
      },
    },
    {
      // An experiment defines itself through the public API, so it cannot reach package internals or rebuild the CLI.
      files: ["experiments/**"],
      rules: {
        "experiments/only-experiment-file": "error",
        "no-restricted-imports": [
          "error",
          {
            paths: [
              { name: "node:child_process", message: "Experiments run through the evals CLI, not their own processes." },
              { name: "child_process", message: "Experiments run through the evals CLI, not their own processes." },
              { name: "node:util", importNames: ["parseArgs"], message: "Experiments do not parse arguments; the evals CLI does." },
              { name: "util", importNames: ["parseArgs"], message: "Experiments do not parse arguments; the evals CLI does." },
            ],
            patterns: [
              {
                group: ["./**", "../**", "!../../src/index.ts"],
                message: "Import from \`../../src/index.ts\` only.",
              },
            ],
          },
        ],
      },
    },
  ],
});
`,
};
