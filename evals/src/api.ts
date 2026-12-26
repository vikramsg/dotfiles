import { readFile } from "node:fs/promises";
import { resolve } from "node:path";
import { addAbortSignal } from "node:stream";
import { text } from "node:stream/consumers";
import { z } from "zod";
import { getRun, listRuns, runResults, runsDirectory } from "./artifacts.ts";
import { readOpenCodeAzure, resolveAzureApiKey, takeCredentialOverrides } from "./credentials.ts";
import { repositoryRoot } from "./fixture.ts";
import { judgeOutcome, newBlindId } from "./judgment.ts";
import { ExperimentResult, HoldoutResult, Judgment, Model, Rubric, RunId, RunRecord, Submission } from "./models.ts";

export type ApiOptions = {
  target: string;
  path: string | undefined;
  params: ReadonlyArray<string>;
  data?: string;
};

export type ApiContext = {
  cwd: string;
  repository(directory: string): Promise<string>;
  readDataFile(path: string, signal: AbortSignal): Promise<string>;
  readStdin(signal: AbortSignal): Promise<string>;
  resolveJudgeKey(signal: AbortSignal): Promise<string>;
  fetch: typeof fetch;
};

const RouteCatalog = z.array(z.object({
  operation: z.string(), method: z.string(), path: z.string(),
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
  operation: string;
  method: "GET" | "POST";
  path: string;
  parameters: z.ZodType;
  body?: z.ZodType;
  output: z.ZodType;
  execute(params: Record<string, string>, data: string | undefined, context: ApiContext, signal: AbortSignal): Promise<ApiOutput>;
};

async function readBody<T>(schema: z.ZodType<T>, data: string | undefined, context: ApiContext, signal: AbortSignal): Promise<T> {
  if (data === undefined) {
    throw new Error("this operation requires --data");
  }
  const source = data === "-" ? await context.readStdin(signal)
    : data.startsWith("@") ? await context.readDataFile(resolve(context.cwd, data.slice(1)), signal) : data;
  let json: unknown;
  try {
    json = JSON.parse(source);
  } catch {
    throw new Error("--data must contain valid JSON");
  }
  return schema.parse(json);
}

function route<Params, Output extends ApiOutput, Body = never>(definition: {
  operation: string;
  path: string;
  parameters: z.ZodType<Params>;
  output: z.ZodType<Output>;
} & (
  | { method: "GET"; run: (params: Params, context: ApiContext) => Output | Promise<Output> }
  | { method: "POST"; body: z.ZodType<Body>; run: (body: Body, context: ApiContext, signal: AbortSignal) => Output | Promise<Output> }
)): Route {
  const { operation, method, path, parameters, output } = definition;
  return {
    operation, method, path, parameters, output, ...(definition.method === "POST" && { body: definition.body }),
    async execute(params, data, context, signal) {
      const parsed = parameters.parse(params);
      if (definition.method === "POST") {
        return definition.run(await readBody(definition.body, data, context, signal), context, signal);
      }
      if (data !== undefined) {
        throw new Error("this operation does not accept --data");
      }
      return definition.run(parsed, context);
    },
  };
}

async function outputDirectory(context: ApiContext, out?: string): Promise<string> {
  return runsDirectory(out === undefined ? await context.repository(context.cwd) : context.cwd, context.cwd, out);
}

function routes() {
  const listed = z.strictObject({ out: z.string().min(1).optional() });
  const identified = listed.extend({ id: RunId });
  const catalog: Array<Route> = [
    route({
      operation: "doc", method: "GET", path: "/api/doc",
      parameters: z.strictObject({}),
      output: RouteCatalog,
      run: () => catalog.map(({ operation, method, path, parameters, body, output }) => ({
        operation, method, path, parameters: z.toJSONSchema(parameters), output: z.toJSONSchema(output),
        ...(body && { body: z.toJSONSchema(body, { io: "input" }) }),
      })),
    }),
    route({
      operation: "run.list", method: "GET", path: "/api/run",
      parameters: listed, output: z.array(RunRecord.shape.run),
      run: async ({ out }, context) => listRuns(await outputDirectory(context, out)),
    }),
    route({
      operation: "run.get", method: "GET", path: "/api/run/:id",
      parameters: identified, output: RunRecord,
      run: async ({ id, out }, context) => getRun(await outputDirectory(context, out), id),
    }),
    route({
      operation: "run.result", method: "GET", path: "/api/run/:id/result",
      parameters: identified,
      output: RunResults,
      run: async ({ id, out }, context) => runResults(await outputDirectory(context, out), id),
    }),
    route({
      operation: "judge", method: "POST", path: "/api/judge",
      parameters: z.strictObject({}), body: JudgeBody, output: Judgment,
      run: async ({ model, rubric, submission, blindId, timeoutMinutes }, context, signal) => {
        signal.throwIfAborted();
        const apiKey = await context.resolveJudgeKey(signal);
        return judgeOutcome({ url: model.upstream, apiKey, model, fetch: context.fetch }, rubric, blindId ?? newBlindId(), submission, {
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

export async function api(
  { target, path, params, data }: ApiOptions,
  signal: AbortSignal,
  context: ApiContext = {
    cwd: process.cwd(),
    repository: (directory) => repositoryRoot(directory, process.env),
    readDataFile: (file, signal) => readFile(file, { encoding: "utf8", signal }),
    readStdin: (signal) => text(addAbortSignal(signal, process.stdin)),
    resolveJudgeKey(signal) {
      const { azureApiKey } = takeCredentialOverrides(process.env);
      return resolveAzureApiKey(azureApiKey, () => readOpenCodeAzure(process.env, signal));
    },
    fetch,
  },
): Promise<ApiOutput> {
  const catalog = routes();
  const matches = path === undefined
    ? catalog.filter((entry) => entry.operation === target).map((entry) => ({ entry, pathParams: [] }))
    : catalog.flatMap((entry) => {
        const pathParams = entry.method === target.toUpperCase() ? pathParameters(entry.path, path) : undefined;
        return pathParams === undefined ? [] : [{ entry, pathParams }];
      });
  const match = matches[0];
  if (match === undefined) {
    throw new Error(`unknown API route: ${path === undefined ? target : `${target} ${path}`}`);
  }
  const parameters = new Map<string, string>(match.pathParams);
  for (const param of params) {
    const separator = param.indexOf("=");
    if (separator < 1) {
      throw new Error("expected --param key=value");
    }
    const name = param.slice(0, separator);
    if (parameters.has(name)) {
      throw new Error(`duplicate parameter: ${name}`);
    }
    parameters.set(name, param.slice(separator + 1));
  }
  return match.entry.execute(Object.fromEntries(parameters), data, context, signal);
}
