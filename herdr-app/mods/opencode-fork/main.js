// Forks the OpenCode session open in the focused pane into a pane to its right, through
// `opencode-split --terminal <id>` on the pane's machine (see bin/opencode_split/README.md).
// Opened with `mod.open:opencode-fork`; this copy acts, then closes itself. Only a failure
// shows a toast: the new pane is the success.

import { View, div } from "gpui-kit";
import { checking, closeOverlay, exec, focused, notify, props } from "herdr";

async function fork(address) {
  // `vm-us/t3` is terminal t3 on vm-us; a bare `t3` is on this computer.
  const [machine, terminal] = address.includes("/") ? address.split("/") : [null, address];
  const r = await exec("zsh", ["-lc", 'opencode-split --terminal "$1"', "opencode-fork", terminal], { on: machine });
  if (r.code !== 0) throw new Error((r.stderr || r.stdout || `exit ${r.code}`).trim());
}

export default class OpencodeFork extends View {
  init(_props, cx) {
    if (checking()) return;
    const overlay = props()?.overlay;
    // Read before anything else can move the focus. A layout's terminal block has the
    // focus with no pane, and the fork can only be placed beside a pane.
    const f = focused();
    cx.spawn(async () => {
      try {
        if (!f?.pane || !f.terminal) throw new Error("Focus a pane running OpenCode.");
        await fork(f.terminal);
      } catch (e) {
        notify({ title: "Could not fork OpenCode", body: String(e?.message ?? e), level: "warning" });
      } finally {
        closeOverlay(overlay);
      }
    });
  }

  render() {
    return div();
  }
}
