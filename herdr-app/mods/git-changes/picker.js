// The panel's picker, for the base branch (`b`), a commit (`g`) and a worktree (`w`): rows
// filtered by what its search field says. No Herdr or GPUI calls here: main.js owns the field,
// runs git and builds the rows (changes.js's branchRows, commitRows and worktreeRows).
//
// PickerRow: { value, label, current }, value what Enter picks, current the one shown now.

export class Picker {
  // The keys the search field takes from main.js's bindings, by keystroke. A text field keeps
  // Up, Down and Escape to itself, so they only reach the mod through bindings as deep as it.
  static KEYS = { up: "up", down: "down", "ctrl-p": "up", "ctrl-n": "down", escape: "escape" };

  // The current row starts selected, else the first.
  constructor(all) {
    this.all = all;
    this.query = "";
    this.selected = Math.max(0, all.findIndex((r) => r.current));
  }

  // The rows whose label holds the query, ignoring case.
  rows() {
    const q = this.query.toLowerCase();
    return this.all.filter((r) => r.label.toLowerCase().includes(q));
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
