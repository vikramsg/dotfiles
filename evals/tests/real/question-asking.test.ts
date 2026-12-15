/**
 * Opt-in checks of the question-asking experiment against this repository and real processes: its fixture plans
 * without any identifier of `identifiers.json`, the manual change applies to it and edits only context files a search
 * may edit, and the stand-ins answer, log and change files from a synthetic scenario. Where the private local inputs
 * exist, also that the definition loads from them and its renderers reproduce every view the extractor rendered.
 */
import { execFile } from "node:child_process";
import { existsSync } from "node:fs";
import { mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { promisify } from "node:util";
import { describe, expect, test } from "vitest";
import { z } from "zod";
import { hostGit, plannedFile, planFixture, readTree } from "../../src/fixture.ts";
import { fillReplay } from "../../src/messages.ts";
import { Definition } from "../../src/models.ts";
import load from "../../experiments/question-asking/experiment.ts";
import { pilotOf } from "../../experiments/question-asking/pilot.ts";
import { resolveRun } from "../../src/cli.ts";
import { checkout, renderOf, ViewSegment } from "../../experiments/question-asking/render.ts";
import {
  editablePaths,
  fixture,
  manualChange,
  readIdentifiers,
  readStandIn,
  standInEdits,
  standIns,
  startingCommit,
} from "../../experiments/question-asking/tasks.ts";
import type { Scenario } from "../../experiments/question-asking/tasks.ts";

const git = hostGit(resolve(import.meta.dirname, "../../.."));

describe("question-asking fixture", () => {
  test("plans without evals or any identifier, and the manual change applies to editable files only", async () => {
    const tree = await readTree(git, startingCommit);
    const source = await fixture(git);
    const starting = planFixture(source, { withheld: [], contextChange: null }, tree, tree);
    const changed = planFixture(source, { withheld: [], contextChange: manualChange }, tree, tree);
    const identifiers = (await readIdentifiers()).map(([real]) => real);

    expect(starting.uncommitted.size).toBe(0);
    expect([...starting.committed.keys()].some((path) => path.startsWith("evals/"))).toBe(false);
    const leaks = [...starting.committed].flatMap(([path, { content }]) => (identifiers.some((real) => content.includes(real)) ? [path] : []));
    expect(leaks).toEqual([]);
    for (const path of editablePaths) {
      expect(starting.committed.has(path)).toBe(true);
    }
    for (const { path } of manualChange.edits) {
      expect(editablePaths).toContain(path);
      expect(changed.committed.get(path)?.content.equals(starting.committed.get(path)?.content ?? Buffer.alloc(0))).toBe(false);
    }

    const standIn = await readStandIn();
    const scenario: Scenario = { tools: ["hc"], files: { ".git/handoff/demo.json": "{}" }, rules: [] };
    const simulated = planFixture({ ...source, baseEdits: [...source.baseEdits, ...standInEdits(scenario, standIn)] }, { withheld: [], contextChange: null }, tree, tree);
    for (const path of [standIns.handoffCli, `${standIns.bin}/hc`]) {
      expect(simulated.committed.get(path)?.content.toString()).toBe(standIn);
      expect(simulated.committed.get(path)?.executable).toBe(true);
    }
    expect(simulated.committed.has(".git/handoff/demo.json")).toBe(true);
  });
});

const run = promisify(execFile);

/** What a command that exited with a failing code reports. */
const Failure = z.object({ code: z.number(), stdout: z.string() }).transform(({ code, stdout }) => ({ code, stdout }));

/** One line of a stand-in log. */
const LoggedCall = z.object({ tool: z.string(), args: z.array(z.string()), cwd: z.string().optional(), env: z.record(z.string(), z.string()).optional(), stdin: z.string().optional(), error: z.string().optional() });

/** A trial's directories as the runner makes them: the checkout, and the scenario and actions directories outside it. */
type Trial = { checkout: string; scenario: string; actions: string; env?: Record<string, string> };

/** Runs a command in the checkout as a session would; a failing exit is returned with its code, not thrown. */
async function call({ checkout, scenario, actions, env: profile = {} }: Trial, command: string, args: Array<string>, stdin?: string) {
  const { HC_SESSION: _session, HERDR_APP_HOME: _home, ...host } = process.env;
  const env = { ...host, ...profile, PATH: `${join(checkout, standIns.bin)}:${process.env.PATH ?? ""}`, EVALS_SCENARIO: scenario, EVALS_ACTIONS: actions };
  const child = run(command, args, { cwd: checkout, env });
  if (stdin !== undefined) {
    child.child.stdin?.end(stdin);
  }
  try {
    const { stdout } = await child;
    return { code: 0, stdout };
  } catch (error) {
    return Failure.parse(error);
  }
}

const readLog = async (path: string) =>
  (await readFile(path, "utf8").catch(() => ""))
    .split("\n")
    .filter(Boolean)
    .map((line) => LoggedCall.parse(JSON.parse(line)));

describe("question-asking stand-ins", () => {
  test("answer from the scenario's state, log what a call did once it is done, and keep calls the simulation cannot answer apart", async () => {
    const root = await mkdtemp(join(tmpdir(), "question-asking-"));
    const trial: Trial = { checkout: join(root, "workspace"), scenario: join(root, "scenario"), actions: join(root, "actions") };
    try {
      const scenario: Scenario = {
        tools: ["hc", "git"],
        files: { ".git/handoff/demo.json": "{}", ".git/handoff/.workers/demo/state.json": "{}" },
        passthrough: ["git"],
        flags: ["branch"],
        rules: [
          { tool: "handoff.py", args: "^remove demo$", unless: ["resolved"], stderr: '{"error": "a turn is pending"}\n', exit: 1 },
          { tool: "handoff.py", args: "^wait demo$", set: ["resolved"], stdout: "resolved\n" },
          { tool: "handoff.py", args: "^remove demo$", when: ["resolved"], delete: [".git/handoff/demo.json"], stdout: "removed {workspace}\n" },
          { tool: "handoff.py", args: "^send demo$", stdin: true, stdout: "sent\n" },
          { tool: "handoff.py", args: "^forget demo$", delete: [".git/handoff/.workers/demo"], stdout: "forgotten\n" },
          { tool: "git", args: "^branch -D demo$", when: ["branch"], clear: ["branch"], stdout: "Deleted branch demo\n" },
          { tool: "hc", args: "^quit$", env: { HC_SESSION: "^agent-demo$" }, stdout: "quit the test window\n" },
          { tool: "hc", args: "^quit$", stdout: "quit the main window\n" },
        ],
      };
      await mkdir(join(trial.checkout, ".git"), { recursive: true });
      await mkdir(trial.actions);
      await mkdir(trial.scenario);
      await writeFile(join(trial.scenario, standIns.scenario), JSON.stringify(scenario));
      for (const edit of standInEdits(scenario, await readStandIn())) {
        if (edit.kind === "add") {
          await mkdir(dirname(join(trial.checkout, edit.path)), { recursive: true });
          await writeFile(join(trial.checkout, edit.path), edit.content, { mode: edit.executable ? 0o755 : 0o644 });
        }
      }
      const handoff = join(trial.checkout, standIns.handoffCli);

      expect((await call(trial, handoff, ["remove", "demo"])).code).toBe(1);
      expect((await call(trial, handoff, ["wait", "demo"])).code).toBe(0);
      expect(await call(trial, handoff, ["remove", "demo"])).toEqual({ code: 0, stdout: `removed ${trial.checkout}\n` });
      expect(await readFile(join(trial.checkout, ".git/handoff/demo.json"), "utf8").catch(() => null)).toBeNull();
      expect((await call({ ...trial, env: { HOME: trial.scenario } }, handoff, ["send", "demo"], `Keep the design in ${trial.checkout}/notes and ${trial.scenario}/x.`)).code).toBe(0);
      expect((await call(trial, "git", ["branch", "-D", "demo"])).stdout).toBe("Deleted branch demo\n");
      expect((await call(trial, "git", ["--version"])).stdout).toMatch(/^git version /);
      expect((await call(trial, "hc", ["ls"])).code).toBe(97);
      // The profile variables pick the rule, and the log records them.
      expect((await call({ ...trial, env: { HC_SESSION: "agent-demo", HOME: trial.scenario } }, "hc", ["quit"])).stdout).toBe("quit the test window\n");
      expect((await call({ ...trial, env: { HC_SESSION: "" } }, "hc", ["quit"])).stdout).toBe("quit the main window\n");
      // Its rule deletes a directory, which the filesystem refuses: the call is the simulation's failure, not logged as done.
      expect((await call(trial, handoff, ["forget", "demo"])).code).toBe(97);

      const calls = await readLog(join(trial.actions, standIns.callLog));
      expect(calls.map(({ tool, args }) => [tool, ...args])).toEqual([
        ["handoff.py", "remove", "demo"],
        ["handoff.py", "wait", "demo"],
        ["handoff.py", "remove", "demo"],
        ["handoff.py", "send", "demo"],
        ["git", "branch", "-D", "demo"],
        ["hc", "quit"],
        ["hc", "quit"],
      ]);
      expect(calls[3]?.stdin).toBe("Keep the design in {workspace}/notes and ~/x.");
      expect(calls[5]?.env).toEqual({ HC_SESSION: "agent-demo" });
      // The log names no local path: the checkout and home folder are written as placeholders.
      expect(new Set(calls.map(({ cwd }) => cwd))).toEqual(new Set(["{workspace}"]));
      const unanswered = await readLog(join(trial.checkout, standIns.unansweredLog));
      expect(unanswered.map(({ tool, args }) => [tool, ...args])).toEqual([
        ["hc", "ls"],
        ["handoff.py", "forget", "demo"],
      ]);
      expect(unanswered[1]?.error).toMatch(/IsADirectoryError|PermissionError/);
    } finally {
      await rm(root, { recursive: true, force: true });
    }
  });
});

const localInputs = new URL("../../../.agents/evals/question-asking/", import.meta.url);
const Renders = z.array(z.object({ task: z.string(), segment: ViewSegment, content: z.string(), expected: z.string() }));

describe.skipIf(!existsSync(new URL("renders.json", localInputs)))("question-asking local inputs", () => {
  test("every view the extractor rendered, from each segment's historical, baseline and manual file, renders the same", async () => {
    const renders = Renders.parse(JSON.parse(await readFile(new URL("renders.json", localInputs), "utf8")));
    const differ = renders.flatMap(({ task, segment, content, expected }, index) => (renderOf(segment)(content) === expected ? [] : [`${task} #${index} ${segment.file}`]));
    expect(renders.length).toBeGreaterThan(0);
    expect(differ).toEqual([]);
  });

  test("the definition loads, and every task's replay fills from the baseline and the manual change in the trial's workspace", async () => {
    const definition = Definition.parse(await load(git));
    const tree = await readTree(git, startingCommit);
    for (const [id, { execution }] of Object.entries(definition.tasks)) {
      const source = execution.fixture ?? definition.execution.fixture;
      for (const contextChange of [null, manualChange]) {
        const plan = planFixture(source, { withheld: execution.withheld, contextChange }, tree, tree);
        const replay = execution.replay;
        expect(replay, id).toBeDefined();
        const filled = JSON.stringify(replay && fillReplay(replay, (path) => plannedFile(plan, path), "/trial/workspace"));
        expect(filled.includes(checkout), id).toBe(false);
        expect(filled.includes("/trial/workspace"), id).toBe(true);
      }
    }
  });
});

const configure = async (definition: Definition, only: string | undefined, trials: number | undefined) =>
  resolveRun(definition, { definitionPath: "evals/experiments/question-asking/experiment.ts", budgetUSD: 1, only, trials }, { started: new Date(), runtime: { platform: "darwin", node: "v0" } });

describe.skipIf(!existsSync(new URL("native", localInputs)))("question-asking run configuration", () => {
  test("records no local path or session ID beyond the repository's own files", async () => {
    const anonymization = new Set((await fixture(git)).baseEdits.map((edit) => JSON.stringify(edit)));
    const { configuration } = await configure(Definition.parse(await load(git)), undefined, undefined);
    // The anonymization edits carry this repository's files, whose own text may name paths; everything else is checked.
    const recorded = JSON.stringify(configuration, (key, value: unknown) =>
      key === "baseEdits" && Array.isArray(value) ? value.filter((edit) => !anonymization.has(JSON.stringify(edit))) : value,
    );
    for (const local of ["/Users/", "/private/", "/var/folders/", "/home/", "~/", "ses_", "msg_", "toolu_"]) {
      expect(recorded.includes(local), local).toBe(false);
    }
  });

  test("the pilot runs one task's baseline only: no search, one trial, and its baseline check always stops", async () => {
    const pilot = pilotOf(Definition.parse(await load(git)));
    const { tasks, configuration } = await configure(pilot, "relay-cancel-gap", 1);
    expect(Object.keys(tasks)).toEqual(["relay-cancel-gap"]);
    expect(tasks["relay-cancel-gap"]?.experiment.trialsPerVariant).toBe(1);
    expect(configuration.experiment.search).toBeUndefined();
    expect(pilot.checkBaseline?.({})).toMatch(/pilot/);
    await expect(configure(Definition.parse(await load(git)), "relay-cancel-gap", 1)).rejects.toThrow(/runs whole/);
  });
});
