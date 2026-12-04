// Forks the OpenCode session open in the focused pane into a pane to its right, through
// `opencode-split --terminal <id>` on the pane's machine (see bin/opencode_split/README.md).
// Opened with `mod.open:opencode-fork`; this copy acts, then closes itself. Only a failure
// shows a toast: the new pane is the success.

import { View, div } from "gpui-kit";
import { checking, closeOverlay, exec, focused, notify, props } from "herdr";

async function fork(address) {
  // `vm-us/t3` is terminal t3 on vm-us; a bare `t3` is on this computer.
  const [machine, terminal] = address.includes("/") ? address.split("/") : [null, address];
  const r = await exec("zsh", ["-lc", 'opencode-split --terminal "$1"', "opencode-fork", terminal], { on: machine, timeout: 60000 }).catch((e) => ({
    code: -1,
    stderr: String(e?.message ?? e),
  }));
  if (r.code !== 0) throw new Error((r.stderr || r.stdout || `exit ${r.code}`).trim());
}

export default class OpencodeFork extends View {
  init(_props, cx) {
    if (checking()) return;
    const overlay = props()?.overlay;
    // Read before anything else can move the focus.
    const address = focused()?.terminal;
    cx.spawn(async () => {
      try {
        if (!address) throw new Error("The focused pane is not a terminal.");
        await fork(address);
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
