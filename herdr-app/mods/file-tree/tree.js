// The tree file-tree shows, the keys that move through it, and what git says about its files.
// No Herdr calls here: main.js runs the listing and git, and acts on what these say.
//
// Paths in a Tree are relative to its root ("" is the root, "a/b" a file in folder "a").
//
// TreeAction, what a key asks main.js to do (the selection has moved already):
//   { kind: "none" }
//   { kind: "preview", path }  the selection landed on a file
//   { kind: "open", path }     Enter or l on a file
//   { kind: "load", path }     a folder opened whose entries are not listed yet

// A path's folder ("" for one at the top) and last name; the same for an absolute path.
export const parentOf = (path) => path.slice(0, Math.max(0, path.lastIndexOf("/")));
export const nameOf = (path) => path.slice(path.lastIndexOf("/") + 1);

export class Tree {
  // The most entries a folder shows.
  static PER_FOLDER = 500;
  // Lists one folder, `sh -c LIST file-tree <folder>`, as Herdr's shipped Files panel does: up to
  // PER_FOLDER + 1 entries, dotfiles too but not .git, each as its kind and its name, each field
  // ended by a NUL. The kind is "d" (a folder, or a link to one, which opens as a folder) or "f",
  // and "l" after it for a symbolic link. Exits nonzero when the folder is gone.
  static LIST = 'n=0; for p in "$1"/* "$1"/.[!.]* "$1"/..?*; do [ -e "$p" ] || [ -L "$p" ] || continue; name=${p##*/}; [ "$name" = .git ] && continue; if [ -d "$p" ]; then kind=d; else kind=f; fi; [ -L "$p" ] && kind=${kind}l; printf "%s\\0%s\\0" "$kind" "$name"; n=$((n+1)); [ "$n" -gt 500 ] && break; done; test -d "$1"';

  // LIST's output as [{ name, dir, link }].
  static parseListing(stdout) {
    const fields = stdout.split("\0"), out = [];
    for (let i = 0; i + 1 < fields.length; i += 2) out.push({ name: fields[i + 1], dir: fields[i][0] === "d", link: fields[i][1] === "l" });
    return out;
  }

  entries = new Map(); // folder path -> [{ name, dir, link }], folders first, then by name
  open = new Set(); // folder paths shown open
  cut = new Set(); // folders with more than PER_FOLDER entries, shown cut short
  selected = null; // path of the selected row, or null

  // Also closes the open folders directly in `folder` that are no longer listed (deleted or
  // renamed), with everything open under them, so a refresh doesn't list a folder that's gone.
  setEntries(folder, list) {
    if (list.length > Tree.PER_FOLDER) this.cut.add(folder);
    else this.cut.delete(folder);
    const sorted = [...list].sort((a, b) => Number(b.dir) - Number(a.dir) || a.name.localeCompare(b.name));
    this.entries.set(folder, sorted.slice(0, Tree.PER_FOLDER));
    const dirs = new Set(list.filter((e) => e.dir).map((e) => (folder ? `${folder}/${e.name}` : e.name)));
    for (const open of [...this.open]) {
      if (this.open.has(open) && parentOf(open) === folder && !dirs.has(open)) this.toggle(open);
    }
  }

  // The rows shown: [{ path, name, dir, link, depth, open }], each open folder's entries under it.
  rows() {
    const out = [];
    const walk = (folder, depth) => {
      for (const { name, dir, link } of this.entries.get(folder) ?? []) {
        const path = folder ? `${folder}/${name}` : name;
        const open = dir && this.open.has(path);
        out.push({ path, name, dir, link: Boolean(link), depth, open });
        if (open) walk(path, depth + 1);
      }
    };
    walk("", 0);
    return out;
  }

  // Opens or closes a folder. Closing it closes the folders under it and forgets their entries,
  // so they are listed again when opened. Gives { kind: "load" } when it opened unlisted.
  toggle(path) {
    if (this.open.has(path)) {
      for (const folder of [...this.open]) {
        if (folder === path || folder.startsWith(`${path}/`)) {
          this.open.delete(folder);
          this.entries.delete(folder);
          this.cut.delete(folder);
        }
      }
      return { kind: "none" };
    }
    this.open.add(path);
    return this.entries.has(path) ? { kind: "none" } : { kind: "load", path };
  }

  // What a key does to the selection: "up", "down", "left", "right", "enter" or "l" (right on
  // a folder, enter on a file).
  key(name) {
    const rows = this.rows();
    if (!rows.length) return { kind: "none" };
    const at = rows.findIndex((r) => r.path === this.selected);
    if (at < 0) return this.land(rows[0]);
    const row = rows[at];
    if (name === "l") name = row.dir ? "right" : "enter";
    if (name === "down" || name === "up") {
      const next = rows[Math.max(0, Math.min(rows.length - 1, at + (name === "down" ? 1 : -1)))];
      return next === row ? { kind: "none" } : this.land(next);
    }
    if (name === "enter") return row.dir ? this.toggle(row.path) : { kind: "open", path: row.path };
    if (name === "right") {
      if (!row.dir) return { kind: "none" };
      if (!row.open) return this.toggle(row.path);
      const child = rows[at + 1];
      return child && parentOf(child.path) === row.path ? this.land(child) : { kind: "none" };
    }
    if (name === "left") {
      if (row.open) return this.toggle(row.path);
      const parent = parentOf(row.path);
      return parent ? this.land(rows.find((r) => r.path === parent)) : { kind: "none" };
    }
    return { kind: "none" };
  }

  // Opens every folder above `path`, which refresh then lists, and selects it.
  reveal(path) {
    for (let at = path.indexOf("/"); at >= 0; at = path.indexOf("/", at + 1)) this.open.add(path.slice(0, at));
    this.selected = path;
  }

  // `from` is now `to`, in the same folder: what was open or selected under it follows.
  rename(from, to) {
    const moved = (p) => (p === from ? to : p.startsWith(`${from}/`) ? to + p.slice(from.length) : p);
    for (const set of [this.open, this.cut]) {
      const all = [...set];
      set.clear();
      for (const p of all) set.add(moved(p));
    }
    this.entries = new Map([...this.entries].map(([p, list]) => [moved(p), list]));
    if (this.selected !== null) this.selected = moved(this.selected);
  }

  // `path` is gone: what was open under it closes, and a selection in it moves to the row
  // before it, else the one after it.
  remove(path) {
    const inside = (p) => p === path || p.startsWith(`${path}/`);
    if (this.selected !== null && inside(this.selected)) {
      const rows = this.rows(), at = Math.max(0, rows.findIndex((r) => r.path === path));
      const before = rows.slice(0, at).reverse().find((r) => !inside(r.path));
      this.selected = (before ?? rows.slice(at).find((r) => !inside(r.path)))?.path ?? null;
    }
    for (const p of [...this.open]) if (inside(p)) this.open.delete(p);
    for (const p of [...this.entries.keys()]) if (inside(p)) this.entries.delete(p);
    for (const p of [...this.cut]) if (inside(p)) this.cut.delete(p);
  }

  land(row) {
    this.selected = row.path;
    return row.dir ? { kind: "none" } : { kind: "preview", path: row.path };
  }
}

// What `git status --porcelain=v1 -z --ignored=matching` says about a repository's files, by
// absolute path. `top` is the repository's top folder.
export class GitStatus {
  // git's arguments, run in the top folder. --ignored=matching names an ignored folder once
  // (node_modules/), not each file in it.
  static ARGS = ["--no-optional-locks", "-c", "core.fsmonitor=false", "status", "--porcelain=v1", "-z", "--no-renames", "--untracked-files=all", "--ignored=matching"];

  marks = new Map(); // file -> "A" | "M" | "D" | "U"
  changed = new Set(); // folders with a marked file under them
  ignored = new Set(); // ignored files and folders

  static parse(stdout, top) {
    const status = new GitStatus();
    const under = (rel) => `${top.endsWith("/") ? top : `${top}/`}${rel}`;
    for (const entry of stdout.split("\0")) {
      if (entry.length < 4) continue;
      const xy = entry.slice(0, 2), path = under(entry.slice(3).replace(/\/$/, ""));
      if (xy === "!!") {
        status.ignored.add(path);
        continue;
      }
      // Unmerged: either side U, or both added or both deleted.
      const conflict = xy.includes("U") || xy === "AA" || xy === "DD";
      status.marks.set(path, conflict ? "U" : xy === "??" || xy.includes("A") ? "A" : xy.includes("D") ? "D" : "M");
      for (let folder = path.slice(0, path.lastIndexOf("/")); folder.length > top.length; folder = folder.slice(0, folder.lastIndexOf("/"))) {
        status.changed.add(folder);
      }
    }
    return status;
  }

  // Whether `path` is ignored itself or sits in an ignored folder.
  isIgnored(path) {
    for (let p = path; p; p = p.slice(0, p.lastIndexOf("/"))) if (this.ignored.has(p)) return true;
    return false;
  }
}
