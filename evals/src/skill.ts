import { readdir, readFile, realpath } from "node:fs/promises";
import { isAbsolute, join, relative, resolve, sep } from "node:path";
import { fileURLToPath } from "node:url";

export type SkillRequest =
  | { kind: "list" }
  | { kind: "show"; name: string; file: string }
  | { kind: "path"; name: string };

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
  const file = await realpath(resolve(directory, request.file));
  const location = relative(directory, file);
  if (location === ".." || location.startsWith(`..${sep}`) || isAbsolute(location)) {
    throw new Error(`file is outside the bundled skill: ${request.file}`);
  }
  return readFile(file, "utf8");
}
