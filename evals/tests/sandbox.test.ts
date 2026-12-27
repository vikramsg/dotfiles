import { mkdir, mkdtemp, realpath, rm, symlink, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join, relative } from "node:path";
import { expect, test } from "vitest";
import { dependencyDirectories, hostSandbox } from "../src/sandbox.ts";

test("a platform other than macOS and Linux is refused with the supported ones named", () => {
  expect(() => hostSandbox("win32")).toThrow(/macOS.*Linux.*win32/);
});

test("the runtime allows the hoisted install directory where Node finds its packages", async () => {
  const root = await realpath(await mkdtemp(join(tmpdir(), "evals-hoisted-")));
  try {
    const modules = join(root, "node_modules");
    const dependency = join(modules, "@example", "runner");
    const source = join(root, "packages", "evals", "dist");
    await mkdir(dependency, { recursive: true });
    await mkdir(source, { recursive: true });
    await writeFile(join(dependency, "package.json"), JSON.stringify({ name: "@example/runner" }));
    expect(await dependencyDirectories(["@example/runner"], join(source, "cli.js"))).toEqual([modules]);
  } finally {
    await rm(root, { recursive: true, force: true });
  }
});

test("the runtime allows both pnpm's dependency links and the virtual store with their targets", async () => {
  const root = await realpath(await mkdtemp(join(tmpdir(), "evals-pnpm-")));
  try {
    const store = join(root, "node_modules", ".pnpm");
    const lookup = join(store, "evals@0.1.0", "node_modules");
    const source = join(lookup, "evals", "dist");
    const dependency = join(store, "@example+runner@1.0.0", "node_modules", "@example", "runner");
    await mkdir(source, { recursive: true });
    await mkdir(dependency, { recursive: true });
    await writeFile(join(dependency, "package.json"), JSON.stringify({ name: "@example/runner" }));
    await mkdir(join(lookup, "@example"));
    await symlink(relative(join(lookup, "@example"), dependency), join(lookup, "@example", "runner"));
    expect(await dependencyDirectories(["@example/runner"], join(source, "cli.js"))).toEqual([lookup, store]);
  } finally {
    await rm(root, { recursive: true, force: true });
  }
});
