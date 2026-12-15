import { describe, expect, test } from "vitest";
import { Definition, FixturePath, Replay, TaskExecution, UpstreamRepository } from "../src/models.ts";

describe("FixturePath", () => {
  test("accepts nested relative paths", () => {
    expect(FixturePath.safeParse("rex/README.md").success).toBe(true);
  });

  test("rejects paths that could leave the fixture", () => {
    for (const path of ["../AGENTS.md", "/etc/passwd", "rex/../../x", "rex//README.md", "./AGENTS.md", String.raw`a\b`]) {
      expect(FixturePath.safeParse(path).success).toBe(false);
    }
  });
});

const optimization = (editablePaths: Array<string>) => ({ editablePaths, maxProposals: 3, trialsPerProposal: 2 });

describe("TaskExecution", () => {
  const common = { prompt: "Update the docs.", withheld: ["README.md"], outcome: { kind: "files", paths: ["README.md"] } };
  const contextChange = { description: "guidance", edits: [{ kind: "add", path: "GUIDE.md", content: "Write for readers." }] };

  test("takes a given context change or an optimization, never both", () => {
    expect(TaskExecution.safeParse({ ...common, contextChange }).success).toBe(true);
    expect(TaskExecution.safeParse({ ...common, optimization: optimization(["REVIEW.md"]) }).success).toBe(true);
    expect(TaskExecution.safeParse({ ...common, contextChange, optimization: optimization(["REVIEW.md"]) }).success).toBe(false);
  });

  test("refuses an optimization that may edit the task's outcome or withheld files", () => {
    expect(TaskExecution.safeParse({ ...common, optimization: optimization(["README.md"]) }).success).toBe(false);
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
    execution: { prompt: "Review.", withheld: [], outcome },
    judgment: rubric,
    experiment: { trialsPerVariant: 3, target: 2 / 3 },
  });
  const base = {
    environment: { model: { upstream: "https://example.invalid/v1", providerID: "p", id: "m", variant: "high", providerSettings: {}, modelSettings: {}, price: { inputUSDPerMillion: 2, outputUSDPerMillion: 10 } } },
    execution: { harness: { agent: "build", permissions: [] }, fixture: { baseCommit: "a".repeat(40), changeCommit: "b".repeat(40), exclude: [], baseEdits: [] } },
    judgment: {},
  };

  test("accepts search tasks that run its change and holdout tasks it does not search on", () => {
    expect(Definition.safeParse({ ...base, search: search(["a", "b"]), holdout: ["c"], tasks: { a: shared(), b: shared(), c: shared() } }).success).toBe(true);
  });

  test("refuses a task that runs no change, a search with fewer than two examples, a repeated task, an editable outcome of any task that runs the change, and a holdout task it searches on", () => {
    for (const definition of [
      { ...base, tasks: { a: shared() } },
      { ...base, search: search(["a"]), tasks: { a: shared() } },
      { ...base, search: search(["a", "a"]), tasks: { a: shared() } },
      { ...base, search: search(["a", "b"]), tasks: { a: shared(), b: shared({ kind: "files", paths: ["REVIEW.md"] }) } },
      { ...base, search: search(["a", "b"]), tasks: { a: shared(), b: shared({ kind: "response", paths: ["REVIEW.md"] }) } },
      { ...base, search: search(["a", "b"]), holdout: ["b"], tasks: { a: shared(), b: shared() } },
      { ...base, search: search(["a", "b"]), holdout: ["c"], tasks: { a: shared(), b: shared(), c: shared({ kind: "files", paths: ["REVIEW.md"] }) } },
      { ...base, search: search(["a", "missing"]), tasks: { a: shared() } },
    ]) {
      expect(Definition.safeParse(definition).success).toBe(false);
    }
  });

  test("accepts a task whose candidates are a given change and the search's, which the search may run on", () => {
    const manual = { description: "guidance", edits: [{ kind: "add", path: "GUIDE.md", content: "Ask once." }] };
    const both = { ...shared(), execution: { ...shared().execution, candidates: { manual: { contextChange: manual }, gepa: { search: "definition" } } } };
    expect(Definition.safeParse({ ...base, search: search(["a", "b"]), tasks: { a: both, b: both } }).success).toBe(true);
    expect(Definition.safeParse({ ...base, tasks: { a: both } }).success).toBe(false);
  });

  test("refuses a replay without a Claude Agent session model", () => {
    const replaying = { ...shared(), execution: { ...shared().execution, contextChange: { description: "d", edits: [] }, replay: { messages: [{ role: "user", content: [{ type: "text", text: "hi" }] }] } } };
    expect(Definition.safeParse({ ...base, tasks: { a: replaying } }).success).toBe(false);
  });
});

const user = (...content: Array<object>) => ({ role: "user", content });
const assistant = (...content: Array<object>) => ({ role: "assistant", content });

const accepts = (...messages: Array<object>) => Replay.safeParse({ messages }).success;

describe("Replay", () => {
  const call = { type: "tool_use", id: "toolu_1", name: "read", input: { path: "a" } };
  const result = { type: "tool_result", tool_use_id: "toolu_1", content: [{ type: "text", text: [{ text: "1: " }, { file: "SKILL.md" }] }] };
  const reminder = { role: "system", content: "<system-reminder>The user allowed it.</system-reminder>" };

  test("accepts a conversation that ends mid-turn after its tool results, with system messages between turns", () => {
    expect(accepts(user({ type: "text", text: "Go" }), reminder, assistant(call), user(result), reminder)).toBe(true);
  });

  test("refuses one that ends on the assistant, leaves a tool call unanswered or answered late, answers none, or holds thinking", () => {
    for (const messages of [
      [user({ type: "text", text: "Go" }), assistant(call)],
      [user({ type: "text", text: "Go" }), assistant(call), user({ type: "text", text: "next" })],
      [user({ type: "text", text: "Go" }), assistant(call), reminder, user(result)],
      [user({ type: "text", text: "Go" }), assistant({ type: "text", text: "ok" }), user(result)],
      [user({ type: "text", text: "Go" }), assistant({ type: "thinking", thinking: "t", signature: "s" }, call), user(result)],
    ]) {
      expect(accepts(...messages)).toBe(false);
    }
  });
});
