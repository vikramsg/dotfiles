import { describe, expect, test } from "vitest";
import { applyEdits, fetchingMissingCommits, planFixture, readContext, readTree, taskPaths } from "../src/fixture.ts";
import type { Git, Tree } from "../src/fixture.ts";
import type { ContextChange, FixtureSource } from "../src/models.ts";

const file = (text: string) => ({ content: Buffer.from(text), executable: false });
const tree = (files: Record<string, string>): Tree => new Map(Object.entries(files).map(([path, text]) => [path, file(text)]));
const text = (entry: { content: Buffer } | null | undefined) => entry?.content.toString();

const fixture: FixtureSource = {
  baseCommit: "a".repeat(40),
  changeCommit: "b".repeat(40),
  exclude: [".agents/plans"],
  baseEdits: [{ kind: "modify", path: "REVIEW.md", find: "- Retired\n", replace: "" }],
};
const withheld = ["README.md"];
const base = tree({
  "AGENTS.md": "Rules\n",
  "REVIEW.md": "- Coding\n- Retired\n",
  "README.md": "Old docs\n",
  "code.py": "old\n",
  "gone.py": "x\n",
  ".agents/plans/answer.md": "the answer\n",
});
const change = tree({
  "AGENTS.md": "Rules\n",
  "REVIEW.md": "- Coding\n- Retired\n",
  "README.md": "New docs\n",
  "code.py": "new\n",
  "added.lua": "lua\n",
  ".agents/plans/answer.md": "the answer, edited\n",
});
const contextChange: ContextChange = {
  description: "reader guidance",
  edits: [{ kind: "modify", path: "AGENTS.md", find: "Rules\n", replace: "Rules\nWrite for the reader.\n" }],
};

describe("planFixture", () => {
  test("commits the context change into the base and leaves the same task change uncommitted in both variants", () => {
    const baseline = planFixture(fixture, { contextChange: null, withheld }, base, change);
    const candidate = planFixture(fixture, { contextChange, withheld }, base, change);
    expect(text(baseline.committed.get("AGENTS.md"))).toBe("Rules\n");
    expect(text(candidate.committed.get("AGENTS.md"))).toBe("Rules\nWrite for the reader.\n");
    expect([...candidate.uncommitted.keys()].sort()).toEqual(["added.lua", "code.py", "gone.py"]);
    expect([...candidate.uncommitted].map(([path, entry]) => [path, text(entry)])).toEqual(
      [...baseline.uncommitted].map(([path, entry]) => [path, text(entry)]),
    );
    expect(candidate.uncommitted.get("gone.py")).toBeNull();
  });

  test("leaves out excluded paths and withheld edits, and applies the fixed base edits to both variants", () => {
    for (const plan of [planFixture(fixture, { contextChange: null, withheld }, base, change), planFixture(fixture, { contextChange, withheld }, base, change)]) {
      expect([...plan.committed.keys(), ...plan.uncommitted.keys()].some((path) => path.startsWith(".agents/plans"))).toBe(false);
      expect(text(plan.committed.get("README.md"))).toBe("Old docs\n");
      expect(plan.uncommitted.has("README.md")).toBe(false);
      expect(text(plan.committed.get("REVIEW.md"))).toBe("- Coding\n");
    }
  });

  test("refuses a context change to a file the task's change also touches", () => {
    const overlapping: ContextChange = { description: "x", edits: [{ kind: "modify", path: "code.py", find: "old", replace: "older" }] };
    expect(() => planFixture(fixture, { contextChange: overlapping, withheld }, base, change)).toThrow(/code.py/);
  });
});

describe("readContext", () => {
  test("starts from the fixture's file after its base edits", () => {
    expect(readContext(planFixture(fixture, { contextChange: null, withheld }, base, change), "REVIEW.md")).toEqual({ path: "REVIEW.md", content: "- Coding\n" });
  });
});

describe("taskPaths", () => {
  test("names the task's changed files and their multi-segment directories, but not single segments or what the context already names", () => {
    const plan = { committed: new Map(), uncommitted: new Map([["bin/tool/main.py", file("x")], ["bin/tool/README.md", file("y")], ["docs/guide.md", null], ["setup.py", file("z")]]) };
    const contexts = [{ path: "REVIEW.md", content: "See docs/guide.md for style.\n" }];
    expect(taskPaths(plan, { withheld: [], outcome: { kind: "response" } }, contexts)).toEqual(["bin/tool", "bin/tool/README.md", "bin/tool/main.py", "setup.py"]);
  });

  test("includes withheld and scored files even when all of the task's changes are withheld", () => {
    const plan = { committed: new Map(), uncommitted: new Map() };
    const contexts = [{ path: "REVIEW.md", content: "See docs/reference for conventions.\n" }];
    expect(taskPaths(plan, {
      withheld: ["bin/tool/main.py", "docs/reference/rules.md"],
      outcome: { kind: "files", paths: ["bin/tool/main.py", "src/report/result.ts"] },
    }, contexts)).toEqual(["bin/tool", "bin/tool/main.py", "docs/reference/rules.md", "src/report", "src/report/result.ts"]);
  });
});

describe("applyEdits", () => {
  test("refuses a modify whose text is missing or not unique", () => {
    const files = tree({ "a.md": "x x\n" });
    expect(() => applyEdits(files, [{ kind: "modify", path: "a.md", find: "x", replace: "y" }])).toThrow(/exactly once/);
    expect(() => applyEdits(files, [{ kind: "modify", path: "a.md", find: "z", replace: "y" }])).toThrow(/exactly once/);
  });
});

describe("readTree", () => {
  test("reads regular and executable files and leaves out symlinks", async () => {
    const listing = ["100644 blob 1111\tdocs/a.md", "100755 blob 2222\tbin/run", "120000 blob 3333\tlink"].join("\0") + "\0";
    const git: Git = async (args, options) => {
      if (args[0] === "ls-tree") {
        return Buffer.from(listing);
      }
      expect(options?.input?.toString()).toBe("1111\n2222\n");
      return Buffer.from("1111 blob 6\nhello\n\n2222 blob 3\nrun\n");
    };
    const files = await readTree(git, "c".repeat(40));
    expect([...files.keys()]).toEqual(["docs/a.md", "bin/run"]);
    expect(text(files.get("docs/a.md"))).toBe("hello\n");
    expect(files.get("bin/run")?.executable).toBe(true);
  });

  test("refuses a truncated blob instead of returning a partial fixture", async () => {
    const partial = Buffer.from("1111 blob 6\nhel");
    const git: Git = async (args) => args[0] === "ls-tree" ? Buffer.from("100644 blob 1111\tdocs/a.md\0") : partial;
    await expect(readTree(git, "c".repeat(40))).rejects.toThrow(/truncated git batch blob/);
  });
});

describe("fetchingMissingCommits", () => {
  test("fetches a missing commit a failed command names through the origin fetcher and retries once; a failure with its commits present is rethrown", async () => {
    const [present, missing] = ["a".repeat(40), "b".repeat(40)];
    const local = new Set([present]);
    const fetches: Array<string> = [];
    const fetchOrigin: Git = async (args) => {
      fetches.push(args.join(" "));
      args.slice(4).forEach((commit) => local.add(commit));
      return Buffer.from("");
    };
    const fake: Git = async (args) => {
      const named = args.flatMap((arg) => arg.match(/[0-9a-f]{40}/g) ?? []);
      if (args[0] === "bad" || !named.every((commit) => local.has(commit))) {
        throw new Error(`git ${args[0]} failed`);
      }
      return Buffer.from("ok");
    };
    const git = fetchingMissingCommits(fake, fetchOrigin);

    expect((await git(["diff", present, missing])).toString()).toBe("ok");
    expect(fetches).toEqual([`fetch --quiet --no-tags origin ${missing}`]);
    fetches.length = 0;
    await expect(git(["bad", `${present}:README.md`])).rejects.toThrow("git bad failed");
    expect(fetches).toEqual([]);
  });
});
