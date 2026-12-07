// Splits the focused pane to the right with a new copy of its agent (opencode or agy, with
// the flags it runs with) or a shell, through `mux-split new --terminal <id>` on the pane's
// machine (see bin/mux_split/README.md), then focuses the new pane. Opened with
// `mod.open:mux-split-new`; this copy acts, then closes itself. Only a failure shows a toast.

import { View, div } from "gpui-kit";
import { checking, closeOverlay, exec, focused, notify, panes, props, run } from "herdr";

async function split(address) {
  // `vm-us/t3` is terminal t3 on vm-us; a bare `t3` is on this computer.
  const [machine, terminal] = address.includes("/") ? address.split("/") : [null, address];
  const r = await exec("zsh", ["-lc", 'mux-split new --json --terminal "$1"', "mux-split", terminal], { on: machine });
  if (r.code !== 0) throw new Error((r.stderr || r.stdout || `exit ${r.code}`).trim());
  // The last line: a login shell can print to stdout before the command runs.
  const placed = JSON.parse(r.stdout.trim().split("\n").at(-1));
  return { address: machine ? `${machine}/${placed.new}` : placed.new, focus: placed.focus };
}

export default class MuxSplitNew extends View {
  init(_props, cx) {
    if (checking()) return;
    const overlay = props()?.overlay;
    // Read before anything else can move the focus. A layout's terminal block has the
    // focus with no pane, and the split can only be placed beside a pane.
    const f = focused();
    cx.spawn(async (cx) => {
      try {
        if (!f?.pane || !f.terminal) throw new Error("Focus a terminal pane.");
        const placed = await split(f.terminal);
        if (!placed.focus) return;
        // mux-split edits the layout document; the app shows the pane after it reloads
        // that, and focusing before then would miss it.
        for (let waited = 0; waited < 5_000; waited += 100) {
          if (panes().some((p) => p.terminal === placed.address)) {
            run("pane.focus", { terminal: placed.address });
            return;
          }
          await cx.sleep(100);
        }
        throw new Error(`the new pane ${placed.address} did not show; it was not focused`);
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
