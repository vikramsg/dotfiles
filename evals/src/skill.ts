import { cp, mkdir, mkdtemp, readdir, readFile, realpath, rename, rm } from "node:fs/promises";
import { basename, dirname, isAbsolute, join, relative, resolve, sep } from "node:path";
import { fileURLToPath } from "node:url";
import type { SkillRequest } from "./models.ts";

function outside(directory: string, path: string): boolean {
  const location = relative(directory, path);
  return location === ".." || location.startsWith(`..${sep}`) || isAbsolute(location);
}

async function canonicalDirectory(directory: string): Promise<string> {
  try {
    return await realpath(directory);
  } catch (error) {
    if (!(error instanceof Error && "code" in error && error.code === "ENOENT")) {
      throw error;
    }
    return join(await canonicalDirectory(dirname(directory)), basename(directory));
  }
}

async function installSkill(source: string, directory: string, name: string, force: boolean): Promise<string> {
  const parent = await canonicalDirectory(directory);
  const destination = join(parent, name);
  if (!outside(source, destination) || !outside(destination, source)) {
    throw new Error("the installation overlaps the bundled skill");
  }
  await mkdir(parent, { recursive: true });
  if (!force) {
    try {
      await mkdir(destination);
    } catch (error) {
      if (error instanceof Error && "code" in error && error.code === "EEXIST") {
        throw new Error(`${destination} already exists; use --force to replace it`, { cause: error });
      }
      throw error;
    }
    try {
      await cp(source, destination, { recursive: true, verbatimSymlinks: true });
    } catch (error) {
      await rm(destination, { recursive: true, force: true });
      throw error;
    }
    return destination;
  }

  const staged = await mkdtemp(join(parent, ".skill-install-"));
  try {
    const replacement = join(staged, name);
    await cp(source, replacement, { recursive: true, verbatimSymlinks: true });
    await rm(destination, { recursive: true, force: true });
    await rename(replacement, destination);
    return destination;
  } finally {
    await rm(staged, { recursive: true, force: true });
  }
}

/** Returns the CLI text for a bundled skill, with `show` preserving the file's own newline. */
export async function skill(request: SkillRequest, root = fileURLToPath(new URL("../skills/", import.meta.url))): Promise<string> {
  const entries = await readdir(root, { withFileTypes: true });
  const names = entries.filter((entry) => entry.isDirectory()).map((entry) => entry.name);
  if (request.kind === "list") {
    return names.toSorted().map((name) => `${name}\n`).join("");
  }
  if (!names.includes(request.name)) {
    throw new Error(`unknown bundled skill: ${request.name}`);
  }
  const directory = await realpath(join(root, request.name));
  if (request.kind === "path") {
    return `${directory}\n`;
  }
  if (request.kind === "install") {
    return `${await installSkill(directory, request.directory, request.name, request.force)}\n`;
  }
  const file = await realpath(resolve(directory, request.file));
  if (outside(directory, file)) {
    throw new Error(`file is outside the bundled skill: ${request.file}`);
  }
  return readFile(file, "utf8");
}
