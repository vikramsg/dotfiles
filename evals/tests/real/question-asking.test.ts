/**
 * Opt-in checks of the question-asking experiment against this repository: its fixture plans without any identifier
 * of `identifiers.json`, and the manual change applies to it and edits only context files a search may edit.
 */
import { resolve } from "node:path";
import { describe, expect, test } from "vitest";
import { hostGit, planFixture, readTree } from "../../src/fixture.ts";
import { editablePaths, fixture, manualChange, readIdentifiers, startingCommit } from "../../experiments/question-asking/tasks.ts";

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
  });
});
