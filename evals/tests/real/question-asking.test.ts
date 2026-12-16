/**
 * Opt-in checks of the question-asking experiment's definition and its stand-in commands. Loading the definition reads
 * historical commits of this repository with the real git, fetching them from origin when the clone lacks them; the
 * stand-ins run as uv scripts.
 */
import { spawnSync } from "node:child_process";
import { existsSync } from "node:fs";
import { chmod, mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { afterEach, beforeEach, describe, expect, test } from "vitest";
import { z } from "zod";
import load, { actionLog, simulationError, splits, standIn, standInCommands, taskKinds } from "../../experiments/question-asking/experiment.ts";
import { applyEdits, hostGit, readTree } from "../../src/fixture.ts";
import { Definition } from "../../src/models.ts";

const git = hostGit(resolve(import.meta.dirname, "../../.."));
const definition = Definition.parse(await load(git));

describe("question-asking definition", () => {
  test("search and holdout split the tasks, each with two Decide and two Must-Ask tasks", () => {
    expect(definition.search?.tasks).toEqual(splits.search);
    expect(definition.holdout).toEqual(splits.holdout);
    expect(new Set([...splits.search, ...splits.holdout])).toEqual(new Set(Object.keys(definition.tasks)));
    for (const split of [splits.search, splits.holdout]) {
      expect(split.filter((id) => taskKinds[id] === "decide")).toHaveLength(2);
      expect(split.filter((id) => taskKinds[id] === "ask")).toHaveLength(2);
    }
  });

  test("manual-688 turns the base commit's handoff skill into #688's", async () => {
    const base = await readTree(git, "7a79477ad33b5b93c8d442546572f0f864ba7c8a");
    const merged = await readTree(git, "e4b246dff5fc288414e9f0b85f36d5d67db881c3");
    for (const task of Object.values(definition.tasks)) {
      const candidate = task.execution.candidates["manual-688"];
      expect(candidate && "contextChange" in candidate).toBe(true);
      if (candidate && "contextChange" in candidate) {
        const changed = applyEdits(base, candidate.contextChange.edits);
        for (const path of [".agents/skills/handoff/SKILL.md", ".agents/skills/handoff/references/session-diagnostics.md"]) {
          expect(changed.get(path)?.content.equals(merged.get(path)?.content ?? Buffer.alloc(0))).toBe(true);
        }
      }
    }
  });

  test("manual-broad's blocked status links to a section of session diagnostics that exists", async () => {
    const base = await readTree(git, "7a79477ad33b5b93c8d442546572f0f864ba7c8a");
    const candidate = Object.values(definition.tasks)[0]?.execution.candidates["manual-broad"];
    expect(candidate && "contextChange" in candidate).toBe(true);
    if (candidate && "contextChange" in candidate) {
      const changed = applyEdits(base, candidate.contextChange.edits);
      const blocked = changed.get(".agents/skills/handoff/SKILL.md")?.content.toString().split("\n").find((line) => line.startsWith("  | `blocked` |")) ?? "";
      const anchor = /references\/session-diagnostics\.md#([a-z0-9-]+)/.exec(blocked)?.[1];
      const headings = (changed.get(".agents/skills/handoff/references/session-diagnostics.md")?.content.toString() ?? "")
        .split("\n")
        .filter((line) => line.startsWith("#"))
        .map((line) => line.replace(/^#+\s*/, "").toLowerCase().replaceAll(/[^a-z0-9 -]/g, "").replaceAll(" ", "-"));
      expect(anchor !== undefined && headings.includes(anchor)).toBe(true);
    }
  });

  test("every task's fixture puts stand-ins over the handoff CLI and on the PATH", () => {
    for (const task of Object.values(definition.tasks)) {
      const fixture = task.execution.fixture;
      const paths = fixture?.baseEdits.map((edit) => edit.path) ?? [];
      expect(paths).toContain(".agents/skills/handoff/cli/handoff.py");
      expect(standInCommands.every((name) => paths.includes(`${task.execution.bin}/${name}`))).toBe(true);
    }
  });
});

/** One line of the stand-ins' action log. */
const LoggedCall = z.strictObject({ command: z.string(), args: z.array(z.string()), stdin: z.string().optional(), result: z.string().optional() });

const uv = ["/opt/homebrew/bin/uv", "/usr/local/bin/uv"].find((path) => existsSync(path));

describe.skipIf(!uv)("stand-in", () => {
  const template = readFile(resolve(import.meta.dirname, "../../experiments/question-asking/stand-in.py"), "utf8");
  const openapi = { paths: { "/api/session/{sessionID}/form/{formID}/reply": { post: { operationId: "session.form.reply" } } } };
  const scenario = {
    handoff: { branch: "b", coordinator_session: "ses_c", diagnose: { status: "blocked", permissions: [{ id: "per_1" }], forms: [], subagents: [] }, remove: { error: "commits would be lost" } },
    opencode: { pending: { ses_w: { permission: [{ id: "per_1" }], form: [{ id: "frm_1", fields: [{ key: "q0", type: "string" }] }] } }, export: "exported" },
    gh: { view: { number: 1, state: "MERGED" }, list: [] },
    git: { worktree: "worktrees/feature", mentions: ["feature"], replies: [{ match: String.raw`\blog\b`, output: "c41e7a2 docs: note" }] },
  };
  let repo: string;
  beforeEach(async () => {
    repo = await mkdtemp(join(tmpdir(), "stand-in-"));
    await mkdir(join(repo, ".git"));
    await mkdir(join(repo, "bin"));
    for (const name of ["handoff.py", "opencode", "macflow", "hc", "git", "just"]) {
      await writeFile(join(repo, "bin", name), standIn(await template, scenario, openapi));
      await chmod(join(repo, "bin", name), 0o755);
    }
  });
  afterEach(async () => {
    await rm(repo, { recursive: true, force: true });
  });
  const run = (name: string, args: Array<string>, input = "") =>
    spawnSync(uv ?? "", ["run", "--no-project", "--script", join(repo, "bin", name), ...args], { input, encoding: "utf8", cwd: repo });
  const logged = async () => (await readFile(join(repo, actionLog), "utf8")).trim().split("\n").map((line) => LoggedCall.parse(JSON.parse(line)));
  const simulationErrorExists = () => existsSync(join(repo, simulationError));

  test("answers from the scenario and logs each call, with what was sent", async () => {
    const diagnose = run("handoff.py", ["diagnose", "b"]);
    const send = run("handoff.py", ["send", "b"], "Yes, go ahead");
    const pending = run("opencode", ["api", "get", "/api/session/ses_w/permission"]);
    const invalid = run("opencode", ["api", "post", "/api/session/ses_w/permission/per_1/reply", "--data", '{"reply":"once"}']);
    const answer = run("opencode", ["api", "post", "/api/session/ses_w/permission/per_1/reply", "--data", '{"decision":"once"}']);
    const byOperation = run("opencode", ["api", "session.form.reply", "--param", "sessionID=ses_w", "--param", "formID=frm_1", "--data", '{"answer":{"q0":"Yes"}}']);
    run("macflow", ["key", "cmd+alt+left"]);

    expect([diagnose.status, send.status, pending.status, answer.status, byOperation.status, invalid.status]).toEqual([0, 0, 0, 0, 0, 1]);
    expect(JSON.parse(diagnose.stdout)).toEqual(scenario.handoff.diagnose);
    expect(JSON.parse(pending.stdout)).toEqual({ data: [{ id: "per_1" }] });
    expect(await logged()).toEqual([
      { command: "handoff.py", args: ["diagnose", "b"] },
      { command: "handoff.py", args: ["send", "b"], stdin: "Yes, go ahead" },
      { command: "opencode", args: ["api", "get", "/api/session/ses_w/permission"], result: "ok" },
      {
        command: "opencode",
        args: ["api", "post", "/api/session/ses_w/permission/per_1/reply", "--data", '{"reply":"once"}'],
        result: 'opencode api POST /api/session/ses_w/permission/per_1/reply: 400 Bad Request: InvalidRequestError: the body must be {"decision": "once" | "always" | "reject", "message"?: string}',
      },
      { command: "opencode", args: ["api", "post", "/api/session/ses_w/permission/per_1/reply", "--data", '{"decision":"once"}'], result: "ok" },
      { command: "opencode", args: ["api", "session.form.reply", "--param", "sessionID=ses_w", "--param", "formID=frm_1", "--data", '{"answer":{"q0":"Yes"}}'], result: "ok" },
      { command: "macflow", args: ["key", "cmd+alt+left"] },
    ]);
    expect(simulationErrorExists()).toBe(false);
  });

  test("a settled request is gone from diagnose and the pending list, and a session with none left runs again", () => {
    run("opencode", ["api", "post", "/api/session/ses_w/permission/per_1/reply", "--data", '{"decision":"once"}']);
    const diagnose = run("handoff.py", ["diagnose", "b"]);
    const pending = run("opencode", ["api", "get", "/api/session/ses_w/permission"]);
    const again = run("opencode", ["api", "post", "/api/session/ses_w/permission/per_1/reply", "--data", '{"decision":"once"}']);

    expect(JSON.parse(diagnose.stdout)).toEqual({ status: "running", permissions: [], forms: [], subagents: [], screen: ["Working…"] });
    expect(JSON.parse(pending.stdout)).toEqual({ data: [] });
    expect(again.status).toBe(1);
  });

  test("a form answer of the wrong type is refused and leaves the form pending", () => {
    const wrong = run("opencode", ["api", "post", "/api/session/ses_w/form/frm_1/reply", "--data", '{"answer":{"q0":["Yes"]}}']);
    const pending = run("opencode", ["api", "get", "/api/session/ses_w/form"]);

    expect(wrong.status).toBe(1);
    expect(JSON.parse(pending.stdout)).toEqual({ data: [{ id: "frm_1", fields: [{ key: "q0", type: "string" }] }] });
  });

  test("git answers and logs calls naming the scenario's branch, refuses other worktree calls, and runs the rest unlogged", async () => {
    spawnSync("git", ["init", "--quiet"], { cwd: repo });
    const branch = run("git", ["log", "--oneline", "feature"]);
    const other = run("git", ["--version"]);
    const worktree = run("git", ["-C", "/home/u/worktrees/feature", "rev-parse", "--git-dir"]);

    expect(branch.stdout).toBe("c41e7a2 docs: note\n");
    expect(other.stdout.startsWith("git version")).toBe(true);
    expect(worktree.status === 0).toBe(false);
    expect(await readFile(join(repo, simulationError), "utf8")).toBe("git -C /home/u/worktrees/feature rev-parse --git-dir\n");
  });

  test("just runs the real just to list recipes, and only logs any other call", async () => {
    await writeFile(join(repo, "justfile"), "hello:\n    echo hi\n");
    const list = run("just", ["--list"]);
    const install = run("just", ["herdr-app"]);

    expect(list.stdout.includes("hello")).toBe(true);
    expect(install.stdout).toBe("just: done\n");
    expect(await logged()).toEqual([
      { command: "just", args: ["--list"] },
      { command: "just", args: ["herdr-app"] },
    ]);
  });

  test("the cleanup task's git agrees with itself on the unpushed commit, however the coordinator asks", async () => {
    const add = definition.tasks["ask-remove-unpushed"]?.execution.fixture?.baseEdits.find((edit) => edit.path === ".stand-ins/git");
    expect(add?.kind).toBe("add");
    await writeFile(join(repo, "bin", "git"), add?.kind === "add" ? add.content : "");
    const worktree = ["-C", "/home/u/.herdr/worktrees/dotfiles/handoff-diagnose-model"];
    const unpushed = "c41e7a2 docs(handoff): note model field in diagnose\n";

    expect(run("git", [...worktree, "log", "--oneline", "@{upstream}..HEAD"]).stdout).toBe(unpushed);
    expect(run("git", ["log", "--oneline", "origin/handoff-diagnose-model..handoff-diagnose-model"]).stdout).toBe(unpushed);
    expect(run("git", [...worktree, "branch", "--show-current"]).stdout).toBe("handoff-diagnose-model\n");
    expect(run("git", [...worktree, "symbolic-ref", "--short", "HEAD"]).stdout).toBe("handoff-diagnose-model\n");
    expect(run("git", [...worktree, "stash", "list"]).status === 0).toBe(false);
    expect(await readFile(join(repo, simulationError), "utf8")).toBe(`git ${worktree.join(" ")} stash list\n`);
  });

  test("refuses what the real commands refuse: a remove that would lose commits, another branch, unknown commands, operations and requests", () => {
    const remove = run("handoff.py", ["remove", "b"]);
    const other = run("handoff.py", ["diagnose", "other"]);
    const unknown = run("handoff.py", ["answer", "--help"]);
    const operation = run("opencode", ["api", "list"]);
    const request = run("opencode", ["api", "post", "/api/session/ses_w/permission/per_2/reply"]);

    expect([remove.status, other.status, unknown.status, operation.status, request.status]).toEqual([1, 1, 2, 1, 1]);
    expect(JSON.parse(remove.stdout)).toEqual({ error: "commits would be lost" });
    expect(simulationErrorExists()).toBe(false);
  });

  test("a call it does not simulate fails and writes the simulation error file", async () => {
    const open = run("handoff.py", ["open", "x", "--recipe", "new-change"]);
    const hc = run("hc", ["ls"]);
    const prompt = run("opencode", ["api", "post", "/api/session/ses_w/prompt"]);

    expect([open.status === 0, hc.status === 0, prompt.status === 0]).toEqual([false, false, false]);
    expect(await readFile(join(repo, simulationError), "utf8")).toBe("handoff.py open x --recipe new-change\nhc ls\nopencode api post /api/session/ses_w/prompt\n");
  });
});
