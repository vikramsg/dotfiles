// The local date and time, such as "Wed 16 Dec · 11:53", right-aligned in a bar block styled as
// status-side's. It draws the bar's top border, or with props {bar: "top"} its bottom border, for
// a block in the top bar.

import { View, div } from "gpui-kit";
import { h_flex } from "gpui-base";
import { checking, theme, props } from "herdr";
import { formatDateTime, msUntilNextMinute } from "./clock.js";

export default class DateTime extends View {
  init(_props, cx) {
    if (checking()) return;
    this.tick(cx);
  }

  // Redraw at each minute's start. Each wait is aimed at the next boundary, so the clock doesn't
  // drift as a fixed 60 s interval would.
  tick(cx) {
    cx.timer.after(msUntilNextMinute(new Date()), (cx) => {
      cx.notify();
      this.tick(cx);
    });
  }

  render() {
    const t = theme();
    const top = props()?.bar === "top";
    return h_flex().size_full().min_w(0).px(14).items_center().justify_end().bg(t.chrome)
      .when(top, el => el.border_b(1)).when(!top, el => el.border_t(1)).border_color(t.border)
      .text_size(11.8).text_color(t.muted)
      .child(div().min_w(0).truncate().child(formatDateTime(new Date())));
  }
}
