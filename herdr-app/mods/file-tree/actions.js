// file-tree's file actions: what they act on, what the add and rename prompts accept, the
// context menu's items, and the scripts that change the files. No Herdr calls here: main.js
// runs the scripts with `sh -c <SCRIPT> file-tree <args>` on the tree's machine.
//
// Target, what an action acts on: { kind: "row", path, dir, link } (path relative to the tree's
// root, link: a symbolic link, dir: it opens as a folder) | { kind: "root" } (blank space).

import { parentOf } from "./tree.js";

export const ROOT = { kind: "root" };

export const targetOf = (row) => (row ? { kind: "row", path: row.path, dir: row.dir, link: row.link } : ROOT);

// The folder, relative to the root, that a new entry goes in: inside a folder, beside a file,
// or the root.
export function addFolder(target) {
  if (target.kind === "root") return "";
  return target.dir ? target.path : parentOf(target.path);
}

// The add prompt's text as { ok: true, path, dir } (path relative to the folder it goes in) or
// { ok: false, error }. A trailing "/" makes a folder, and so does `folder` (New Folder).
// Missing folders on the way are made too.
export function parseAdd(text, folder) {
  const t = String(text ?? "").trim();
  if (!t || t === "/") return { ok: false, error: "Type a name" };
  if (t.startsWith("/")) return { ok: false, error: "Type a path inside this folder, not one from /" };
  const dir = folder || t.endsWith("/");
  const parts = t.replace(/\/$/, "").split("/");
  const bad = parts.find((p) => !p || p === "." || p === ".." || p.includes("\0"));
  if (bad !== undefined) return { ok: false, error: bad ? `"${bad}" is not a name` : "A name is empty" };
  return { ok: true, path: parts.join("/"), dir };
}

// The rename prompt's text as { ok: true, name } or { ok: false, error }: a new name in the same
// folder.
export function parseRename(text, old) {
  const t = String(text ?? "").trim();
  if (!t) return { ok: false, error: "Type a name" };
  if (t.includes("/")) return { ok: false, error: "A name has no /; rename keeps the entry in its folder" };
  if (t === "." || t === ".." || t.includes("\0")) return { ok: false, error: `"${t}" is not a name` };
  if (t === old) return { ok: false, error: "Type a new name" };
  return { ok: true, name: t };
}

// The context menu's items, in order, with the key that does the same from the tree.
const ITEMS = [
  { id: "add", label: "New File", keys: "a" },
  { id: "folder", label: "New Folder", keys: "a, end with /" },
  { id: "rename", label: "Rename", keys: "r" },
  { id: "delete", label: "Delete", keys: "d" },
  { id: "copy", label: "Copy Path", keys: "y" },
];

// The root can't be renamed or deleted.
export function menuItems(target) {
  return target.kind === "root" ? ITEMS.filter((i) => i.id !== "rename" && i.id !== "delete") : ITEMS;
}

// The scripts take absolute paths. None replaces an entry that exists: each refuses with
// exit 17 and says so on stderr.
//
// CREATE <d|f> <path>: makes the missing folders above it, then the folder or an empty file.
// `set -C` makes the file's `>` fail if something appeared there since the check.
export const CREATE = `p=$2
if [ -e "$p" ] || [ -L "$p" ]; then echo "\${p##*/} already exists" >&2; exit 17; fi
mkdir -p -- "\${p%/*}" || exit 1
if [ "$1" = d ]; then mkdir -- "$p"; else set -C; : > "$p"; fi`;

// RENAME <from> <to>: `mv -n` refuses to replace what appeared since the check, and then leaves
// <from> in place, which is checked.
export const RENAME = `if [ -e "$2" ] || [ -L "$2" ]; then echo "\${2##*/} already exists" >&2; exit 17; fi
mv -n -- "$1" "$2" || exit 1
if [ -e "$1" ] || [ -L "$1" ]; then echo "\${2##*/} already exists" >&2; exit 17; fi`;

// DELETE <tree|entry> <path>: "tree" removes a real folder with everything in it, "entry" a
// file or a symbolic link as itself, never what it points to. Each refuses with exit 17 when the
// path is no longer what was confirmed, so a confirmed link never becomes a recursive delete.
export const DELETE = `if [ -d "$2" ] && [ ! -L "$2" ]; then folder=1; else folder=; fi
if [ "$1" = tree ] && [ -n "$folder" ]; then rm -rf -- "$2"
elif [ "$1" = entry ] && [ -z "$folder" ]; then rm -f -- "$2"
else echo "\${2##*/} changed since you chose to delete it" >&2; exit 17; fi`;

// How DELETE removes a target: a real folder with everything in it, else the entry itself.
export const deleteMode = (target) => (target.dir && !target.link ? "tree" : "entry");
