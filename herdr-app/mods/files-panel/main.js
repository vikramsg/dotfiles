// The Files panel on a key, as the tab bar's Files button does it: shows the
// panel on Files and gives Files the keyboard, or, when Files is already
// showing, gives the keyboard back and hides the panel. A key runs one command
// and this takes several. Hiding the panel also hides app-sidebar's leaf
// preview, when it shows one. Opened with `mod.open:files-panel`; this copy
// acts, then closes itself.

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

export default class FilesPanel extends View {
  init() {
    if (checking()) return;
    const root = layout();
    const panel = find(root, "panel"), body = find(root, "panel-body");
    if (panel && !panel.hidden && body?.active === "files") {
      // The keyboard goes back to the pane or sidebar Herdr still has focused.
      run("file-tree.leave");
      run("layout.hide", { id: "panel" });
      // The sidebar's preview of a file clicked in the panel goes with it.
      run("app-sidebar.hide:preview");
    } else {
      run("layout.select", { stack: "panel-body", child: "files" });
      run("layout.show", { id: "panel" });
      run("file-tree.focus");
    }
    closeOverlay(props()?.overlay);
  }

  render() {
    return div();
  }
}
