// One end of Herdr's status bar, so main-modded can put usage-limits between them: "left"
// draws the machine, branch and agents, "right" the palette hint, which opens the palette
// when clicked. Herdr's workspace-status draws both ends in one block and takes no props, so
// it can't leave one out; this draws each end as it does. After a Herdr update, compare with
// mods/workspace-status/main.js in the app's home (as installed on 2026-11-28, SHA-256
// bdc4e1b46865…).

import { View, div, svg } from "gpui-kit";
import { h_flex } from "gpui-base";
import { spaces, agents, theme, run, window, keys, props } from "herdr";

export default class StatusSide extends View {
  // The palette key as actually bound, not a hardcoded one; without a
  // binding the hint stays useful ("commands") instead of lying.
  hint() {
    const mac = window()?.platform === "macos";
    const mod = { cmd: mac ? "⌘" : "Ctrl+", ctrl: mac ? "⌃" : "Ctrl+", shift: mac ? "⇧" : "Shift+", alt: mac ? "⌥" : "Alt+", option: mac ? "⌥" : "Alt+" };
    const b = keys().find((k) => k.section === "global" && k.action === "app.palette");
    const parts = b && b.keys.endsWith("--") ? [...b.keys.slice(0, -2).split("-"), "-"] : b?.keys.split("-");
    const key = parts && parts.map((p) => mod[p.toLowerCase()] ?? p.toUpperCase()).join("");
    return key ? `${key}  commands` : "commands";
  }

  render() {
    const t = theme();
    const bar = h_flex().size_full().px(14).gap(16).items_center().bg(t.chrome).border_t(1).border_color(t.border).text_size(11.8).text_color(t.muted);
    if (props()?.side === "right") {
      return bar.justify_end().child(div().id("palette").text_color(t.dim).on_click(() => run("app.palette")).child(this.hint()));
    }
    const space = spaces().find(s => s.active);
    const list = agents();
    const needs = list.filter(a => a.status === "blocked").length;
    return bar
      .child(h_flex().gap(6).items_center()
        .child(svg(`mods/workspace-chrome/${space?.machine ? "server" : "monitor"}.svg`).size(13))
        .child(space?.machine ?? "This computer"))
      .when(Boolean(space?.branch), el => el.child(h_flex().gap(6).items_center()
        .child(svg("mods/workspace-chrome/branch.svg").size(13))
        .child(space.branch)))
      .child(h_flex().gap(6).items_center().child(div().size(6).rounded(3).bg(t.dim)).child(`${list.length} agents`)
        .when(needs > 0, el => el.child(div().text_color(t.blocked).child(`· ${needs} needs you`))));
  }
}
