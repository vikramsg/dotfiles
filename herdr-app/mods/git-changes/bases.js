// The base-branch picker (`b`): Automatic, then the repository's local branches, filtered by what
// its search field says. No Herdr or GPUI calls here: main.js owns the field and runs git.
//
// PickerRow: { base: Base, label } (Base as in changes.js).

export class BasePicker {
  // The keys the search field takes from main.js's bindings, by keystroke. A text field keeps
  // Up, Down and Escape to itself, so they only reach the mod through bindings as deep as it.
  static KEYS = { up: "up", down: "down", "ctrl-p": "up", "ctrl-n": "down", escape: "escape" };

  // branches: local branch names. chosen: the worktree's Base now, which starts selected.
  constructor(branches, chosen) {
    this.branches = branches;
    this.chosen = chosen;
    this.query = "";
    this.selected = Math.max(0, this.rows().findIndex((r) => sameBase(r.base, chosen)));
  }

  // Automatic and the branches whose name holds the query, ignoring case.
  rows() {
    const q = this.query.toLowerCase();
    const all = [{ base: { kind: "automatic" }, label: "Automatic" }, ...this.branches.map((ref) => ({ base: { kind: "chosen", ref }, label: ref }))];
    return all.filter((r) => r.label.toLowerCase().includes(q));
  }

  // A new query selects the first match.
  filter(query) {
    this.query = query;
    this.selected = 0;
  }

  move(delta) {
    const n = this.rows().length;
    if (n) this.selected = Math.min(n - 1, Math.max(0, this.selected + delta));
  }

  current() {
    return this.rows()[this.selected] ?? null;
  }
}

export function sameBase(a, b) {
  return a.kind === b.kind && (a.kind === "automatic" || a.ref === b.ref);
}
