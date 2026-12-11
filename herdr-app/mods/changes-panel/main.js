// The Changes panel on a key, as files-panel is the Files panel's: shows the panel on Changes
// and gives git-changes the keyboard, or, when Changes is already showing, gives the keyboard
// back and hides the panel. Hiding it also hides app-sidebar's preview, the diff a click in
// Changes showed. Opened with `mod.open:changes-panel`; this copy acts, then closes itself.

import { View, div } from "gpui-kit";
import { checking, closeOverlay, layout, props, run } from "herdr";

function find(node, id) {
  if (node?.id === id) return node;
  for (const c of node?.children ?? []) {
    const hit = find(c, id);
    if (hit) return hit;
  }
  return null;
}

export default class ChangesPanel extends View {
  init() {
    if (checking()) return;
    const root = layout();
    const panel = find(root, "panel"), body = find(root, "panel-body");
    if (panel && !panel.hidden && body?.active === "changes") {
      // The keyboard goes back to the pane or sidebar Herdr still has focused.
      run("git-changes.leave");
      run("layout.hide", { id: "panel" });
      run("app-sidebar.hide:preview");
    } else {
      run("layout.select", { stack: "panel-body", child: "changes" });
      run("layout.show", { id: "panel" });
      run("git-changes.focus");
    }
    closeOverlay(props()?.overlay);
  }

  render() {
    return div();
  }
}
