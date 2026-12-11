// The changed files as a tree, and the keys that move through it. No Herdr calls here: main.js
// shows the rows and acts on what a key or click asks for.
//
// Paths are relative to the repository's top ("a/b" is file b in folder a). Folders show open
// until closed, and stay closed across refreshes while they still hold a change.
//
// TreeAction, what a key asks main.js to do (the selection has moved already):
//   { kind: "none" }
//   { kind: "preview", file }  the selection landed on a file: show its diff
//   { kind: "open", file }     Enter on a file: open it in nvim
// file: a ChangedFile (changes.js).

const parentOf = (path) => path.slice(0, Math.max(0, path.lastIndexOf("/")));

export class ChangeTree {
  files = []; // ChangedFiles, as git listed them
  closed = new Set(); // folder paths shown closed
  selected = null; // path of the selected row, or null

  // A new listing. Forgets closed folders that no longer hold a change and a selection that is
  // gone, which then goes to the first file.
  setFiles(files) {
    this.files = files;
    const folders = new Set(files.flatMap((f) => ancestors(f.path)));
    for (const path of [...this.closed]) if (!folders.has(path)) this.closed.delete(path);
    if (this.selected !== null && !this.rows().some((r) => r.path === this.selected)) this.selected = null;
  }

  // The rows shown: [{ path, name, dir, depth, open, file }], folders before files, each by
  // name, a closed folder's rows left out. `file` is the ChangedFile of a file row.
  rows() {
    const root = { dirs: new Map(), files: [] };
    for (const file of this.files) {
      let node = root;
      const parts = file.path.split("/");
      for (const name of parts.slice(0, -1)) {
        if (!node.dirs.has(name)) node.dirs.set(name, { dirs: new Map(), files: [] });
        node = node.dirs.get(name);
      }
      node.files.push({ name: parts.at(-1), file });
    }
    const out = [];
    const walk = (node, folder, depth) => {
      for (const name of [...node.dirs.keys()].sort((a, b) => a.localeCompare(b))) {
        const path = folder ? `${folder}/${name}` : name;
        const open = !this.closed.has(path);
        out.push({ path, name, dir: true, depth, open, file: null });
        if (open) walk(node.dirs.get(name), path, depth + 1);
      }
      for (const { name, file } of [...node.files].sort((a, b) => a.name.localeCompare(b.name))) {
        out.push({ path: file.path, name, dir: false, depth, open: false, file });
      }
    };
    walk(root, "", 0);
    return out;
  }

  toggle(path) {
    if (this.closed.has(path)) this.closed.delete(path);
    else this.closed.add(path);
  }

  // What a key does to the selection: "up", "down", "left", "right" or "enter". With nothing
  // selected, any of them selects the first row.
  key(name) {
    const rows = this.rows();
    if (!rows.length) return { kind: "none" };
    const at = rows.findIndex((r) => r.path === this.selected);
    if (at < 0) return this.land(rows[0]);
    const row = rows[at];
    if (name === "down" || name === "up") {
      const next = rows[Math.max(0, Math.min(rows.length - 1, at + (name === "down" ? 1 : -1)))];
      return next === row ? { kind: "none" } : this.land(next);
    }
    if (name === "enter") {
      if (!row.dir) return { kind: "open", file: row.file };
      this.toggle(row.path);
      return { kind: "none" };
    }
    if (name === "right") {
      if (!row.dir) return { kind: "none" };
      if (!row.open) {
        this.toggle(row.path);
        return { kind: "none" };
      }
      return this.land(rows[at + 1]);
    }
    if (name === "left") {
      if (row.dir && row.open) {
        this.toggle(row.path);
        return { kind: "none" };
      }
      const parent = parentOf(row.path);
      return parent ? this.land(rows.find((r) => r.path === parent)) : { kind: "none" };
    }
    return { kind: "none" };
  }

  land(row) {
    this.selected = row.path;
    return row.dir ? { kind: "none" } : { kind: "preview", file: row.file };
  }
}

// The folders a path sits in, outermost first: "a/b/c" -> ["a", "a/b"].
function ancestors(path) {
  const parts = path.split("/").slice(0, -1);
  return parts.map((_, i) => parts.slice(0, i + 1).join("/"));
}
