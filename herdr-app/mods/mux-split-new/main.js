// Splits the focused pane to the right with a new copy of its agent (opencode-native or agy,
// with the flags it runs with) or a shell: `mux-split-go new --terminal <id>` on the pane's machine
// says what to run (see bin/mux_split_go/README.md), and terminal.open opens it right of the
// pane, focused. Opened with `mod.open:mux-split-new`; this copy acts, then closes itself.
// Only a failure shows a toast.

import { View, div } from "gpui-kit";
import { checking, closeOverlay, exec, focused, notify, panes, props, run } from "herdr";

async function launch(address) {
  // `vm-us/t3` is terminal t3 on vm-us; a bare `t3` is on this computer.
  const [machine, terminal] = address.includes("/") ? address.split("/") : [null, address];
  const r = await exec("zsh", ["-lc", 'mux-split-go new --json --terminal "$1"', "mux-split-go", terminal], { on: machine });
  if (r.code !== 0) throw new Error((r.stderr || r.stdout || `exit ${r.code}`).trim());
  // The last line: a login shell can print to stdout before the command runs.
  return JSON.parse(r.stdout.trim().split("\n").at(-1));
}

export default class MuxSplitNew extends View {
  init(_props, cx) {
    if (checking()) return;
    const overlay = props()?.overlay;
    // Read before anything else can move the focus. A layout's terminal block has the
    // focus with no pane, and the split can only be placed beside a pane.
    const f = focused();
    cx.spawn(async () => {
      try {
        if (!f?.pane || !f.terminal) throw new Error("Focus a terminal pane.");
        const { cwd, argv } = await launch(f.terminal);
        if (!panes().some((p) => p.pane === f.pane)) throw new Error("The pane closed; nothing was opened.");
        // terminal.open splits the focused pane, and the focus may have moved while
        // mux-split-go ran. Commands apply in order, so it splits f.pane.
        run("pane.focus", { pane: f.pane });
        run("terminal.open", { place: "right", ...(cwd ? { folder: cwd } : {}), ...(argv.length ? { argv } : {}) });
      } catch (e) {
        notify({ title: "Could not split the pane", body: String(e?.message ?? e), level: "warning" });
      } finally {
        closeOverlay(overlay);
      }
    });
  }

  render() {
    return div();
  }
}
