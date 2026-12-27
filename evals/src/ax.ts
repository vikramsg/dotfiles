/**
 * Context search with Ax's GEPA and ACE optimizers (https://github.com/ax-llm/ax).
 *
 * GEPA rewrites editable context files; ACE appends a learned playbook to one file. Both learn from fresh sandboxed
 * trials and blind judgments, remembering each (context, example) they score. A trial scores the fraction of required
 * checks it passed, so an optimizer sees partial progress before any trial passes.
 *
 * Ax catches adapter and model-call failures and carries on. So the first failure, including an incomplete score or a
 * spent budget, is kept here: no trial or model call starts after it, and `optimizeContext` rejects with it.
 *
 * The search also halts once a context, the starting one or a proposal, passes every search trial: nothing can score
 * higher, so no trial or optimizer model call starts after it and `optimizeContext` returns what was scored.
 */
import { AxACE, AxAIOpenAIResponsesBase, AxGEPA, AxGen, AxSignature, axAIOpenAIResponsesDefaultConfig } from "@ax-llm/ax";
import type { AxACEPlaybook, AxAIFeatures, AxAIOpenAIResponsesRequest, AxAIService, AxGEPAAdapter, AxOptimizableComponent, AxProgrammable } from "@ax-llm/ax";
import { z } from "zod";
import type { ResponsesTransport } from "./judgment.ts";
import type { Context, ContextChange, ContextOptimization, ContextScore, FileEdit, Model, OptimizationResult, Proposal, ProposalResult, TrialFeedback } from "./models.ts";

export type SearchDeps = {
  /**
   * Runs fresh search trials of `proposal`, or of the starting context when it is null, one per example, and judges
   * them blind. A scored result lists its feedback in the order of `examples`.
   */
  evaluate(proposal: Proposal | null, examples: ReadonlyArray<Example>): Promise<ContextScore>;
  /** The authenticated transport for optimizer calls. */
  model: ResponsesTransport;
  /** False once no more paid work may start: the run was stopped or its budget is spent. */
  admit(): boolean;
  /** Records the cost of one optimizer model call. */
  spend(costUSD: number): void;
  /** Paths a proposal must not name, so that learned guidance stays general. */
  taskPaths: ReadonlyArray<string>;
};

/** One search example: a trial slot of one searched task. */
export type Example = { task: string; slot: number };
type AceExample = Example & { prompt: string };
type Prediction = { review: string; judgeReasons: Array<string> };
type EvaluateTexts = (texts: ReadonlyArray<string>, batch: ReadonlyArray<Example>) => Promise<Array<TrialFeedback>>;

const Usage = z.object({ usage: z.object({ input_tokens: z.number(), output_tokens: z.number() }) });
const OptimizerReply = z.object({
  status: z.string(),
  incomplete_details: z.object({ reason: z.string() }).nullish(),
  output: z.array(z.looseObject({ type: z.string(), phase: z.string().nullish() })).nullish(),
});
const AnswerMessage = z.object({
  content: z.array(z.object({ type: z.string(), text: z.string().optional() })),
});
const CuratorRequest = z.object({
  text: z.object({ format: z.object({ schema: z.object({ properties: z.object({ operations: z.object({}) }) }) }) }),
});
const curatorTarget = {
  section: z.string().trim().min(1),
  bulletId: z.string().trim().min(1).optional(),
  metadata: z.record(z.string(), z.unknown()).optional(),
};
const CuratorOperations = z.array(z.discriminatedUnion("type", [
  z.object({ ...curatorTarget, type: z.enum(["ADD", "UPDATE"]), content: z.string().trim().min(1) }),
  z.object({ ...curatorTarget, type: z.literal("REMOVE"), content: z.string().optional() }),
]));
const EncodedOperations = z.string().transform((value, context) => {
  let decoded: unknown;
  try {
    decoded = JSON.parse(value);
  } catch {
    context.addIssue({ code: "custom", message: "expected JSON-encoded operations" });
    return z.NEVER;
  }
  const result = CuratorOperations.safeParse(decoded);
  if (!result.success) {
    context.addIssue({ code: "custom", message: "invalid encoded operations" });
    return z.NEVER;
  }
  return result.data;
});
// Azure's strict schema carries Ax's JSON fields as JSON-encoded strings.
const CuratorReply = z.object({ operations: z.union([CuratorOperations, EncodedOperations]) });

function validateCuratorReply(text: string): void {
  try {
    CuratorReply.parse(JSON.parse(text));
  } catch (error) {
    throw new Error("invalid ACE Curator operations", { cause: error });
  }
}

const componentKey = (path: string) => `context:${path}`;
const exampleKey = ({ task, slot }: Example) => JSON.stringify([task, slot]);
const notRun = () => new Error("contexts are scored through the GEPA adapter");
const refused = () => new Response(null, { status: 403, statusText: "Refused after the search failed" });

/** Why a generated text cannot be a context file, or undefined when it can. */
function proposalProblem(value: string, taskPaths: ReadonlyArray<string>): string | undefined {
  const named = taskPaths.find((path) => value.includes(path));
  if (named !== undefined) {
    return `It names ${named}, a path specific to the task. Write guidance that holds for any change.`;
  }
  return undefined;
}

/**
 * Selects the proposal with the highest search score, the first generated on ties, among those that score strictly
 * higher than the starting context; undefined when none does. Scores within 1e-9 of each other are equal.
 */
function selectProposal(startingScore: number, proposals: ReadonlyArray<ProposalResult>): ProposalResult | undefined {
  // Equal means of fractional trial scores, such as of 0.3, 0.2 and 0.1 and of 0.1, 0.2 and 0.3, differ in their last
  // bits after floating-point summation, which would break ties by summation order.
  const tolerance = 1e-9;
  return proposals.reduce<ProposalResult | undefined>((best, result) => (result.score > (best?.score ?? startingScore) + tolerance ? result : best), undefined);
}

type Evaluation = { proposal: Proposal | null; examples: Map<string, TrialFeedback> };
type SearchProgress = {
  halt?: { kind: "failed"; error: Error } | { kind: "perfect" } | { kind: "capped" };
  cost: OptimizationResult["cost"];
  evaluated: Map<string, Evaluation>;
};

function changeOf(contexts: ReadonlyArray<Context>, texts: ReadonlyArray<string>, optimization: ContextOptimization): ContextChange | null {
  const edits = contexts.flatMap((context, index): Array<FileEdit> => {
    const text = texts[index] ?? context.content;
    if (text === context.content) {
      return [];
    }
    return [{ kind: "modify", path: context.path, find: context.content, replace: text }];
  });
  return edits.length === 0 ? null : { description: optimization.optimizer === "ace" ? "Generated by Ax ACE" : "Generated by Ax GEPA", edits };
}

function proposalEvaluator(
  optimization: ContextOptimization,
  contexts: ReadonlyArray<Context>,
  exampleCount: number,
  deps: Pick<SearchDeps, "admit" | "evaluate">,
  progress: SearchProgress,
  fail: (error: Error) => never,
): EvaluateTexts {
  const { evaluated, cost } = progress;
  return async (texts, batch) => {
    if (progress.halt?.kind === "failed") {
      throw progress.halt.error;
    }
    const key = JSON.stringify(texts);
    let entry = evaluated.get(key);
    const missing = [...new Map(batch.map((example) => [exampleKey(example), { task: example.task, slot: example.slot }])).values()].filter(
      (example) => !entry?.examples.has(exampleKey(example)),
    );
    if (missing.length > 0 && progress.halt) {
      throw new Error("not started: the search already ended");
    }
    if (!entry) {
      const change = changeOf(contexts, texts, optimization);
      const proposals = [...evaluated.values()].filter((value) => value.proposal !== null).length;
      if (change && proposals >= optimization.maxProposals) {
        fail(new Error(`the optimizer asked to evaluate more than ${optimization.maxProposals} proposals`));
      }
      entry = { proposal: change ? { id: `p${proposals + 1}`, contextChange: change } : null, examples: new Map() };
      evaluated.set(key, entry);
    }
    const judged = entry.examples;
    if (missing.length > 0) {
      if (!deps.admit()) {
        fail(new Error("not started: the run was stopped or the budget was spent"));
      }
      const score = await deps.evaluate(entry.proposal, missing).catch((error: unknown) => fail(error instanceof Error ? error : new Error(String(error))));
      cost.searchUSD += score.costUSD;
      cost.trials += missing.length;
      if (score.kind === "incomplete") {
        fail(new Error(`search trials are incomplete: ${score.errors.join("; ")}`));
      } else {
        missing.forEach((example, index) => {
          const feedback = score.feedback[index] ?? fail(new Error(`no feedback for ${exampleKey(example)}`));
          judged.set(exampleKey(example), feedback);
        });
      }
      if (judged.size === exampleCount && [...judged.values()].every((feedback) => feedback.passed)) {
        progress.halt ??= { kind: "perfect" };
      } else if (optimization.optimizer === "ace" && evaluated.size === optimization.maxProposals + 1) {
        progress.halt ??= { kind: "capped" };
      }
    }
    return batch.map((example) => judged.get(exampleKey(example)) ?? fail(new Error(`no feedback for ${exampleKey(example)}`)));
  };
}

function optimizerAnswer(body: unknown): string {
  const reply = OptimizerReply.safeParse(body);
  if (!reply.success) {
    throw new Error("invalid Responses API reply");
  }
  const { status, incomplete_details: incomplete, output } = reply.data;
  if (status !== "completed") {
    throw new Error(`response status is ${status}${incomplete ? `: ${incomplete.reason}` : ""}`);
  }
  // Ax takes the last non-commentary message as the result. Reasoning and commentary are not answers.
  const message = output?.findLast((item) => item.type === "message" && item.phase !== "commentary");
  const answer = AnswerMessage.safeParse(message);
  const parts = answer.success ? answer.data.content : [];
  if (parts.some((part) => part.type === "refusal")) {
    throw new Error("the optimizer model refused");
  }
  const text = parts.filter((part) => part.type === "output_text").map((part) => part.text).join("");
  if (!text.trim()) {
    throw new Error("response has no output with answer text");
  }
  return text;
}

/** Bills before checking the answer. Ax retries thrown failures and server errors, so return a refusal on failure. */
function optimizerFetch(
  optimization: ContextOptimization,
  price: Model["price"],
  deps: Pick<SearchDeps, "model" | "admit" | "spend">,
  progress: SearchProgress,
): typeof fetch {
  return async (input, init) => {
    if (!progress.halt && !deps.admit()) {
      progress.halt = { kind: "failed", error: new Error("not started: the run was stopped or the budget was spent") };
    }
    if (progress.halt) {
      return refused();
    }
    progress.cost.optimizerCalls += 1;
    let response: Response | undefined;
    try {
      response = await deps.model.fetch(input, init);
      if (!response.ok) {
        throw new Error(`HTTP ${response.status}`);
      }
      const body: unknown = await response.clone().json();
      const usage = Usage.safeParse(body);
      if (usage.success) {
        const tokens = usage.data.usage;
        const costUSD = (tokens.input_tokens * price.inputUSDPerMillion + tokens.output_tokens * price.outputUSDPerMillion) / 1e6;
        progress.cost.optimizerUSD += costUSD;
        deps.spend(costUSD);
      }

      const text = optimizerAnswer(body);
      if (!usage.success) {
        throw new Error("the optimizer model reported no token usage");
      }
      if (optimization.optimizer === "ace" && typeof init?.body === "string" && CuratorRequest.safeParse(JSON.parse(init.body)).success) {
        validateCuratorReply(text);
      }
      return response;
    } catch (error) {
      progress.halt = { kind: "failed", error: new Error(`the optimizer model call failed: ${error instanceof Error ? error.message : String(error)}`) };
      // Ax will not consume a rejected response's original body.
      await response?.body?.cancel();
      return refused();
    }
  };
}

function optimizerClient(model: Pick<Model, "id" | "variant">, url: string, fetch: typeof globalThis.fetch): AxAIService {
  /**
   * Ax's defaults for this client, except that every answer is a JSON object under a strict schema. Ax's plain-text
   * answer format asks for one `field: value` pair per line, so the optimizer model put a whole multi-line file on one
   * line as a JSON-quoted string; in a JSON object the file is a string value with real line breaks once parsed.
   */
  const features: AxAIFeatures = {
    functions: true,
    streaming: false,
    structuredOutputs: true,
    structuredOutputModes: ["native"],
    requiresStructuredOutput: true,
    media: {
      images: { supported: false, formats: [] },
      audio: { supported: false, formats: [] },
      files: { supported: false, formats: [], uploadMethod: "none" },
      urls: { supported: false, webSearch: false, contextFetching: false },
    },
    caching: { supported: false, types: [] },
    thinking: false,
    multiTurn: true,
  };
  // The base class, because Ax's ready-made Responses client accepts only the OpenAI model names Ax knows.
  return new AxAIOpenAIResponsesBase<string, string, string, AxAIOpenAIResponsesRequest<string>>({
    // Ax requires a key. The bound transport supplies authentication.
    apiKey: "evals-transport",
    apiURL: url,
    config: { ...axAIOpenAIResponsesDefaultConfig(), model: model.id, reasoningEffort: model.variant, stream: false },
    options: { fetch },
    supportFor: features,
    // Ax knows nothing about this deployment, so it would send sampling settings the model rejects.
    modelInfo: [{ name: model.id, notSupported: { temperature: true, topP: true } }],
  });
}

/** Searches the starting context with fresh, blinded trials and selects only a change that improves its score. */
export async function optimizeContext(
  optimization: ContextOptimization,
  search: { tasks: ReadonlyArray<{ id: string; prompt: string }>; model: Pick<Model, "id" | "variant" | "price"> },
  contexts: ReadonlyArray<Context>,
  deps: SearchDeps,
): Promise<OptimizationResult> {
  const progress: SearchProgress = { evaluated: new Map(), cost: { searchUSD: 0, optimizerUSD: 0, trials: 0, optimizerCalls: 0 } };
  const fail = (error: Error): never => {
    progress.halt ??= { kind: "failed", error };
    throw progress.halt.kind === "failed" ? progress.halt.error : error;
  };
  const examples = search.tasks.flatMap(({ id, prompt }) =>
    Array.from({ length: optimization.trialsPerProposal }, (_, slot) => ({ task: id, slot, prompt })),
  );
  const evaluate = proposalEvaluator(optimization, contexts, examples.length, deps, progress, fail);
  const fetch = optimizerFetch(optimization, search.model.price, deps, progress);
  const model = optimizerClient(search.model, deps.model.url, fetch);
  const rejected: Array<string> = [];
  const validate = (text: string) => {
    const problem = proposalProblem(text, deps.taskPaths);
    if (problem !== undefined) {
      rejected.push(text);
    }
    return problem;
  };
  if (optimization.optimizer === "ace") {
    const [context] = contexts;
    if (contexts.length !== 1 || context?.path !== optimization.editablePaths[0]) {
      throw new Error(`ACE needs the starting content of ${optimization.editablePaths[0]}`);
    }
    await optimizeWithAce(optimization.ace, model, examples, context, evaluate, validate, () => progress.halt !== undefined, fail);
  } else {
    const gepaExamples = examples.map(({ task, slot }) => ({ task, slot }));
    await optimizeWithGepa(optimization.maxProposals, model, gepaExamples, contexts, search.tasks, evaluate, validate, (message) => {
      progress.halt ??= { kind: "failed", error: new Error(message) };
    });
  }
  if (progress.halt?.kind === "failed") {
    throw progress.halt.error;
  }
  return collectScores(progress, rejected);
}

function collectScores({ evaluated, cost }: SearchProgress, rejected: Array<string>): OptimizationResult {
  const scored = [...evaluated.values()].map(({ proposal, examples: judged }) => {
    const feedback = [...judged.values()];
    return { proposal, score: feedback.reduce((sum, trial) => sum + trial.score, 0) / feedback.length, feedback };
  });
  const starting = scored.find((entry) => entry.proposal === null);
  if (!starting) {
    throw new Error("the optimizer never evaluated the starting context");
  }
  const proposals = scored.flatMap(({ proposal, score, feedback }) => (proposal ? [{ proposal, score, feedback }] : []));
  return {
    starting: { score: starting.score, feedback: starting.feedback },
    proposals,
    rejected,
    selectedChange: selectProposal(starting.score, proposals)?.proposal.contextChange ?? null,
    cost,
  };
}

async function optimizeWithGepa(
  maxProposals: number,
  model: AxAIService,
  examples: ReadonlyArray<Example>,
  contexts: ReadonlyArray<Context>,
  tasks: ReadonlyArray<{ prompt: string }>,
  evaluate: EvaluateTexts,
  validate: (value: string) => string | undefined,
  fail: (message: string) => void,
): Promise<void> {
  const adapter: AxGEPAAdapter<Example, Prediction, Prediction> = {
    async evaluate(batch, candidate, captureTraces) {
      const texts = contexts.map((context) => candidate[componentKey(context.path)] ?? context.content);
      const rows = await evaluate(texts, batch);
      const outputs = rows.map((row) => ({ review: row.response, judgeReasons: row.reasons }));
      return { outputs, scores: rows.map((row) => row.score), trajectories: captureTraces ? outputs : null };
    },
    make_reflective_dataset(_candidate, evalBatch, componentsToUpdate) {
      const rows = evalBatch.outputs.map((output, index) => ({ score: evalBatch.scores[index] ?? 0, output }));
      return Object.fromEntries(componentsToUpdate.map((key) => [key, rows]));
    },
  };
  const components = contexts.map(
    (context): AxOptimizableComponent => ({
      key: componentKey(context.path),
      kind: "context-file",
      current: context.content,
      description: `The whole of ${context.path}, guidance an agent in this repository reads when asked: ${[...new Set(tasks.map((task) => `“${task.prompt}”`))].join(" or ")}`,
      constraints:
        "Return the whole file. State general principles and reconcile conflicting guidance so the change helps on any task in this repository. Do not name files, features, commands, flags, numbers or wording from the change the agent worked on, and do not encode task-specific rules using synonyms.",
      validate: (value) => validate(value) ?? true,
    }),
  );
  const signature = AxSignature.create("task:string, slot:number -> review:string, judgeReasons:string[]");
  // GEPA reads and updates components through this program but scores only through the adapter, so it never runs.
  const program: AxProgrammable<Example, Prediction> = {
    getSignature: () => signature,
    forward: () => Promise.reject(notRun()),
    async *streamingForward() {
      yield await Promise.reject(notRun());
    },
    getId: () => "context",
    setId: () => {},
    getTraces: () => [],
    setDemos: () => {},
    applyOptimization: () => {},
    getOptimizableComponents: () => components,
    applyOptimizedComponents: () => {},
    getUsage: () => [],
    getChatLog: () => [],
    resetUsage: () => {},
  };

  const optimizer = new AxGEPA({
    studentAI: model,
    teacherAI: model,
    numTrials: maxProposals,
    earlyStoppingTrials: maxProposals,
    minibatch: false,
    // Ax reports a failed optimizer model call here and otherwise keeps the current text. A call refused because the
    // search halted at a perfect score is not a failure.
    logger: (data) => {
      if (data.name === "Notification" && data.id === "gepa_teacher") {
        fail(data.value);
      }
    },
  });
  // Every distinct text is run once per example; the bound only has to cover GEPA's repeated, remembered evaluations.
  const maxMetricCalls = examples.length * (1 + 5 * maxProposals);
  await optimizer.compile(program, examples, () => 0, { gepaAdapter: adapter, validationExamples: examples, maxMetricCalls, skipPerfectScore: false });
}

function renderPlaybook(context: Context, playbook: AxACEPlaybook): string {
  const sections = Object.entries(playbook.sections).flatMap(([heading, section]) => {
    if (section.length === 0) {
      return [];
    }
    const bullets = section.map(({ content }) => `- ${content.replaceAll("\r\n", "\n").replaceAll(/\n(?=[^\n])/g, "\n  ")}`);
    return [`### ${heading}\n\n${bullets.join("\n")}`];
  });
  if (sections.length === 0) {
    return context.content;
  }
  const separator = context.content === "" || context.content.endsWith("\n\n") ? "" : context.content.endsWith("\n") ? "\n" : "\n\n";
  return `${context.content}${separator}## Learned guidance\n\n${sections.join("\n\n")}\n`;
}

async function optimizeWithAce(
  settings: Extract<ContextOptimization, { optimizer: "ace" }>["ace"],
  model: AxAIService,
  examples: ReadonlyArray<AceExample>,
  context: Context,
  evaluate: EvaluateTexts,
  validate: (value: string) => string | undefined,
  stopped: () => boolean,
  fail: (error: Error) => never,
): Promise<void> {
  await evaluate([context.content], examples);
  if (stopped()) {
    return;
  }

  const guidance = "State general repository principles only; never name specific task files, features, flags, commands or wording from the examples.";
  const baseInstruction = `${guidance}\n\nStarting repository guidance (read-only):\n\n${context.content}`;
  const initialPlaybook: AxACEPlaybook = {
    version: 1,
    // ACE starts without sections; with dynamic sections disabled the Curator needs a section it can write to.
    sections: { Guidelines: [] },
    stats: { bulletCount: 0, helpfulCount: 0, harmfulCount: 0, tokenEstimate: 0 },
    updatedAt: new Date().toISOString(),
    // The Reflector and Curator see the playbook, not the program's base instruction.
    description: baseInstruction,
  };
  const ace = new AxACE({
    studentAI: model,
    teacherAI: model,
    // ACE catches teacher errors. AxGen exposes reply failures through its debug logger before retrying.
    teacherOptions: {
      debug: true,
      logger: (data) => {
        if (data.name === "ValidationError" || data.name === "RefusalError") {
          const message = data.error instanceof Error ? data.error.message : String(data.error);
          fail(new Error(`the optimizer model reply failed: ${message}`));
        }
      },
    },
  }, { ...settings, initialPlaybook, maxSerializedFieldChars: Infinity });
  const program = new AxGen<AceExample, Prediction>("task:string, slot:number, prompt:string -> review:string, judgeReasons:string[]");
  program.setDescription(baseInstruction);
  let lastValid = { text: context.content, playbook: initialPlaybook };
  const refusedTexts = new Set<string>();
  const validTextOf = (playbook: AxACEPlaybook): string | undefined => {
    const text = renderPlaybook(context, playbook);
    if (refusedTexts.has(text)) {
      return undefined;
    }
    if (text === context.content || validate(text) === undefined) {
      return text;
    }
    refusedTexts.add(text);
    return undefined;
  };

  // ACE calls forward and then the metric serially. Its public playbook is the structured form of the instruction it set.
  const finished = new Error("ACE search finished");
  let score = 0;
  program.forward = async (_ai, { task, slot }: Example) => {
    if (stopped()) {
      throw finished;
    }
    const playbook = ace.getPlaybook();
    const text = validTextOf(playbook);
    if (text === undefined) {
      // Reflection must see the playbook that produced the feedback, even when this candidate was rejected.
      ace.hydrate(program, { baseInstruction, playbook: lastValid.playbook, artifact: ace.getArtifact() });
    } else {
      lastValid = { text, playbook };
    }
    const judged = await evaluate([lastValid.text], examples);
    const feedback = judged[examples.findIndex((example) => example.task === task && example.slot === slot)];
    if (!feedback) {
      throw new Error(`no feedback for ${task} slot ${slot}`);
    }
    score = feedback.score;
    return { review: feedback.response, judgeReasons: feedback.reasons };
  };
  try {
    const result = await ace.compile(program, examples, () => {
      // AxACE's compile loop has no early-stop option. Stop before it requests more reflection or curation.
      if (stopped()) {
        throw finished;
      }
      return score;
    });
    if (!stopped()) {
      const text = validTextOf(result.playbook);
      if (text !== undefined) {
        await evaluate([text], examples);
      }
    }
  } catch (error) {
    if (error !== finished) {
      throw error;
    }
  }
}
