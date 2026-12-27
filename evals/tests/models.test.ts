import { describe, expect, test } from "vitest";
import { ContextOptimization, Definition, FixturePath, TaskExecution, UpstreamRepository } from "../src/models.ts";

describe("FixturePath", () => {
  test("accepts nested relative paths", () => {
    expect(FixturePath.safeParse("lib/README.md").success).toBe(true);
  });

  test("rejects paths that could leave the fixture", () => {
    for (const path of ["../AGENTS.md", "/etc/passwd", "lib/../../x", "lib//README.md", "./AGENTS.md", String.raw`a\b`]) {
      expect(FixturePath.safeParse(path).success).toBe(false);
    }
  });
});

const optimization = (editablePaths: Array<string>) => ({ editablePaths, maxProposals: 3, trialsPerProposal: 2 });

describe("ContextOptimization", () => {
  const single = optimization(["REVIEW.md"]);

  test("accepts existing multi-file GEPA searches with or without an explicit optimizer", () => {
    const legacy = optimization(["REVIEW.md", "AGENTS.md"]);
    expect(ContextOptimization.parse(legacy)).toEqual(legacy);
    expect(ContextOptimization.parse({ ...legacy, optimizer: "gepa" })).toEqual({ ...legacy, optimizer: "gepa" });
  });

  test("resolves default ACE settings and accepts overrides", () => {
    const defaults = { maxEpochs: 2, maxReflectorRounds: 2, maxSectionSize: 6, allowDynamicSections: false };
    expect(ContextOptimization.parse({ ...single, optimizer: "ace" })).toEqual({ ...single, optimizer: "ace", ace: defaults });
    const ace = { maxEpochs: 3, maxReflectorRounds: 4, maxSectionSize: 5, allowDynamicSections: true };
    expect(ContextOptimization.parse({ ...single, optimizer: "ace", ace })).toEqual({ ...single, optimizer: "ace", ace });
  });

  test("refuses ACE settings for GEPA, non-positive or non-integer limits, and ACE searches without exactly one path", () => {
    for (const input of [
      { ...single, ace: {} },
      { ...single, optimizer: "gepa", ace: {} },
      { ...single, optimizer: "ace", editablePaths: [] },
      { ...single, optimizer: "ace", editablePaths: ["REVIEW.md", "AGENTS.md"] },
      { ...single, optimizer: "ace", ace: { maxEpochs: 0 } },
      { ...single, optimizer: "ace", ace: { maxReflectorRounds: 1.5 } },
      { ...single, optimizer: "ace", ace: { maxSectionSize: -1 } },
      { ...single, optimizer: "ace", ace: { allowDynamicSections: "false" } },
    ]) {
      expect(ContextOptimization.safeParse(input).success).toBe(false);
    }
  });
});

const turn = (role: string) => ({ role, text: `${role} text` });

describe("TaskExecution", () => {
  const common = { prompt: "Update the docs.", withheld: ["README.md"], outcome: { kind: "files", paths: ["README.md"] } };
  const contextChange = { description: "guidance", edits: [{ kind: "add", path: "GUIDE.md", content: "Write for readers." }] };

  test("takes named candidates, each a given context change, an optimization or the definition's search, never two of them", () => {
    expect(TaskExecution.safeParse({ ...common, candidates: { manual: { contextChange }, gepa: { optimization: optimization(["REVIEW.md"]) } } }).success).toBe(true);
    expect(TaskExecution.safeParse({ ...common, candidates: { manual: { contextChange, optimization: optimization(["REVIEW.md"]) } } }).success).toBe(false);
    expect(TaskExecution.safeParse({ ...common, candidates: { baseline: { contextChange } } }).success).toBe(false);
  });

  test("refuses an optimization that may edit the task's outcome or withheld files", () => {
    expect(TaskExecution.safeParse({ ...common, candidates: { gepa: { optimization: optimization(["README.md"]) } } }).success).toBe(false);
    expect(TaskExecution.safeParse({ ...common, outcome: { kind: "response", paths: ["calls.log"] }, candidates: { gepa: { optimization: optimization(["calls.log"]) } } }).success).toBe(false);
  });

  test("takes seed turns that alternate from a user turn to an assistant turn, so the prompt is the next user turn", () => {
    expect(TaskExecution.safeParse({ ...common, candidates: { manual: { contextChange } }, seed: [turn("user"), turn("assistant")] }).success).toBe(true);
    for (const seed of [[turn("user"), turn("user")], [turn("assistant"), turn("user")], [turn("user"), turn("assistant"), turn("user")]]) {
      expect(TaskExecution.safeParse({ ...common, candidates: { manual: { contextChange } }, seed }).success).toBe(false);
    }
  });
});

describe("UpstreamRepository", () => {
  test("accepts only a public HTTPS URL, so a fetch cannot use the host's SSH keys or embedded credentials", () => {
    const refs = { "v1.0.0": "0".repeat(40) };
    expect(UpstreamRepository.safeParse({ url: "https://github.com/o/r.git", refs }).success).toBe(true);
    for (const url of ["ssh://git@github.com/o/r.git", "git://github.com/o/r.git", "file:///tmp/r", "https://user:token@github.com/o/r.git"]) {
      expect(UpstreamRepository.safeParse({ url, refs }).success).toBe(false);
    }
  });
});

const search = (tasks: Array<string>, trialsPerProposal = 1) => ({ tasks, optimization: { ...optimization(["REVIEW.md"]), trialsPerProposal } });

describe("Definition with a search and a holdout", () => {
  const rubric = { task: "Grade it.", materials: "", checks: [{ id: "good", question: "Is it good?", required: true }], example: "" };
  const shared = (outcome: object = { kind: "response" }) => ({
    execution: { prompt: "Review.", withheld: [], outcome, candidates: { gepa: { search: "definition" } } },
    judgment: rubric,
    experiment: { trialsPerVariant: 3, target: 2 / 3 },
  });
  const base = {
    environment: { model: { upstream: "https://example.invalid/v1", providerID: "azure", id: "m", variant: "high", providerSettings: {}, modelSettings: {}, price: { inputUSDPerMillion: 2, outputUSDPerMillion: 10 } } },
    execution: { harness: { agent: "build", permissions: [] }, fixture: { baseCommit: "a".repeat(40), changeCommit: "b".repeat(40), exclude: [], baseEdits: [] } },
    judgment: {},
  };

  test("accepts search tasks that run its change and holdout tasks it does not search on", () => {
    expect(Definition.safeParse({ ...base, search: search(["a", "b"]), holdout: ["c"], tasks: { a: shared(), b: shared(), c: shared() } }).success).toBe(true);
  });

  test("refuses a task that runs no change, a search with fewer than two examples, a repeated task or an editable outcome, and a holdout task it searches on", () => {
    for (const definition of [
      { ...base, tasks: { a: shared() } },
      { ...base, tasks: { a: { ...shared(), execution: { ...shared().execution, candidates: {} } } } },
      { ...base, search: search(["a"]), tasks: { a: shared() } },
      { ...base, search: search(["a", "a"]), tasks: { a: shared() } },
      { ...base, search: search(["a", "b"]), tasks: { a: shared(), b: shared({ kind: "files", paths: ["REVIEW.md"] }) } },
      { ...base, search: search(["a", "b"]), holdout: ["b"], tasks: { a: shared(), b: shared() } },
      { ...base, search: search(["a", "missing"]), tasks: { a: shared() } },
    ]) {
      expect(Definition.safeParse(definition).success).toBe(false);
    }
  });

  test("refuses a search that may edit the outcome of a held-out task that runs its change, a repeated holdout task, repeated editable paths and a task named `shared-search`", () => {
    const repeated = { ...search(["a", "b"]), optimization: { ...optimization(["REVIEW.md", "REVIEW.md"]), trialsPerProposal: 1 } };
    for (const definition of [
      { ...base, search: search(["a", "b"]), holdout: ["c"], tasks: { a: shared(), b: shared(), c: shared({ kind: "files", paths: ["REVIEW.md"] }) } },
      { ...base, search: search(["a", "b"]), holdout: ["c", "c"], tasks: { a: shared(), b: shared(), c: shared() } },
      { ...base, search: repeated, tasks: { a: shared(), b: shared() } },
      { ...base, search: search(["a", "shared-search"]), tasks: { a: shared(), "shared-search": shared() } },
    ]) {
      expect(Definition.safeParse(definition).success).toBe(false);
    }
  });
});
