import { resolve } from "node:path";
import { z } from "zod";
import { getRun, listRuns, runResults } from "./artifacts.ts";
import { judgeOutcome, newBlindId } from "./judgment.ts";
import type { ResponsesTransport } from "./judgment.ts";
import { ExperimentResult, HoldoutResult, Judgment, Model, Rubric, RunId, RunRecord, Submission } from "./models.ts";

import type { ApiMethod, ApiRequest, DataSource } from "./models.ts";

export type ApiContext = {
  /** The directory a `--data @<file>` path is relative to. */
  cwd: string;
  /** Resolves the runs directory only for a validated inspection route. */
  runsDir(out?: string): Promise<string>;
  readDataFile(path: string, signal: AbortSignal): Promise<string>;
  readStdin(signal: AbortSignal): Promise<string>;
  judgeTransport(model: Model, signal: AbortSignal): Promise<ResponsesTransport>;
};

const RouteCatalog = z.array(z.object({
  method: z.string(), path: z.string(),
  parameters: z.looseObject({}), body: z.looseObject({}).optional(), output: z.looseObject({}),
}));
const RunResults = z.object({ tasks: z.record(z.string(), ExperimentResult), holdout: HoldoutResult.nullable() });
const JudgeBody = z.strictObject({
  model: Model,
  rubric: Rubric,
  submission: Submission,
  blindId: z.string().min(1).optional(),
  // Node's timers cannot wait beyond a signed 32-bit count of milliseconds.
  timeoutMinutes: z.number().positive().max(2_147_483_647 / 60_000).default(15),
});
type ApiOutput = z.infer<typeof RouteCatalog> | Array<RunRecord["run"]> | RunRecord | z.infer<typeof RunResults> | Judgment;

type Route = {
  method: ApiMethod;
  path: string;
  parameters: z.ZodType;
  body?: z.ZodType;
  output: z.ZodType;
  execute(params: Record<string, string>, request: ApiRequest, context: ApiContext, signal: AbortSignal): Promise<ApiOutput>;
};

async function readData(data: DataSource, context: ApiContext, signal: AbortSignal): Promise<string> {
  switch (data.kind) {
    case "inline":
      return data.text;
    case "file":
      return context.readDataFile(resolve(context.cwd, data.path), signal);
    case "stdin":
      return context.readStdin(signal);
  }
}

async function readBody<T>(schema: z.ZodType<T>, data: DataSource | undefined, context: ApiContext, signal: AbortSignal): Promise<T> {
  if (data === undefined) {
    throw new Error("this operation requires --data");
  }
  const source = await readData(data, context, signal);
  let json: unknown;
  try {
    json = JSON.parse(source);
  } catch {
    throw new Error("--data must contain valid JSON");
  }
  return schema.parse(json);
}

function route<Params, Output extends ApiOutput, Body = never>(definition: {
  path: string;
  parameters: z.ZodType<Params>;
  output: z.ZodType<Output>;
} & (
  | { method: "GET"; readsRuns?: true; run: (params: Params, context: ApiContext, out?: string) => Output | Promise<Output> }
  | { method: "POST"; body: z.ZodType<Body>; run: (body: Body, context: ApiContext, signal: AbortSignal) => Output | Promise<Output> }
)): Route {
  const { method, path, parameters, output } = definition;
  return {
    method, path, parameters, output, ...(definition.method === "POST" && { body: definition.body }),
    async execute(params, { data, out }, context, signal) {
      const parsed = parameters.parse(params);
      if (out !== undefined && !(definition.method === "GET" && definition.readsRuns)) {
        throw new Error("this route does not accept --out");
      }
      if (definition.method === "POST") {
        return definition.run(await readBody(definition.body, data, context, signal), context, signal);
      }
      if (data !== undefined) {
        throw new Error("this operation does not accept --data");
      }
      return definition.run(parsed, context, out);
    },
  };
}

function routes() {
  const listed = z.strictObject({});
  const identified = listed.extend({ id: RunId });
  const catalog: Array<Route> = [
    route({
      method: "GET", path: "/api/doc",
      parameters: z.strictObject({}),
      output: RouteCatalog,
      run: () => catalog.map(({ method, path, parameters, body, output }) => ({
        method, path, parameters: z.toJSONSchema(parameters), output: z.toJSONSchema(output),
        ...(body && { body: z.toJSONSchema(body, { io: "input" }) }),
      })),
    }),
    route({
      method: "GET", path: "/api/run", readsRuns: true,
      parameters: listed, output: z.array(RunRecord.shape.run),
      run: async (_params, context, out) => listRuns(await context.runsDir(out)),
    }),
    route({
      method: "GET", path: "/api/run/:id", readsRuns: true,
      parameters: identified, output: RunRecord,
      run: async ({ id }, context, out) => getRun(await context.runsDir(out), id),
    }),
    route({
      method: "GET", path: "/api/run/:id/result", readsRuns: true,
      parameters: identified,
      output: RunResults,
      run: async ({ id }, context, out) => runResults(await context.runsDir(out), id),
    }),
    route({
      method: "POST", path: "/api/judge",
      parameters: z.strictObject({}), body: JudgeBody, output: Judgment,
      run: async ({ model, rubric, submission, blindId, timeoutMinutes }, context, signal) => {
        signal.throwIfAborted();
        const transport = await context.judgeTransport(model, signal);
        return judgeOutcome({ transport, model }, rubric, blindId ?? newBlindId(), submission, {
          timeoutMs: Math.ceil(timeoutMinutes * 60_000), signal,
        });
      },
    }),
  ];
  return catalog;
}

function pathParameters(template: string, path: string): Array<[string, string]> | undefined {
  const parts = path.split("/");
  const expected = template.split("/");
  if (parts.length !== expected.length) {
    return undefined;
  }
  const params: Array<[string, string]> = [];
  for (const [index, segment] of expected.entries()) {
    const part = parts[index];
    if (segment.startsWith(":") && part) {
      params.push([segment.slice(1), part]);
    } else if (segment !== part) {
      return undefined;
    }
  }
  return params;
}

export async function api(request: ApiRequest, signal: AbortSignal, context: ApiContext): Promise<ApiOutput> {
  const { method, path } = request;
  for (const route of routes()) {
    if (route.method !== method) {
      continue;
    }
    const params = pathParameters(route.path, path);
    if (params !== undefined) {
      return route.execute(Object.fromEntries(params), request, context, signal);
    }
  }
  throw new Error(`unknown API route: ${method} ${path}`);
}
