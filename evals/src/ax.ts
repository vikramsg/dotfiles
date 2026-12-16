/**
 * Context search with Ax's GEPA optimizer (https://github.com/ax-llm/ax). This is the only module that uses Ax.
 *
 * GEPA treats each editable context file as one text component, and each trial slot of each searched task as one
 * example. Ax's own reflection step asks the optimizer model for new text, and GEPA scores each text through an adapter
 * that runs fresh sandboxed trials and blind judgments. Ax repeats evaluations of texts it has seen, so each (text,
 * example) is run once and remembered.
 *
 * Ax catches adapter and model-call failures and carries on. So the first failure, including an incomplete score or a
 * spent budget, is kept here: no trial or model call starts after it, and `optimizeContext` rejects with it.
 *
 * The search also halts once a context, the starting one or a proposal, passes every search trial: nothing can score
 * higher, so no trial or optimizer model call starts after it and `optimizeContext` returns what was scored.
 */
import { AxAIOpenAIResponsesBase, AxGEPA, AxSignature, axAIOpenAIResponsesDefaultConfig } from "@ax-llm/ax";
import type { AxAIFeatures, AxAIOpenAIResponsesRequest, AxGEPAAdapter, AxLoggerData, AxOptimizableComponent, AxProgrammable } from "@ax-llm/ax";
import { z } from "zod";
import type { Context, ContextChange, ContextOptimization, ContextScore, Model, OptimizationResult, Proposal, ProposalResult, TrialFeedback } from "./models.ts";

export type SearchDeps = {
  /**
   * Runs fresh search trials of `proposal`, or of the starting context when it is null, one per example, and judges
   * them blind. A scored result lists its feedback in the order of `examples`.
   */
  evaluate(proposal: Proposal | null, examples: ReadonlyArray<Example>): Promise<ContextScore>;
  /** The optimizer model's Responses API root, its Azure API key, and the fetch to call it with. */
  model: { url: string; apiKey: string; fetch: typeof fetch };
  /** False once no more paid work may start: the run was stopped or its budget is spent. */
  admit(): boolean;
  /** Records the cost of one optimizer model call. */
  spend(costUSD: number): void;
  /** Paths a proposal must not name, so that learned guidance stays general. */
  taskPaths: ReadonlyArray<string>;
};

/** One GEPA example: a trial slot of one searched task. */
export type Example = { task: string; slot: number };
type Prediction = { review: string; judgeReasons: Array<string> };

const Usage = z.object({ usage: z.object({ input_tokens: z.number(), output_tokens: z.number() }) });

const componentKey = (path: string) => `context:${path}`;
const notRun = () => new Error("contexts are scored through the GEPA adapter");
const refused = () => new Response(null, { status: 403, statusText: "Refused after the search failed" });

/** Why a generated text cannot be a context file, or undefined when it can: it must not name a file of the task's change. */
export function proposalProblem(value: string, taskPaths: ReadonlyArray<string>): string | undefined {
  const named = taskPaths.find((path) => value.includes(path));
  if (named !== undefined) {
    return `It names ${named}, a file of the change the agent worked on. Write guidance that holds for any change.`;
  }
  return undefined;
}

/**
 * Selects the proposal with the highest search score, the first generated on ties, among those that score strictly
 * higher than the starting context; undefined when none does.
 */
export function selectProposal(startingScore: number, proposals: ReadonlyArray<ProposalResult>): ProposalResult | undefined {
  return proposals.reduce<ProposalResult | undefined>((best, result) => (result.score > (best?.score ?? startingScore) ? result : best), undefined);
}

/**
 * Searches for a change to `contexts`, the starting content of the editable files, for `tasks`, each with the prompt
 * its agent gets. The optimizer model is `model`, the one model the run's sessions use, billed at its price.
 */
export async function optimizeContext(
  optimization: ContextOptimization,
  search: { tasks: ReadonlyArray<{ id: string; prompt: string }>; model: Pick<Model, "id" | "variant" | "price"> },
  contexts: ReadonlyArray<Context>,
  deps: SearchDeps,
): Promise<OptimizationResult> {
  /** Why the search halted, once it has: the first failure, or a context that passed every search trial. */
  let halt: { kind: "failed"; error: Error } | { kind: "perfect" } | undefined;
  const fail = (error: Error): never => {
    halt ??= { kind: "failed", error };
    throw halt.kind === "failed" ? halt.error : error;
  };
  const examples = search.tasks.flatMap((task) => Array.from({ length: optimization.trialsPerProposal }, (_, slot) => ({ task: task.id, slot })));
  const cost = { searchUSD: 0, optimizerUSD: 0, trials: 0, optimizerCalls: 0 };
  const rejected: Array<string> = [];
  /** Each distinct set of texts GEPA evaluated, in order: its proposal (none for the starting texts) and judged examples. */
  const evaluated = new Map<string, { proposal: Proposal | null; examples: Map<string, TrialFeedback> }>();
  const exampleKey = ({ task, slot }: Example) => JSON.stringify([task, slot]);

  const textsOf = (candidate: Readonly<Record<string, string>>) => contexts.map((context) => candidate[componentKey(context.path)] ?? context.content);
  const changeOf = (texts: ReadonlyArray<string>): ContextChange | null => {
    const edits = contexts.flatMap((context, index) => {
      const text = texts[index] ?? context.content;
      return text === context.content ? [] : [{ kind: "modify" as const, path: context.path, find: context.content, replace: text }];
    });
    return edits.length === 0 ? null : { description: "Generated by Ax GEPA", edits };
  };

  const adapter: AxGEPAAdapter<Example, Prediction, Prediction> = {
    async evaluate(batch, candidate, captureTraces) {
      if (halt?.kind === "failed") {
        throw halt.error;
      }
      const texts = textsOf(candidate);
      const key = JSON.stringify(texts);
      let entry = evaluated.get(key);
      const missing = [...new Map(batch.map((example) => [exampleKey(example), { task: example.task, slot: example.slot }])).values()].filter(
        (example) => !entry?.examples.has(exampleKey(example)),
      );
      if (missing.length > 0 && halt) {
        throw new Error("not started: a context already passed every search trial");
      }
      if (!entry) {
        const change = changeOf(texts);
        const proposals = [...evaluated.values()].filter((value) => value.proposal !== null).length;
        if (change && proposals >= optimization.maxProposals) {
          fail(new Error(`GEPA asked to evaluate more than ${optimization.maxProposals} proposals`));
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
            const feedback = score.feedback[index];
            if (!feedback) {
              fail(new Error(`no feedback for ${exampleKey(example)}`));
            } else {
              judged.set(exampleKey(example), feedback);
            }
          });
        }
        if (judged.size === examples.length && [...judged.values()].every((feedback) => feedback.passed)) {
          halt ??= { kind: "perfect" };
        }
      }
      const rows = batch.map((example) => judged.get(exampleKey(example)) ?? fail(new Error(`no feedback for ${exampleKey(example)}`)));
      const outputs = rows.map((row) => ({ review: row.response, judgeReasons: row.reasons }));
      return { outputs, scores: rows.map((row) => (row.passed ? 1 : 0)), trajectories: captureTraces ? outputs : null };
    },
    make_reflective_dataset(_candidate, evalBatch, componentsToUpdate) {
      const rows = evalBatch.outputs.map((output, index) => ({ score: evalBatch.scores[index] ?? 0, output }));
      return Object.fromEntries(componentsToUpdate.map((key) => [key, rows]));
    },
  };

  /**
   * Calls the optimizer model and bills the call. Once the search has halted, or paid work may not start, it answers
   * with a local 403 instead: Ax retries thrown errors and server errors, but not a refusal.
   */
  const meteredFetch: typeof fetch = async (input, init) => {
    if (!halt && !deps.admit()) {
      halt = { kind: "failed", error: new Error("not started: the run was stopped or the budget was spent") };
    }
    if (halt) {
      return refused();
    }
    cost.optimizerCalls += 1;
    let response: Response;
    let body: unknown;
    try {
      // Azure takes its key in `api-key`; Ax sends it as a bearer token.
      const headers = new Headers(init?.headers);
      headers.delete("authorization");
      headers.set("api-key", deps.model.apiKey);
      response = await deps.model.fetch(input, { ...init, headers });
      body = response.ok ? await response.clone().json() : undefined;
    } catch (error) {
      halt = { kind: "failed", error: new Error(`the optimizer model call failed: ${error instanceof Error ? error.message : String(error)}`) };
      return refused();
    }
    const usage = Usage.safeParse(body);
    if (!usage.success) {
      halt = { kind: "failed", error: new Error(response.ok ? "the optimizer model reported no token usage" : `the optimizer model call failed with HTTP ${response.status}`) };
      return refused();
    }
    const tokens = usage.data.usage;
    const { price } = search.model;
    const costUSD = (tokens.input_tokens * price.inputUSDPerMillion + tokens.output_tokens * price.outputUSDPerMillion) / 1e6;
    cost.optimizerUSD += costUSD;
    deps.spend(costUSD);
    return response;
  };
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
  const model = new AxAIOpenAIResponsesBase<string, string, string, AxAIOpenAIResponsesRequest<string>>({
    apiKey: deps.model.apiKey,
    apiURL: deps.model.url,
    config: { ...axAIOpenAIResponsesDefaultConfig(), model: search.model.id, reasoningEffort: search.model.variant, stream: false },
    options: { fetch: meteredFetch },
    supportFor: features,
    // Ax knows nothing about this deployment, so it would send sampling settings the model rejects.
    modelInfo: [{ name: search.model.id, notSupported: { temperature: true, topP: true } }],
  });

  const components = contexts.map(
    (context): AxOptimizableComponent => ({
      key: componentKey(context.path),
      kind: "context-file",
      current: context.content,
      description: `The whole of ${context.path}, guidance an agent in this repository reads when asked: ${[...new Set(search.tasks.map((task) => `“${task.prompt}”`))].join(" or ")}`,
      constraints:
        "Return the whole file. Change it only with guidance that would help on any change in this repository. Do not name files, features, commands, numbers or wording from the change the agent worked on.",
      validate: (value) => {
        const problem = proposalProblem(value, deps.taskPaths);
        if (problem === undefined) {
          return true;
        }
        rejected.push(value);
        return problem;
      },
    }),
  );
  const signature = AxSignature.create("task:string, slot:number -> review:string, judgeReasons:string[]");
  // GEPA reads and updates components through this program but scores only through the adapter, so it never runs.
  const program: AxProgrammable<Example, Prediction> = {
    getSignature: () => signature,
    forward: () => Promise.reject(halt?.kind === "failed" ? halt.error : notRun()),
    async *streamingForward() {
      yield await Promise.reject(halt?.kind === "failed" ? halt.error : notRun());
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
    numTrials: optimization.maxProposals,
    earlyStoppingTrials: optimization.maxProposals,
    minibatch: false,
    // Ax reports a failed optimizer model call here and otherwise keeps the current text. A call refused because the
    // search halted at a perfect score is not a failure.
    logger: (data: AxLoggerData) => {
      if (data.name === "Notification" && data.id === "gepa_teacher") {
        halt ??= { kind: "failed", error: new Error(data.value) };
      }
    },
  });
  // Every distinct text is run once per example; the bound only has to cover GEPA's repeated, remembered evaluations.
  const maxMetricCalls = examples.length * (1 + 5 * optimization.maxProposals);
  await optimizer.compile(program, examples, () => 0, { gepaAdapter: adapter, validationExamples: examples, maxMetricCalls, skipPerfectScore: false });
  if (halt?.kind === "failed") {
    throw halt.error;
  }

  const scored = [...evaluated.values()].map(({ proposal, examples: judged }) => {
    const feedback = [...judged.values()];
    return { proposal, score: feedback.filter((trial) => trial.passed).length / feedback.length, feedback };
  });
  const starting = scored.find((entry) => entry.proposal === null);
  if (!starting) {
    throw new Error("GEPA never evaluated the starting context");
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
