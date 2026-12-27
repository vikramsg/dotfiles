import { cp, mkdir, mkdtemp, readFile, rm, symlink, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { isAbsolute, join } from "node:path";
import { afterEach, beforeEach, expect, test } from "vitest";
import { skill } from "../src/skill.ts";

let directory: string;
beforeEach(async () => {
  directory = await mkdtemp(join(tmpdir(), "evals-skill-"));
});
afterEach(async () => {
  await rm(directory, { recursive: true, force: true });
});

test("lists the shipped skill", async () => {
  expect(await skill({ kind: "list" })).toBe("agent-eval\n");
});

test("prints the bundled skill and named reference without modifying their contents", async () => {
  const path = (await skill({ kind: "path", name: "agent-eval" })).trimEnd();
  for (const file of ["SKILL.md", "references/experiment-workflow.md"]) {
    expect(await skill({ kind: "show", name: "agent-eval", file })).toBe(await readFile(join(path, file), "utf8"));
  }
});

test("locates a directory that can be copied with all its references", async () => {
  const path = (await skill({ kind: "path", name: "agent-eval" })).trimEnd();
  expect(isAbsolute(path)).toBe(true);
  const copy = join(directory, "agent-eval");
  await cp(path, copy, { recursive: true });
  const entry = await readFile(join(copy, "SKILL.md"), "utf8");
  const links = [...entry.matchAll(/\]\((references\/[^)#]+)/g)].map((match) => match[1]);
  expect(new Set(links).size).toBe(2);
  for (const link of links) {
    expect(await readFile(join(copy, link ?? ""), "utf8")).not.toBe("");
  }
});

test("rejects an unknown skill name or an absent file", async () => {
  await expect(skill({ kind: "path", name: "unknown" })).rejects.toThrow(/unknown bundled skill/);
  await expect(skill({ kind: "show", name: "agent-eval", file: "missing.md" })).rejects.toMatchObject({ code: "ENOENT" });
});

test("rejects file paths and links that resolve outside the skill", async () => {
  await mkdir(join(directory, "skill"));
  const outside = join(directory, "outside.md");
  await writeFile(outside, "outside");
  await symlink(outside, join(directory, "skill", "link.md"));
  for (const file of ["../outside.md", outside, "link.md"]) {
    await expect(skill({ kind: "show", name: "skill", file }, directory)).rejects.toThrow(/outside the bundled skill/);
  }
});
