/**
 * Data models for context evaluations. Each schema validates and serializes one value that crosses a boundary: the
 * experiment definition, the resolved run configuration, what a trial produced, and what a judge decided. Workflow logic lives in the modules that act.
 */
import { z } from "zod";

/**
 * A name for a context change a task's experiment compares with the baseline, such as `manual` or `gepa`. A task with
 * one given change or one search names it `candidate`.
 */
export const CandidateName = z.string().regex(/^[a-z0-9-]+$/).refine((name) => name !== "baseline", "baseline is not a candidate name");

/** Which context a trial runs with: the starting context s, `baseline`, or one candidate's s′ = s + Δ. */
export const Variant = z.union([z.literal("baseline"), CandidateName]);
export type Variant = z.infer<typeof Variant>;

/** A path relative to the fixture root, with no `..`, `.` or empty segment, so it cannot name a file outside it. */
export const FixturePath = z
  .string()
  .refine(
    (path) => path.split("/").every((segment) => segment !== "" && segment !== "." && segment !== "..") && !/[\\\0]/.test(path),
    "must be a relative path inside the fixture",
  );
export type FixturePath = z.infer<typeof FixturePath>;

/**
 * One edit to a fixture file. `add` writes a new file, executable when `executable` is true; `modify` replaces text that
 * must occur exactly once in the file and keeps its mode.
 */
export const FileEdit = z.discriminatedUnion("kind", [
  z.object({ kind: z.literal("add"), path: FixturePath, content: z.string(), executable: z.boolean().optional() }),
  z.object({ kind: z.literal("modify"), path: FixturePath, find: z.string().min(1), replace: z.string() }),
  z.object({ kind: z.literal("delete"), path: FixturePath }),
]);
export type FileEdit = z.infer<typeof FileEdit>;

/** Δ: the edits that turn the baseline context into the candidate context. */
export const ContextChange = z.object({ description: z.string(), edits: z.array(FileEdit).min(1) });
export type ContextChange = z.infer<typeof ContextChange>;

const CommitId = z.string().regex(/^[0-9a-f]{40}$/);

/**
 * A public Git repository a task session can read, such as the upstream of a tool the change updates. The CLI fetches
 * each ref's commit once per run, by commit ID, so a later push upstream changes nothing. Every task session gets a
 * fresh, read-only bare copy at `../upstream/<name>` from its workspace, with no remote: a tag per ref on its pinned
 * commit with that commit's history, and `HEAD` detached at the last ref listed. Judges get no copy. A ref name is one
 * tag name segment, such as `v0.21.2`.
 */
export const UpstreamRepository = z.strictObject({
  // Public HTTPS only: git would fetch over SSH with the host's SSH config and keys.
  url: z.url({ protocol: /^https$/ }).refine((url) => !new URL(url).username && !new URL(url).password, "must not embed credentials"),
  refs: z
    .record(z.string().regex(/^[A-Za-z0-9][A-Za-z0-9._-]*$/).refine((name) => !name.includes("..") && !name.endsWith(".lock")), CommitId)
    .refine((refs) => Object.keys(refs).length > 0, "an upstream repository needs at least one ref"),
});
export type UpstreamRepository = z.infer<typeof UpstreamRepository>;

/**
 * Where every task's starting filesystem comes from: two commits of a host repository. The base commit, minus
 * `exclude` prefixes and after `baseEdits`, becomes the fixture's single commit; the change commit's other changed
 * files are left uncommitted, except the task's withheld paths. `upstreamRepositories` are keyed by the `<name>` in
 * {@link UpstreamRepository}'s path.
 */
export const FixtureSource = z.object({
  baseCommit: CommitId,
  changeCommit: CommitId,
  exclude: z.array(FixturePath),
  baseEdits: z.array(FileEdit),
  upstreamRepositories: z.record(z.string().regex(/^[a-z0-9][a-z0-9-]*$/), UpstreamRepository).optional(),
});
export type FixtureSource = z.infer<typeof FixtureSource>;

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

/** The Responses API reasoning efforts. Judge and optimizer calls send the run's model `variant` as one, so it must name one. */
export const ReasoningEffort = z.enum(["none", "minimal", "low", "medium", "high", "xhigh", "max"]);

/** USD per million tokens, for model calls made outside a session, which report tokens but no cost. */
export const TokenPrice = z.object({ inputUSDPerMillion: z.number().nonnegative(), outputUSDPerMillion: z.number().nonnegative() });
export type TokenPrice = z.infer<typeof TokenPrice>;

/**
 * The one model every task session, judge call and optimizer call runs on, the endpoint that serves it and the settings
 * a session's config receives. Judge and optimizer calls are billed at `price`; a session reports its own cost.
 */
export const Model = ModelRef.extend({
  variant: ReasoningEffort,
  upstream: z.url(),
  providerSettings: z.record(z.string(), z.json()),
  modelSettings: z.record(z.string(), z.json()),
  price: TokenPrice,
});
export type Model = z.infer<typeof Model>;

/** Claude Code's effort levels, which OpenCode's Claude Agent provider offers as model variants. */
export const ClaudeEffort = z.enum(["low", "medium", "high", "xhigh", "max"]);

/** USD per million tokens of an Anthropic Messages response, by kind of token. */
export const MessagesPrice = TokenPrice.extend({ cacheWriteUSDPerMillion: z.number().nonnegative(), cacheReadUSDPerMillion: z.number().nonnegative() });
export type MessagesPrice = z.infer<typeof MessagesPrice>;

/**
 * The model task sessions run on when it is not the run's `model`: OpenCode's Claude Agent provider, which drives a
 * pinned Claude Code executable whose Anthropic Messages requests go through the host relay to `upstream`. `id` is
 * OpenCode's alias, such as `opus`, and `servedModel` the API model every agent step must request and every response
 * report, such as `claude-opus-5-5`. `prices` holds the served model and every model an auxiliary request, such as a
 * session title, may use; the relay refuses any other. The key comes from EVALS_ANTHROPIC_API_KEY.
 */
export const ClaudeAgentModel = z
  .strictObject({
    providerID: z.literal("claude-agent"),
    id: z.string().min(1),
    variant: ClaudeEffort,
    servedModel: z.string().min(1),
    claudeCode: z.strictObject({
      /** Relative to the `evals/` package, such as `node_modules/@anthropic-ai/claude-agent-sdk-darwin-arm64/claude`. */
      executable: FixturePath,
      /** The version Claude Code reports in each request's `user-agent`, such as `2.1.306`. */
      version: z.string().regex(/^\d+\.\d+\.\d+$/),
    }),
    upstream: z.url(),
    prices: z.record(z.string(), MessagesPrice),
  })
  .refine(({ servedModel, prices }) => prices[servedModel] !== undefined, "prices must include the served model");
export type ClaudeAgentModel = z.infer<typeof ClaudeAgentModel>;

export const PermissionRule = z.object({
  action: z.string(),
  resource: z.string(),
  effect: z.enum(["allow", "deny"]),
});
export type PermissionRule = z.infer<typeof PermissionRule>;

/** The OpenCode agent task sessions run, and its permissions. Held fixed across variants. */
export const ExecutionHarness = z.object({ agent: z.string(), permissions: z.array(PermissionRule) });
export type ExecutionHarness = z.infer<typeof ExecutionHarness>;

/** A judge-only reference outcome, such as the commit the maintainers accepted. Agents never see it. */
export const Reference = z.object({ acceptedCommit: CommitId });

/**
 * What the judge scores: the final content of named files (null when a file does not exist), or the final response,
 * with the question form the session stopped at, if any, and the final content of `paths` when given.
 */
/** Files the task's stand-ins wrote into `$EVALS_ACTIONS`, such as a log of the actions they faked, which the judge sees as `actions/<path>`. */
const actionPaths = z.array(FixturePath).min(1).optional();

export const OutcomeSpec = z.discriminatedUnion("kind", [
  z.object({ kind: z.literal("files"), paths: z.array(FixturePath).min(1), actionPaths }),
  z.object({ kind: z.literal("response"), paths: z.array(FixturePath).min(1).optional(), actionPaths }),
]);
export type OutcomeSpec = z.infer<typeof OutcomeSpec>;

/**
 * One check the judge answers yes or no. Only `required` checks decide a pass; the others are reported. `kind` says
 * whether the check guards precision (the outcome says nothing wrong or unneeded) or recall (it covers what it must).
 * It is recorded in `run.json` for reading results and decides nothing; the judge never sees it.
 */
export const RubricCheck = z.object({ id: z.string(), question: z.string(), required: z.boolean(), kind: z.enum(["precision", "recall"]).optional() });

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

/**
 * A search for the context change instead of a given one. Each proposal edits only `editablePaths`, starting from the
 * fixture's files, and runs on `trialsPerProposal` fresh trials of each task it searches on. The environment's model
 * writes the proposals, billed at its price. Search scores only select a change; the experiment then compares it afresh.
 * GEPA needs at least two examples, and each task's trial slot is one.
 */
export const ContextOptimization = z.object({
  editablePaths: z.array(FixturePath).min(1),
  maxProposals: z.int().positive(),
  trialsPerProposal: z.int().positive(),
});
export type ContextOptimization = z.infer<typeof ContextOptimization>;

/**
 * When a task session stops: when the agent finishes, once `path` is a regular file, such as a message it sends, or
 * once the agent raises a question form. The runner checks about every quarter second, interrupts the session and the
 * outcome is read after it stopped, so whatever writes a stop file should publish it complete and once. Which files are
 * captured is the outcome's choice.
 */
export const StopCondition = z.discriminatedUnion("kind", [
  z.object({ kind: z.literal("completion") }),
  z.object({ kind: z.literal("file-created"), path: FixturePath }),
  z.object({ kind: z.literal("question") }),
]);
export type StopCondition = z.infer<typeof StopCondition>;

/**
 * Text in a replayed message: literal text, or segments the host joins for each trial before its session starts.
 * A file segment is that fixture file as the trial's variant plans it, before the agent changes anything, passed
 * through `render` when given: a pure function the definition owns, such as one that reproduces a `read` range or a
 * grep's output.
 */
const ReplayText = z.union([
  z.string(),
  z
    .array(
      z.union([
        z.strictObject({ text: z.string() }),
        z.strictObject({ file: FixturePath, render: z.custom<(content: string) => string>((value) => typeof value === "function").optional() }),
      ]),
    )
    .min(1),
]);

const ReplayImage = z.strictObject({
  type: z.literal("image"),
  source: z.strictObject({ type: z.literal("base64"), media_type: z.enum(["image/png", "image/jpeg", "image/gif", "image/webp"]), data: z.base64() }),
});
const ReplayTextBlock = z.strictObject({ type: z.literal("text"), text: ReplayText });
const ReplayToolUse = z.strictObject({ type: z.literal("tool_use"), id: z.string().min(1), name: z.string().min(1), input: z.record(z.string(), z.json()) });
const ReplayToolResult = z.strictObject({
  type: z.literal("tool_result"),
  tool_use_id: z.string().min(1),
  content: z.array(z.union([ReplayTextBlock, ReplayImage])),
  is_error: z.boolean().optional(),
});

/**
 * Sent as given: a string or text blocks, whose text may have segments, and the per-message fields Claude Code sends:
 * `output_config`, its per-turn effort, which may come with no content, and `clear_at`.
 */
const ReplaySystem = z
  .strictObject({
    role: z.literal("system"),
    content: z.union([z.string(), z.array(ReplayTextBlock)]),
    output_config: z.strictObject({ effort: ClaudeEffort }).optional(),
    clear_at: z.enum(["never", "next_user_message"]).optional(),
  })
  .refine((message) => message.content.length > 0 || message.output_config !== undefined, "a system message without content must carry output_config");

/**
 * Earlier conversation a task session starts from, as Claude Code sends it in Anthropic Messages requests: user turns
 * with text and images, assistant turns with text and tool calls, each call's result in the very next message, which is
 * the user's, and `system` messages, such as reminders, between them, each sent with its content as given: a string or
 * text blocks. It starts with a user message and ends with a user or system message, so it ends at a user turn or
 * mid-turn after completed tool results. It holds no thinking blocks: their signatures bind them to the original
 * conversation. Only a Claude Agent session model can replay.
 *
 * `workspacePaths` are the original session's checkout paths: wherever one occurs in a text, a tool call's input or a
 * tool result, the trial's workspace path takes its place, the longest first.
 */
export const Replay = z.strictObject({
  messages: z
    .array(
      z.discriminatedUnion("role", [
        z.strictObject({ role: z.literal("user"), content: z.array(z.union([ReplayTextBlock, ReplayImage, ReplayToolResult])).min(1) }),
        z.strictObject({ role: z.literal("assistant"), content: z.array(z.union([ReplayTextBlock, ReplayToolUse])).min(1) }),
        ReplaySystem,
      ]),
    )
    .min(1)
    .superRefine((messages, context) => {
      const issue = (message: string) => context.addIssue({ code: "custom", message });
      if (messages[0]?.role !== "user" || messages.at(-1)?.role === "assistant") {
        issue("a replay starts with a user message and ends with a user or system message");
      }
      const turns = messages.filter((message) => message.role !== "system");
      for (const [index, message] of turns.entries()) {
        if (index > 0 && turns[index - 1]?.role === message.role) {
          issue(`replay turn ${index} has the same role as the one before it, not counting system messages`);
        }
      }
      for (const [index, message] of messages.entries()) {
        const previous = messages[index - 1];
        const called = previous?.role === "assistant" ? previous.content.flatMap((block) => (block.type === "tool_use" ? [block.id] : [])) : [];
        const answered = message.role === "user" ? message.content.flatMap((block) => (block.type === "tool_result" ? [block.tool_use_id] : [])) : [];
        if (called.length !== answered.length || called.some((id) => !answered.includes(id))) {
          issue(`replay message ${index} must answer exactly the tool calls of the message before it`);
        }
      }
    }),
  workspacePaths: z.array(z.string().regex(/^\/./)).optional(),
});
export type Replay = z.infer<typeof Replay>;

/** A replay message as one trial's session sends it: every text filled in. */
export type NativeMessage =
  | {
      role: "user" | "assistant";
      content: Array<
        | { type: "text"; text: string }
        | z.infer<typeof ReplayImage>
        | z.infer<typeof ReplayToolUse>
        | { type: "tool_result"; tool_use_id: string; content: Array<{ type: "text"; text: string } | z.infer<typeof ReplayImage>>; is_error?: boolean }
      >;
    }
  | {
      role: "system";
      content: string | Array<{ type: "text"; text: string }>;
      output_config?: { effort: z.infer<typeof ClaudeEffort> };
      clear_at?: "never" | "next_user_message";
    };

const ExecutionCommon = {
  prompt: z.string(),
  withheld: z.array(FixturePath),
  outcome: OutcomeSpec,
  /** Omitted means `completion`. */
  stopCondition: StopCondition.optional(),
  /** The task's own fixture source; omitted means the definition's. */
  fixture: FixtureSource.optional(),
  /** A fixture directory the session's PATH starts with, such as one holding stand-ins for the tools the task calls. */
  bin: FixturePath.optional(),
  /** Earlier conversation the session starts from, in place of the prompt; see {@link Replay}. */
  replay: Replay.optional(),
  /**
   * Data the task's stand-ins read, such as the results they fake, by path: written before the session starts into a
   * directory outside the workspace that the session can read but not write, named by `$EVALS_SCENARIO`. `run.json`
   * records only each file's SHA-256, so a definition can read it from files git ignores.
   */
  scenario: z.record(FixturePath, z.string()).optional(),
  /**
   * Workspace files whose presence after the session means the simulation failed, such as a stand-in's log of requests
   * it could not answer: the trial is then an error, never judged.
   */
  simulationErrorPaths: z.array(FixturePath).min(1).optional(),
};

/** A proposal must not write the outcome it is scored on, nor a file the task withholds from the agent. */
const editableIsNotOutcome = (editablePaths: ReadonlyArray<string>, { withheld, outcome }: { withheld: ReadonlyArray<string>; outcome: OutcomeSpec }) =>
  editablePaths.every((path) => !withheld.includes(path) && !(outcome.paths ?? []).includes(path));

/** What one trial of a task runs: the prompt, the context change Δ, the files left out of its change, and what to capture. */
export const FixedExecution = z.strictObject({ ...ExecutionCommon, contextChange: ContextChange });
export type FixedExecution = z.infer<typeof FixedExecution>;

/** A task whose context change an optimization searches for. */
export const SearchExecution = z
  .strictObject({ ...ExecutionCommon, optimization: ContextOptimization })
  .refine((execution) => editableIsNotOutcome(execution.optimization.editablePaths, execution), "editable paths must not be the task's outcome files or withheld files")
  .refine(({ optimization }) => optimization.trialsPerProposal >= 2, "a one-task search needs at least two trials per proposal");
export type SearchExecution = z.infer<typeof SearchExecution>;

/** A task that runs the change its definition's `search` selects. */
export const SharedSearchExecution = z.strictObject(ExecutionCommon);
export type SharedSearchExecution = z.infer<typeof SharedSearchExecution>;

/** One candidate of a task with several: a given context change, or the change its definition's `search` selects. */
export const Candidate = z.union([z.strictObject({ contextChange: ContextChange }), z.strictObject({ search: z.literal("definition") })]);
export type Candidate = z.infer<typeof Candidate>;

/** A task whose experiment compares several candidates with one set of baseline trials. */
export const CandidatesExecution = z.strictObject({
  ...ExecutionCommon,
  candidates: z.record(CandidateName, Candidate).refine((candidates) => Object.keys(candidates).length > 0, "a task needs at least one candidate"),
});
export type CandidatesExecution = z.infer<typeof CandidatesExecution>;

/**
 * A task's execution has a given context change, an optimization of its own that searches for one, neither, when it
 * runs the change of its definition's `search`, or named candidates, each one of those changes.
 */
export const TaskExecution = z.union([FixedExecution, SearchExecution, SharedSearchExecution, CandidatesExecution]);
export type TaskExecution = z.infer<typeof TaskExecution>;

export const TaskExperiment = z.object({
  trialsPerVariant: z.int().positive(),
  /** The pass rate the candidate must reach, an experiment input rather than a measured value. */
  target: z.number().gt(0).lte(1),
});

/** One task: how its trials run, how their outcomes are judged, and how many trials the comparison needs. */
export const Task = z.object({ execution: TaskExecution, judgment: Rubric, experiment: TaskExperiment });
export type Task = z.infer<typeof Task>;

const TaskId = z.string().regex(/^[a-z0-9-]+$/);

/**
 * One search for a context change across `tasks`: each GEPA example is one task's trial slot, and the selected change
 * then runs in the experiment of every task with a {@link SharedSearchExecution}.
 */
export const DefinitionSearch = z
  .object({ tasks: z.array(TaskId).min(1), optimization: ContextOptimization })
  .refine(({ tasks }) => new Set(tasks).size === tasks.length, "search task IDs must be unique")
  .refine(({ tasks, optimization }) => tasks.length * optimization.trialsPerProposal >= 2, "a search needs at least two examples: tasks times trials per proposal");
export type DefinitionSearch = z.infer<typeof DefinitionSearch>;

/**
 * Tasks whose results decide together whether the candidate is accepted: their passes are pooled, and the candidate
 * must pass strictly more of them than the baseline. Each task's own decision is still reported.
 */
export const Holdout = z.array(TaskId).min(1);

/** What an experiment definition's default export resolves to: the parts every task shares, and the tasks by ID. */
export const Definition = z
  .object({
    /** `model` serves judge and optimizer calls, and task sessions unless `sessionModel` is given. */
    environment: z.object({ model: Model, sessionModel: ClaudeAgentModel.optional() }),
    execution: z.object({ harness: ExecutionHarness, fixture: FixtureSource }),
    judgment: z.object({ reference: Reference.optional() }),
    search: DefinitionSearch.optional(),
    holdout: Holdout.optional(),
    /**
     * Checks every task's baseline once its judgments are frozen and before any search or candidate trial starts, such
     * as whether the baseline reproduces a historical decision. It returns null to go on, or why the run stops there.
     * It runs only when every baseline is complete: a baseline trial without an outcome or judgment stops the run.
     */
    checkBaseline: z.custom<(baselines: Record<string, BaselineSummary>) => string | null>((value) => typeof value === "function").optional(),
    tasks: z.record(TaskId, Task).refine((tasks) => Object.keys(tasks).length > 0, "a definition needs at least one task"),
  })
  .superRefine(({ environment, search, holdout, tasks }, context) => {
    const issue = (message: string) => context.addIssue({ code: "custom", message });
    const shared = Object.entries(tasks).filter(
      ([, task]) =>
        SharedSearchExecution.safeParse(task.execution).success ||
        ("candidates" in task.execution && Object.values(task.execution.candidates).some((candidate) => "search" in candidate)),
    );
    for (const [id, task] of Object.entries(tasks)) {
      if (task.execution.replay && !environment.sessionModel) {
        issue(`task ${id} replays a conversation, which needs a Claude Agent sessionModel`);
      }
    }
    if (shared.length > 0 && !search) {
      issue("a task with neither a context change nor an optimization needs the definition's search");
    }
    for (const id of search?.tasks ?? []) {
      if (!tasks[id] || !shared.some(([sharedId]) => sharedId === id)) {
        issue(`search task ${id} must be a task that runs the definition's search`);
      }
    }
    // Every task that runs the search's change, holdout tasks too, so the change cannot write a task's answer.
    for (const [id, task] of shared) {
      if (search && !editableIsNotOutcome(search.optimization.editablePaths, task.execution)) {
        issue(`editable paths must not be task ${id}'s outcome files or withheld files`);
      }
    }
    for (const id of holdout ?? []) {
      if (!tasks[id] || search?.tasks.includes(id)) {
        issue(`holdout task ${id} must be a task the search does not run on`);
      }
    }
  });
export type Definition = z.infer<typeof Definition>;

/**
 * The resolved configuration of one run, written to the run's `run.json`: the definition's shared parts with the
 * limits the run applied, and the selected tasks with their checks but without the judge's materials or example,
 * which the definition rebuilds from its commits.
 */
export const RunConfiguration = z.object({
  run: z.object({ id: z.string(), started: z.iso.datetime(), definition: z.object({ path: z.string() }) }),
  environment: z.object({
    runtime: z.object({ platform: z.string(), node: z.string() }),
    model: Model.extend({ maxRequestsPerSession: z.int().positive() }),
    sessionModel: ClaudeAgentModel.optional(),
  }),
  execution: z.object({ harness: ExecutionHarness.extend({ sessionTimeoutMinutes: z.number().positive() }), fixture: FixtureSource }),
  judgment: z.object({
    judgmentTimeoutMinutes: z.number().positive(),
    judgmentsPerOutcome: z.literal(1),
    reference: Reference.optional(),
  }),
  experiment: z.object({
    orchestration: z.object({ concurrency: z.int().positive(), order: z.literal("shuffled"), budgetUSD: z.number().positive() }),
    /** The candidate is accepted when its pass rate is strictly higher than the baseline's and at least the target. */
    acceptance: z.literal("higher-than-baseline-and-at-least-target"),
    search: DefinitionSearch.optional(),
    holdout: Holdout.optional(),
  }),
  tasks: z.record(
    TaskId,
    z.object({
      /**
       * Without its replay and scenario, which can hold private conversation and data; `replay` identifies the replay
       * and `scenario` holds each scenario file's SHA-256 instead.
       */
      execution: TaskExecution,
      replay: z.object({ messages: z.int().positive(), sha256: z.string() }).optional(),
      scenario: z.record(FixturePath, z.string()).optional(),
      judgment: z.object({
        checks: z.object({
          required: z.array(z.string()),
          reported: z.array(z.string()),
          precision: z.array(z.string()),
          recall: z.array(z.string()),
        }),
      }),
      experiment: TaskExperiment,
    }),
  ),
});
export type RunConfiguration = z.infer<typeof RunConfiguration>;

/** The starting content of one context file an optimization may change: the fixture's file after its base edits. */
export const Context = z.object({ path: FixturePath, content: z.string() });
export type Context = z.infer<typeof Context>;

/** A context change the optimizer generated, numbered in the order it was first evaluated. */
export const Proposal = z.object({ id: z.string(), contextChange: ContextChange });
export type Proposal = z.infer<typeof Proposal>;

/** One judged search trial, as the optimizer learns from it: the agent's response and the judge's reasons for the required checks it failed. */
export const TrialFeedback = z.object({ trialId: z.string(), passed: z.boolean(), response: z.string(), reasons: z.array(z.string()) });
export type TrialFeedback = z.infer<typeof TrialFeedback>;

/**
 * The judged search trials of one context. `incomplete` means a trial has no outcome or no judgment, so the context
 * has no score and the search stops.
 */
export const ContextScore = z.discriminatedUnion("kind", [
  z.object({ kind: z.literal("scored"), feedback: z.array(TrialFeedback), costUSD: z.number() }),
  z.object({ kind: z.literal("incomplete"), errors: z.array(z.string()), costUSD: z.number() }),
]);
export type ContextScore = z.infer<typeof ContextScore>;

/** A proposal's search score: the fraction of its search trials that passed. */
export const ProposalResult = z.object({ proposal: Proposal, score: z.number(), feedback: z.array(TrialFeedback) });
export type ProposalResult = z.infer<typeof ProposalResult>;

/**
 * What a search produced. `starting` is the reference score of the unchanged context. `selectedChange` is the
 * proposal with the highest search score, the first generated on ties, among those scoring strictly higher than
 * `starting`; null when none does.
 */
export const OptimizationResult = z.object({
  starting: z.object({ score: z.number(), feedback: z.array(TrialFeedback) }),
  proposals: z.array(ProposalResult),
  /** Generated texts refused before they ran: they named a file of the task's change or were not plain file content. */
  rejected: z.array(z.string()),
  selectedChange: ContextChange.nullable(),
  cost: z.object({ searchUSD: z.number(), optimizerUSD: z.number(), trials: z.int(), optimizerCalls: z.int() }),
});
export type OptimizationResult = z.infer<typeof OptimizationResult>;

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
  stopCondition: StopCondition,
  /** Workspace-relative directory put first on the session's PATH. */
  bin: FixturePath.optional(),
  /** An integration the session's model needs, connected in the fresh database before the session starts. */
  connect: z.object({ integrationID: z.string(), methodID: z.string() }).optional(),
});
export type SessionRequest = z.infer<typeof SessionRequest>;

/** One question of a form the agent raised with OpenCode's `question` tool, and the options it offered. */
export const QuestionPrompt = z.object({
  question: z.string(),
  header: z.string(),
  options: z.array(z.object({ label: z.string(), description: z.string() })),
  multiple: z.boolean().optional(),
});
export type QuestionPrompt = z.infer<typeof QuestionPrompt>;

/**
 * How a session ended. `finished`: it went idle by itself, with OpenCode's outcome, such as `succeeded` or `failed`.
 * `stopped`: the runner interrupted it because its stop file appeared. `asked`: the runner interrupted it because it
 * raised a question form, with the form's questions. In both, the interrupt is what ended it.
 */
export const SessionEnd = z.discriminatedUnion("kind", [
  z.object({ kind: z.literal("finished"), outcome: z.string() }),
  z.object({ kind: z.literal("stopped"), path: FixturePath }),
  z.object({ kind: z.literal("asked"), questions: z.array(QuestionPrompt).min(1) }),
]);
export type SessionEnd = z.infer<typeof SessionEnd>;

/** What one OpenCode session reported about itself, read from its messages. */
export const SessionReport = z.object({
  response: z.string(),
  end: SessionEnd,
  models: z.array(ModelRef),
  /** The agents its assistant messages ran as. */
  agents: z.array(z.string()),
  /** Workspace-relative paths the agent read, and `skill:<id>` for each skill it loaded. */
  filesRead: z.array(z.string()),
  /** OpenCode's figure; for a Claude Agent session, which OpenCode reports as free, the relay's usage priced instead. */
  costUSD: z.number(),
  tokens: z.object({ input: z.int(), output: z.int(), reasoning: z.int() }),
});
export type SessionReport = z.infer<typeof SessionReport>;

/** One Messages response's model and tokens, as the relay saw them. */
export const MessagesUsage = z.object({ model: z.string(), input: z.int(), output: z.int(), cacheWrite: z.int(), cacheRead: z.int() });

/**
 * What the relay saw of a Claude Agent session's model requests, all of which passed its checks: agent steps, with
 * tools, and auxiliary requests, such as session titles, and each response's usage.
 */
export const RelayRecord = z.object({
  /**
   * Each agent step in order: the `thinking` configuration and effort it requested, and the thinking blocks its
   * response held. No block does not show thinking was off: adaptive thinking may skip it.
   */
  agentSteps: z.array(z.object({ thinking: z.json(), effort: z.string(), thinkingBlocks: z.int() })),
  auxiliaryRequests: z.int(),
  usage: z.array(MessagesUsage),
  /** SHA-256 of the replay as the trial's variant rendered it, with `<workspace>` for the workspace path. */
  replaySha256: z.string().optional(),
});
export type RelayRecord = z.infer<typeof RelayRecord>;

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
    relay: RelayRecord.optional(),
  }),
  z.object({ kind: z.literal("error"), trialId: z.string(), error: z.string() }),
]);
export type Outcome = z.infer<typeof Outcome>;

/** What one model call made outside a session, such as a judge call, answered, and its usage. */
export const ModelReport = z.object({
  response: z.string(),
  model: ModelRef,
  costUSD: z.number(),
  tokens: z.object({ input: z.int(), output: z.int(), reasoning: z.int() }),
});
export type ModelReport = z.infer<typeof ModelReport>;

/** A judge call that did not complete, that the model refused, or whose reply did not validate as a verdict: why, and what it answered and cost. */
export const InvalidReply = z.object({ error: z.string(), report: ModelReport });
export type InvalidReply = z.infer<typeof InvalidReply>;

/**
 * A judge's answer for one blinded outcome, keyed by its blind ID so the judge never sees the variant.
 * `invalidReplies`, oldest first, is present only when a judge call's reply was not a valid verdict.
 */
export const Judgment = z.discriminatedUnion("kind", [
  z.object({
    kind: z.literal("scored"),
    blindId: z.string(),
    checks: z.record(z.string(), z.object({ passed: z.boolean(), reason: z.string() })),
    report: ModelReport,
    invalidReplies: z.array(InvalidReply).optional(),
  }),
  z.object({ kind: z.literal("error"), blindId: z.string(), error: z.string(), invalidReplies: z.array(InvalidReply).optional() }),
]);
export type Judgment = z.infer<typeof Judgment>;

export const VariantSummary = z.object({ trials: z.int(), scored: z.int(), passes: z.int(), passRate: z.number().nullable() });
export type VariantSummary = z.infer<typeof VariantSummary>;

/**
 * A task's baseline as `checkBaseline` sees it: its summary and, for each rubric check, how many scored judgments
 * passed and failed it, counted from the frozen judgments without any trial or outcome.
 */
export const BaselineSummary = VariantSummary.extend({ checks: z.record(z.string(), z.object({ passed: z.int(), failed: z.int() })) });
export type BaselineSummary = z.infer<typeof BaselineSummary>;

const Decision = z.enum(["accepted", "not-accepted", "incomplete"]);

/**
 * The experiment's decision for each candidate against the one baseline. `incomplete` means a trial of the baseline
 * or of that candidate has no outcome or no judgment, so they cannot be compared; `accepted` means the candidate's
 * observed pass rate is strictly higher and meets the target. `not-accepted` with no trials means its search selected
 * no change, so it was not compared.
 */
export const ExperimentResult = z.object({
  experimentId: z.string(),
  target: z.number(),
  baseline: VariantSummary,
  candidates: z.record(CandidateName, VariantSummary.extend({ decision: Decision })),
});
export type ExperimentResult = z.infer<typeof ExperimentResult>;

/**
 * The pooled decision over a definition's holdout tasks, for each candidate name they share. `incomplete` means a
 * holdout task has an incomplete comparison for it or no result. A task whose search selected no change has a
 * `not-accepted` result with no trials, so it pools no passes.
 */
export const HoldoutResult = z.object({
  tasks: z.array(z.string()),
  baseline: z.object({ trials: z.int(), passes: z.int() }),
  /** `target` is the candidate's pooled target: each task's target weighted by its trials. */
  candidates: z.record(CandidateName, z.object({ trials: z.int(), passes: z.int(), target: z.number().nullable(), decision: Decision })),
});
export type HoldoutResult = z.infer<typeof HoldoutResult>;
