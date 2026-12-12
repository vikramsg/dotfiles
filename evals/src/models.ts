/**
 * Data models for context evaluations. Each schema validates and serializes one value that crosses a boundary: the
 * experiment definition, what a trial produced, and what a judge decided. Workflow logic lives in the modules that act.
 */
import { z } from "zod";

/** Which context a trial runs with: the starting context s, or s′ = s + Δ. */
export const Variant = z.enum(["baseline", "candidate"]);
export type Variant = z.infer<typeof Variant>;

/** A path relative to the fixture root, with no `..`, `.` or empty segment, so it cannot name a file outside it. */
export const FixturePath = z
  .string()
  .refine(
    (path) => path.split("/").every((segment) => segment !== "" && segment !== "." && segment !== "..") && !/[\\\0]/.test(path),
    "must be a relative path inside the fixture",
  );
export type FixturePath = z.infer<typeof FixturePath>;

/** One edit to a fixture file. `modify` replaces text that must occur exactly once in the file. */
export const FileEdit = z.discriminatedUnion("kind", [
  z.object({ kind: z.literal("add"), path: FixturePath, content: z.string() }),
  z.object({ kind: z.literal("modify"), path: FixturePath, find: z.string().min(1), replace: z.string() }),
  z.object({ kind: z.literal("delete"), path: FixturePath }),
]);
export type FileEdit = z.infer<typeof FileEdit>;

/** Δ: the edits that turn the baseline context into the candidate context. */
export const ContextChange = z.object({ description: z.string(), edits: z.array(FileEdit).min(1) });
export type ContextChange = z.infer<typeof ContextChange>;

const CommitId = z.string().regex(/^[0-9a-f]{40}$/);

/**
 * How to build a task's starting filesystem from two commits of a host repository. The base commit, minus `exclude`
 * prefixes and after `baseEdits`, becomes the fixture's single commit; the change commit's other changed files are
 * left uncommitted, except `withheld` paths, which keep their base content.
 */
export const Fixture = z.object({
  baseCommit: CommitId,
  changeCommit: CommitId,
  exclude: z.array(FixturePath),
  baseEdits: z.array(FileEdit),
  withheld: z.array(FixturePath),
});
export type Fixture = z.infer<typeof Fixture>;

/** Directories that exist for one sandboxed session. All are absolute host paths under `root`. */
export const SandboxEnvironment = z.object({
  root: z.string(),
  workspace: z.string(),
  home: z.string(),
  state: z.string(),
});
export type SandboxEnvironment = z.infer<typeof SandboxEnvironment>;

/** What a sandboxed session may read, write and connect to. `allowRead` and `allowWrite` win over `denyRead`. */
export const SandboxPolicy = z.object({
  denyRead: z.array(z.string()),
  allowRead: z.array(z.string()),
  allowWrite: z.array(z.string()),
  allowedHosts: z.array(z.string()),
});
export type SandboxPolicy = z.infer<typeof SandboxPolicy>;

export const ModelRef = z.object({ providerID: z.string(), id: z.string(), variant: z.string() });
export type ModelRef = z.infer<typeof ModelRef>;

export const PermissionRule = z.object({
  action: z.string(),
  resource: z.string(),
  effect: z.enum(["allow", "deny"]),
});

/** The agent program held fixed across variants: OpenCode's agent, model and the settings its config receives. */
export const Harness = z.object({
  agent: z.string(),
  model: ModelRef,
  providerSettings: z.record(z.string(), z.json()),
  modelSettings: z.record(z.string(), z.json()),
  permissions: z.array(PermissionRule),
});
export type Harness = z.infer<typeof Harness>;

/** What the judge scores: the final content of named files (null when deleted), or the final response. */
export const OutcomeSpec = z.discriminatedUnion("kind", [
  z.object({ kind: z.literal("files"), paths: z.array(FixturePath).min(1) }),
  z.object({ kind: z.literal("response") }),
]);
export type OutcomeSpec = z.infer<typeof OutcomeSpec>;

/** One check the judge answers yes or no. Only `required` checks decide a pass; the others are reported. */
export const RubricCheck = z.object({ id: z.string(), question: z.string(), required: z.boolean() });

/**
 * The desired outcome D, stated as checks. `materials` is what the judge needs to know about the task, such as the
 * change under review; `example` is a judge-only illustration of a good outcome, not wording to match.
 */
export const Rubric = z.object({
  task: z.string(),
  materials: z.string(),
  checks: z
    .array(RubricCheck)
    .min(1)
    .refine((checks) => new Set(checks.map((check) => check.id)).size === checks.length, "check IDs must be unique"),
  example: z.string(),
});
export type Rubric = z.infer<typeof Rubric>;

export const Experiment = z.object({
  id: z.string().regex(/^[a-z0-9-]+$/),
  prompt: z.string(),
  fixture: Fixture,
  contextChange: ContextChange,
  outcome: OutcomeSpec,
  harness: Harness,
  judge: Harness,
  rubric: Rubric,
  trialsPerVariant: z.int().positive(),
  /** The pass rate the candidate must reach, an experiment input rather than a measured value. */
  target: z.number().gt(0).lte(1),
});
export type Experiment = z.infer<typeof Experiment>;

export const Trial = z.object({ id: z.string(), experimentId: z.string(), variant: Variant, index: z.int().nonnegative() });
export type Trial = z.infer<typeof Trial>;

/** What the host asks the session runner to do, written to a file the sandbox reads. */
export const SessionRequest = z.object({
  workspace: z.string(),
  state: z.string(),
  /** OpenCode config, passed as content so no config file outside the fixture is read. */
  config: z.record(z.string(), z.json()),
  agent: z.string(),
  model: ModelRef,
  permissions: z.array(PermissionRule),
  prompt: z.string(),
});
export type SessionRequest = z.infer<typeof SessionRequest>;

/** What one OpenCode session reported about itself, read from its messages. */
export const SessionReport = z.object({
  response: z.string(),
  finish: z.string(),
  models: z.array(ModelRef),
  /** Workspace-relative paths the agent read, and `skill:<id>` for each skill it loaded. */
  filesRead: z.array(z.string()),
  costUSD: z.number(),
  tokens: z.object({ input: z.int(), output: z.int(), reasoning: z.int() }),
});
export type SessionReport = z.infer<typeof SessionReport>;

/**
 * A trial's result. `captured` holds O even when the agent changed nothing useful; `error` means the harness or the
 * session failed, so there is nothing to score.
 */
export const Outcome = z.discriminatedUnion("kind", [
  z.object({
    kind: z.literal("captured"),
    trialId: z.string(),
    files: z.record(FixturePath, z.string().nullable()),
    session: SessionReport,
  }),
  z.object({ kind: z.literal("error"), trialId: z.string(), error: z.string() }),
]);
export type Outcome = z.infer<typeof Outcome>;

/** A judge's answer for one blinded outcome, keyed by its blind ID so the judge never sees the variant. */
export const Judgment = z.discriminatedUnion("kind", [
  z.object({
    kind: z.literal("scored"),
    blindId: z.string(),
    checks: z.record(z.string(), z.object({ passed: z.boolean(), reason: z.string() })),
    session: SessionReport,
  }),
  z.object({ kind: z.literal("error"), blindId: z.string(), error: z.string() }),
]);
export type Judgment = z.infer<typeof Judgment>;

export const VariantSummary = z.object({ trials: z.int(), scored: z.int(), passes: z.int(), passRate: z.number().nullable() });

/**
 * The orchestrator's decision. `incomplete` means at least one trial has no outcome or no judgment, so the variants
 * cannot be compared; `accepted` means the candidate's observed pass rate is strictly higher and meets the target.
 */
export const ExperimentResult = z.object({
  experimentId: z.string(),
  target: z.number(),
  baseline: VariantSummary,
  candidate: VariantSummary,
  decision: z.enum(["accepted", "not-accepted", "incomplete"]),
});
export type ExperimentResult = z.infer<typeof ExperimentResult>;
