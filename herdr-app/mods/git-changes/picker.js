// The panel's picker, for the base branch (`b`), a commit (`g`) and a worktree (`w`): rows
// filtered by what its search field says. No Herdr or GPUI calls here: main.js owns the field,
// runs git and builds the rows (changes.js's branchRows, commitRows and worktreeRows).
//
// PickerRow: { value, label, current }, value what Enter picks, current the one shown now.

// A key in the picker's field, which leaves Up, Down, Ctrl+P, Ctrl+N and Esc to the panel:
// { kind: "move", delta } | { kind: "close" } | null (the field's, or the app's).
export function pickerKey(e) {
  const m = e.modifiers ?? {};
  if (m.alt || m.platform || m.function || m.shift) return null;
  if (m.control) return e.key === "p" ? { kind: "move", delta: -1 } : e.key === "n" ? { kind: "move", delta: 1 } : null;
  if (e.key === "up" || e.key === "down") return { kind: "move", delta: e.key === "up" ? -1 : 1 };
  return e.key === "escape" ? { kind: "close" } : null;
}

export class Picker {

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
