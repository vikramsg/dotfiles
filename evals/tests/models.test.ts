import { describe, expect, test } from "vitest";
import { FixturePath, TaskExecution, UpstreamRepository } from "../src/models.ts";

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

const optimization = (editablePaths: Array<string>) => ({ editablePaths, price: { inputUSDPerMillion: 2, outputUSDPerMillion: 10 }, maxProposals: 3, trialsPerProposal: 2 });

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
