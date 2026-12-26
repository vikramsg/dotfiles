import { z } from "zod";
import { getRun, listRuns, runResults, runsDirectory } from "./artifacts.ts";
import { repositoryRoot } from "./fixture.ts";
import { ExperimentResult, HoldoutResult, RunId, RunRecord } from "./models.ts";

export type ApiOptions = {
  target: string;
  path: string | undefined;
  params: ReadonlyArray<string>;
};

type ApiContext = {
  cwd: string;
  repository(directory: string): Promise<string>;
};

const RouteCatalog = z.array(z.object({
  operation: z.string(), method: z.string(), path: z.string(),
  parameters: z.looseObject({}), output: z.looseObject({}),
}));
const RunResults = z.object({ tasks: z.record(z.string(), ExperimentResult), holdout: HoldoutResult.nullable() });
type ApiOutput = z.infer<typeof RouteCatalog> | Array<RunRecord["run"]> | RunRecord | z.infer<typeof RunResults>;

type Route = {
  operation: string;
  method: "GET";
  path: string;
  parameters: z.ZodType;
  output: z.ZodType;
  execute(params: Record<string, string>, context: ApiContext): ApiOutput | Promise<ApiOutput>;
};

function route<Params, Output extends ApiOutput>(definition: {
  operation: string;
  method: "GET";
  path: string;
  parameters: z.ZodType<Params>;
  output: z.ZodType<Output>;
  run: (params: Params, context: ApiContext) => Output | Promise<Output>;
}): Route {
  const { run, ...description } = definition;
  return {
    ...description,
    execute(params: Record<string, string>, context: ApiContext) {
      return run(definition.parameters.parse(params), context);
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
      run: () => catalog.map(({ operation, method, path, parameters, output }) => ({
        operation, method, path, parameters: z.toJSONSchema(parameters), output: z.toJSONSchema(output),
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
  { target, path, params }: ApiOptions,
  context: ApiContext = { cwd: process.cwd(), repository: (directory) => repositoryRoot(directory, process.env) },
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
  return match.entry.execute(Object.fromEntries(parameters), context);
}
