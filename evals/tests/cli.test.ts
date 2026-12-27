import { describe, expect, test } from "vitest";
import { resolve } from "node:path";
import { createProgram } from "../src/cli.ts";
import type { CliHandlers, RunCommand } from "../src/cli.ts";
import { Config } from "../src/models.ts";
import type { ApiRequest, SkillRequest } from "../src/models.ts";

function program(overrides: Partial<CliHandlers> = {}) {
  const runs: Array<RunCommand> = [];
  const requests: Array<string> = [];
  const apiCalls: Array<ApiRequest> = [];
  const skills: Array<SkillRequest> = [];
  const outputs: Array<string> = [];
  const cli = createProgram(Config.parse({}), {
    run: async (options) => { runs.push(options); },
    sessionRunner: async (path) => { requests.push(path); },
    api: async (options) => { apiCalls.push(options); },
    skill: async (request) => { skills.push(request); },
    ...overrides,
  }, { cwd: () => resolve("/project"), home: () => resolve("/home/test") }).configureOutput({
    writeOut: (text) => { outputs.push(text); },
    writeErr: (text) => { outputs.push(text); },
  });
  return { runs, requests, apiCalls, skills, outputs, parse: (args: Array<string>) => cli.parseAsync(args, { from: "user" }) };
}

test.each([[], ["unknown"]])("an absent or unknown command fails with help: %j", async (...args) => {
  const cli = program();
  await expect(cli.parse(args)).rejects.toMatchObject({ exitCode: 1 });
  expect(cli.outputs.join("")).toContain("Usage:");
  expect(cli.runs).toEqual([]);
});

test.each(["-h", "--help"])("root help succeeds and omits the internal command: %s", async (flag) => {
  const cli = program();
  await expect(cli.parse([flag])).rejects.toMatchObject({ exitCode: 0 });
  expect(cli.outputs.join("")).not.toContain("internal");
  expect(cli.runs).toEqual([]);
});

test.each(["-v", "--version"])("version succeeds without running anything: %s", async (flag) => {
  const cli = program();
  await expect(cli.parse([flag])).rejects.toMatchObject({ exitCode: 0 });
  expect(cli.outputs.join("").trim()).toMatch(/^\d+\.\d+\.\d+$/);
  expect(cli.runs).toEqual([]);
});

describe("run", () => {
  test("dispatches typed options and all named candidates in order", async () => {
    const cli = program();
    await cli.parse(["run", "definition.ts", "--budget-usd", "2.5", "--only", "task", "--trials", "4", "--concurrency", "2", "--candidate", "a", "--candidate", "b", "--repo", "repo", "--out", "out"]);
    expect(cli.runs).toEqual([{
      definition: "definition.ts", budgetUSD: 2.5, only: "task", trials: 4, concurrency: 2, repo: "repo", out: "out",
      candidates: { kind: "named", names: ["a", "b"] },
    }]);
  });

  test("selects all candidates by default", async () => {
    const cli = program();
    await cli.parse(["run", "definition.ts", "--budget-usd", "3"]);
    expect(cli.runs[0]?.candidates).toEqual({ kind: "all" });
  });

  test("baseline-only dispatches a run without candidates", async () => {
    const cli = program();
    await cli.parse(["run", "definition.ts", "--budget-usd", "3", "--baseline-only"]);
    expect(cli.runs[0]?.candidates).toEqual({ kind: "baseline-only" });
  });

  test.each([
    [["run", "definition.ts"]],
    [["run", "--budget-usd", "1"]],
    [["run", "definition.ts", "--budget-usd", "0"]],
    [["run", "definition.ts", "--budget-usd", "Infinity"]],
    [["run", "definition.ts", "--budget-usd", "1", "--only", ""]],
    [["run", "definition.ts", "--budget-usd", "1", "--trials", "1.5"]],
    [["run", "definition.ts", "--budget-usd", "1", "--concurrency", "-1"]],
    [["run", "definition.ts", "--budget-usd", "1", "--candidate", "a", "--baseline-only"]],
  ])("invalid inputs do not dispatch: %j", async (args) => {
    const cli = program();
    await expect(cli.parse(args)).rejects.toMatchObject({ exitCode: 1 });
    expect(cli.runs).toEqual([]);
  });
});

test("the internal command dispatches only the request path", async () => {
  const cli = program();
  await cli.parse(["internal", "session-runner", "/state/request.json"]);
  expect(cli.requests).toEqual(["/state/request.json"]);
  expect(cli.runs).toEqual([]);
});

test.each(["get", "GET"])("api forwards a normalized %s method, path and output directory", async (method) => {
  const cli = program();
  await cli.parse(["api", method, "/api/run/some-id", "--out", "a=b"]);
  expect(cli.apiCalls).toEqual([{ method: "GET", path: "/api/run/some-id", out: "a=b" }]);
});

test.each([
  [["api", "run.get"]],
  [["api", "get"]],
  [["api", "get", "/api/run", "--param", "out=a"]],
])("invalid API arguments do not dispatch: %j", async (args) => {
  const cli = program();
  await expect(cli.parse(args)).rejects.toMatchObject({ exitCode: 1 });
  expect(cli.apiCalls).toEqual([]);
});

test("api forwards the judge's data source for decoding by the API handler", async () => {
  const cli = program();
  await cli.parse(["api", "post", "/api/judge", "--data", "@file.json"]);
  expect(cli.apiCalls).toEqual([{ method: "POST", path: "/api/judge", data: { kind: "file", path: "file.json" } }]);
});

test.each([
  { args: ["list"], request: { kind: "list" } },
  { args: ["show", "agent-eval"], request: { kind: "show", name: "agent-eval", file: "SKILL.md" } },
  { args: ["show", "agent-eval", "references/guide.md"], request: { kind: "show", name: "agent-eval", file: "references/guide.md" } },
  { args: ["path", "agent-eval"], request: { kind: "path", name: "agent-eval" } },
])("routes skill $args to the injected handler", async ({ args, request }) => {
  const cli = program();
  await cli.parse(["skill", ...args]);
  expect(cli.skills).toEqual([request]);
});

test.each([
  { flags: [], directory: "/project/.agents/skills" },
  { flags: ["--global"], directory: "/home/test/.agents/skills" },
  { flags: ["--dir", "custom"], directory: "/project/custom" },
])("installs a skill in $directory", async ({ flags, directory }) => {
  const cli = program();
  await cli.parse(["skill", "install", "agent-eval", ...flags]);
  expect(cli.skills).toEqual([{ kind: "install", name: "agent-eval", directory, force: false }]);
});

test("conflicting install targets do not dispatch", async () => {
  const cli = program();
  await expect(cli.parse(["skill", "install", "agent-eval", "--global", "--dir", "custom"])).rejects.toMatchObject({ exitCode: 1 });
  expect(cli.skills).toEqual([]);
});
