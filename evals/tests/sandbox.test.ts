import { chmod, mkdir, mkdtemp, realpath, rm, symlink, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join, relative } from "node:path";
import { afterEach, beforeEach, describe, expect, test } from "vitest";
import { dependencyDirectories, hostSandbox, hostUv } from "../src/sandbox.ts";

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

describe("hostUv", () => {
  let dir: string;
  beforeEach(async () => {
    dir = await realpath(await mkdtemp(join(tmpdir(), "evals-uv-")));
  });
  afterEach(async () => {
    await rm(dir, { recursive: true, force: true });
  });

  /** Creates `<dir>/<name>/<file>` with mode `mode` and returns the directory. */
  const binary = async (name: string, file: string, mode = 0o755) => {
    const directory = join(dir, name);
    await mkdir(directory, { recursive: true });
    await writeFile(join(directory, file), "");
    await chmod(join(directory, file), mode);
    return directory;
  };

  test("returns the real path of the first executable uv, past missing directories and a non-executable uv", async () => {
    const plain = await binary("plain", "uv", 0o644);
    const install = await binary("install", "uv");
    const linked = join(dir, "bins");
    await mkdir(linked);
    await symlink(join(install, "uv"), join(linked, "uv"));
    expect(await hostUv([join(dir, "missing"), plain, linked].join(":"), [])).toBe(join(install, "uv"));
  });

  test("leaves out a uv the sandbox's own tool directories hold, a shim that resolves to another program, and an empty PATH", async () => {
    const system = await binary("system", "uv");
    const mise = await binary("mise", "mise");
    const shims = join(dir, "shims");
    await mkdir(shims);
    await symlink(join(mise, "mise"), join(shims, "uv"));
    expect(await hostUv(system, [system])).toBeUndefined();
    expect(await hostUv(shims, [])).toBeUndefined();
    expect(await hostUv(undefined, [])).toBeUndefined();
  });
});
