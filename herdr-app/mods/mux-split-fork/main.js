// Forks the OpenCode session shown in the focused pane into a pane to its right, keeping
// the focus: `mux-split-go fork --terminal <id>` on the pane's machine forks it and says what
// to run (see bin/mux_split_go/README.md), and terminal.open opens it right of the pane.
// Opened with `mod.open:mux-split-fork`; this copy acts, then closes itself. Only a failure
// shows a toast: the new pane is the success.

import { View, div } from "gpui-kit";
import { checking, closeOverlay, exec, focused, notify, panes, props, run } from "herdr";

// mux-split-go prints this before anything that can fail after OpenCode made the fork, so a
// failure can still say which session to open.
const forkedLine = (stdout) => stdout.split("\n").find((line) => line.startsWith("Forked OpenCode session:"));

async function fork(address) {
  // `vm-us/t3` is terminal t3 on vm-us; a bare `t3` is on this computer.
  const [machine, terminal] = address.includes("/") ? address.split("/") : [null, address];
  const r = await exec("zsh", ["-lc", 'mux-split-go fork --json --terminal "$1"', "mux-split-go", terminal], { on: machine });
  if (r.code !== 0) {
    const error = [r.stderr.trim() || r.stdout.trim() || `exit ${r.code}`, forkedLine(r.stdout)];
    throw new Error([...new Set(error.filter(Boolean))].join("\n"));
  }
  // The last line: a login shell can print to stdout before the command runs.
  return { forked: forkedLine(r.stdout), ...JSON.parse(r.stdout.trim().split("\n").at(-1)) };
}

export default class MuxSplitFork extends View {
  init(_props, cx) {
    if (checking()) return;
    const overlay = props()?.overlay;
    // Read before anything else can move the focus. A layout's terminal block has the
    // focus with no pane, and the fork can only be placed beside a pane.
    const f = focused();
    cx.spawn(async (cx) => {
      let forked = null;
      try {
        if (!f?.pane || !f.terminal) throw new Error("Focus a pane running OpenCode.");
        const launch = await fork(f.terminal);
        forked = launch.forked;
        if (!panes().some((p) => p.pane === f.pane)) throw new Error("The pane closed; the fork was not opened.");
        const before = new Set(panes().filter((p) => p.tab === f.tab).map((p) => p.pane));
        // terminal.open splits the focused pane, and the focus may have moved while
        // mux-split-go ran. Commands apply in order, so it splits f.pane.
        run("pane.focus", { pane: f.pane });
        run("terminal.open", {
          place: "right",
          ...(launch.cwd ? { folder: launch.cwd } : {}),
          ...(launch.argv.length ? { argv: launch.argv } : {}),
        });
        // terminal.open focuses the new pane once it shows (about 250-400 ms here and on
        // vm-us), so the focus goes back only after that.
        for (let waited = 0; waited < 5_000; waited += 50) {
          if (panes().some((p) => p.tab === f.tab && !before.has(p.pane) && p.focused)) {
            run("pane.focus", { pane: f.pane });
            return;
          }
          await cx.sleep(50);
        }
        throw new Error("The fork's pane did not show.");
      } catch (e) {
        const body = [String(e?.message ?? e), forked].filter(Boolean).join("\n");
        notify({ title: "Could not fork the session", body, level: "warning" });
      } finally {
        closeOverlay(overlay);
      }
    });
  }

  render() {
    return div();
  }
}
