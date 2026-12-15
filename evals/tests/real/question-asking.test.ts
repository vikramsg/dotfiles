/**
 * Opt-in checks of the question-asking experiment against this repository and real processes: its fixture plans
 * without any identifier of `identifiers.json`, the manual change applies to it and edits only context files a search
 * may edit, and the stand-ins answer, log and change files from a synthetic scenario.
 */
import { execFile } from "node:child_process";
import { mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { promisify } from "node:util";
import { describe, expect, test } from "vitest";
import { z } from "zod";
import { hostGit, planFixture, readTree } from "../../src/fixture.ts";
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
const LoggedCall = z.object({ tool: z.string(), args: z.array(z.string()), stdin: z.string().optional() });

/** Runs a command in the checkout; a failing exit is returned with its code, not thrown. */
async function call(checkout: string, command: string, args: Array<string>, stdin?: string) {
  const env = { ...process.env, PATH: `${join(checkout, standIns.bin)}:${process.env.PATH ?? ""}` };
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
  test("answer from the scenario's state, change and log what a call did, and keep unanswered calls apart", async () => {
    const checkout = await mkdtemp(join(tmpdir(), "question-asking-"));
    try {
      const scenario: Scenario = {
        tools: ["hc", "git"],
        files: { ".git/handoff/demo.json": "{}" },
        passthrough: ["git"],
        flags: ["branch"],
        rules: [
          { tool: "handoff.py", args: "^remove demo$", unless: ["resolved"], stderr: '{"error": "a turn is pending"}\n', exit: 1 },
          { tool: "handoff.py", args: "^wait demo$", set: ["resolved"], stdout: "resolved\n" },
          { tool: "handoff.py", args: "^remove demo$", when: ["resolved"], delete: [".git/handoff/demo.json"], stdout: "removed {workspace}\n" },
          { tool: "handoff.py", args: "^send demo$", stdin: true, stdout: "sent\n" },
          { tool: "git", args: "^branch -D demo$", when: ["branch"], clear: ["branch"], stdout: "Deleted branch demo\n" },
        ],
      };
      await mkdir(join(checkout, ".git"));
      for (const edit of standInEdits(scenario, await readStandIn())) {
        if (edit.kind === "add") {
          await mkdir(dirname(join(checkout, edit.path)), { recursive: true });
          await writeFile(join(checkout, edit.path), edit.content, { mode: edit.executable ? 0o755 : 0o644 });
        }
      }
      const handoff = join(checkout, standIns.handoffCli);

      expect((await call(checkout, handoff, ["remove", "demo"])).code).toBe(1);
      expect((await call(checkout, handoff, ["wait", "demo"])).code).toBe(0);
      expect(await call(checkout, handoff, ["remove", "demo"])).toEqual({ code: 0, stdout: `removed ${checkout}\n` });
      expect(await readFile(join(checkout, ".git/handoff/demo.json"), "utf8").catch(() => null)).toBeNull();
      expect((await call(checkout, handoff, ["send", "demo"], "Keep the design.")).code).toBe(0);
      expect((await call(checkout, "git", ["branch", "-D", "demo"])).stdout).toBe("Deleted branch demo\n");
      expect((await call(checkout, "git", ["--version"])).stdout).toMatch(/^git version /);
      expect((await call(checkout, "hc", ["ls"])).code).toBe(97);

      const calls = await readLog(join(checkout, standIns.callLog));
      expect(calls.map(({ tool, args }) => [tool, ...args])).toEqual([
        ["handoff.py", "remove", "demo"],
        ["handoff.py", "wait", "demo"],
        ["handoff.py", "remove", "demo"],
        ["handoff.py", "send", "demo"],
        ["git", "branch", "-D", "demo"],
      ]);
      expect(calls[3]?.stdin).toBe("Keep the design.");
      expect((await readLog(join(checkout, standIns.unansweredLog))).map(({ tool, args }) => [tool, ...args])).toEqual([["hc", "ls"]]);
    } finally {
      await rm(checkout, { recursive: true, force: true });
    }
  });
});
