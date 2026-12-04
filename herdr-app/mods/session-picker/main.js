// Go to an agent session or a space (popup, at: "top", on cmd-p). Lists sessions (tabs with an
// agent), each once with its space, in sessions.js's groups: Active, Needs you, Recent spaces,
// Recent agents; then Spaces, every space with no session. Type to filter, ↑/↓ and Enter to go,
// ctrl+d to close a session's tab, Esc to leave. Last rows: new work (a tab here, a space on this
// computer or on each connected machine).
//
// A copy of Herdr's shipped `picker` (mods/picker/main.js in the app's home, Herdr 0.1.18).
// After a Herdr update, compare that file with this one:
// - Ours: sessions.js (which sessions and spaces, in which group and order); the group heads,
//   session rows and space rows in rows() and render(), with the machine and "opened 5m ago";
//   the selection kept by row key, not position, in key(), at() and the key, wheel and submit
//   handlers, so it stays on its session as sessions move between groups.
// - Herdr's: the space colors and avatars, the scrolling strip, the new tab and new space rows.
// - Not copied: Herdr's "earlier" fold of quiet spaces; every group stays expanded.

import { View, div, svg } from "gpui-kit";
import { v_flex, h_flex, InputState, Input } from "gpui-base";
import { agents, spaces, terminals, focused, run, hc, theme, settings, props, closeOverlay, shared, setShared } from "herdr";
import { pickerList } from "./sessions.js";

// Space colors, kept by space id in shared "space.colors": a theme
// color name ("ansi6") or a picked #rrggbb. A space seen without one gets
// the theme color fewest spaces use, once; every mod does the same in the
// same order, so they agree, and adding or renaming spaces moves nothing.
function spaceColors() {
  const order = ["ansi6", "ansi3", "ansi4", "ansi5", "ansi2", "ansi1"];
  const ids = new Set(spaces().map((p) => p.id));
  const kept = Object.fromEntries(Object.entries(shared("space.colors") ?? {}).filter(([id]) => ids.has(id)));
  let changed = Object.keys(kept).length !== Object.keys(shared("space.colors") ?? {}).length;
  for (const p of spaces()) {
    if (kept[p.id] || p.name === "~") continue;
    const uses = (c) => Object.values(kept).filter((v) => v === c).length;
    kept[p.id] = order.reduce((best, c) => (uses(c) < uses(best) ? c : best));
    changed = true;
  }
  if (changed) setShared("space.colors", kept);
  return kept;
}
function spaceColor(t, p) {
  if (p.name === "~") return t.dim;
  // spaceColors() gives every other space a color.
  const c = spaceColors()[p.id];
  const mark = { ansi6: "#22a99a", ansi3: "#e3814f", ansi4: "#5b8def", ansi5: "#8b7cf6", ansi2: "#3fae6a", ansi1: "#d9649a" };
  return c.startsWith("#") ? c : (mark[c] ?? t[c]);
}

// Keep the whole leading emoji in the avatar (same rule in spaces and picker).
// Newer pictographs such as 🖥 may be drawn as emoji without VS16. A trailing
// selector, modifier or joiner can signal that we matched only part of a glyph.
function spaceAvatar(name) {
  const emoji = /^(?:[#*0-9]\uFE0F?\u20E3|\p{Regional_Indicator}{2}|(?:\p{Emoji_Presentation}|(?=[\u{1F000}-\u{1FFFF}])\p{Extended_Pictographic}|\p{Extended_Pictographic}(?=\uFE0F)|\p{Emoji_Modifier_Base}(?=\p{Emoji_Modifier}))\uFE0F?[\p{Emoji_Modifier}\u{E0020}-\u{E007F}]*(?:\u200D\p{Extended_Pictographic}\uFE0F?\p{Emoji_Modifier}?)*)(?![\p{Grapheme_Extend}\p{Emoji_Modifier}\u200D])/u;
  return emoji.exec(name)?.[0] ?? ([...name][0]?.toUpperCase() ?? "?");
}

export default class Picker extends View {
  init(_props, cx) {
    this.filter = "";
    this.input = InputState.new({ placeholder: "Go to a tab, space or agent…" });
    this.input.on("change", (_e, cx) => {
      this.filter = this.input.value();
      this.sel = null;
      cx.notify();
    });
    this.input.on("submit", () => {
      const pickable = this.rows().filter((r) => r.kind !== "head");
      this.go(pickable[this.at(pickable)]);
    });
    this.input.focus();
    cx.timer.after(600, () => this.input.focus());
    // The selected row by key, not position: sessions move as their agents change state.
    // null until the first render (and after typing): the first row, the newest active session.
    this.sel = null;
    this.scroll = 0;
    this.machines = [];
    this.handle = cx.focus_handle();
    cx.spawn(async (cx) => {
      try {
        const r = await hc(["machine", "ls", "--json"]);
        if (r.code === 0) this.machines = (JSON.parse(r.stdout).machines ?? []).filter((m) => m.state === "connected" && !m.temporary).map((m) => m.name);
      } catch {}
      cx.notify();
    });
  }

  close() {
    closeOverlay(props().overlay);
  }

  key(r) {
    if (r.kind === "ctx") return r.ctx.id;
    if (r.kind === "space") return `space:${r.w.id}`;
    if (r.kind === "new-space") return `new-space:${r.machine ?? ""}`;
    return r.kind;
  }

  // Where the selected row is now; the first row once it has gone (its tab closed, filtered out).
  at(pickable) {
    return Math.max(0, pickable.findIndex((r) => this.key(r) === this.sel));
  }

  rows() {
    const out = [];
    const opened = shared("space-history.opened") ?? {};
    const listed = pickerList({ spaces, agents, terminals }, { opened, here: focused()?.space ?? null, query: this.filter });
    for (const g of listed.groups) {
      out.push({ kind: "head", title: g.title });
      out.push(...g.rows.map((s) => ({ kind: "ctx", ...s })));
    }
    if (listed.spaces.length) {
      out.push({ kind: "head", title: "Spaces" });
      out.push(...listed.spaces.map((s) => ({ kind: "space", ...s })));
    }
    out.push({ kind: "new" });
    out.push({ kind: "new-space", machine: null });
    for (const m of this.machines) out.push({ kind: "new-space", machine: m });
    return out;
  }

  go(r) {
    if (!r) return;
    this.close();
    if (r.kind === "ctx") run("tab.select", { id: r.ctx.id });
    else if (r.kind === "space") run("space.select", { id: r.w.id });
    else if (r.kind === "new") run("tab.new");
    else if (r.kind === "new-space") run("space.new", { machine: r.machine ?? "" });
  }

  // How long ago, as the agents list writes it.
  ago(ms) {
    const m = Math.floor((Date.now() - ms) / 60000);
    if (m < 1) return "just now";
    if (m < 60) return `${m}m ago`;
    if (m < 1440) return `${Math.floor(m / 60)}h ago`;
    return `${Math.floor(m / 1440)}d ago`;
  }

  glyph(t, st) {
    if (st === "working") return svg("mods/workspace-chrome/spinner.svg").size(12).flex_none().text_color(t.working).spin(900);
    return div().w(12).flex_none().text_color(t[st] ?? t.dim).child(st === "idle" ? "○" : st ? "●" : "·");
  }

  render() {
    const t = theme();
    const rows = this.rows();
    const pickable = rows.filter((r) => r.kind !== "head");
    const sel = pickable[this.at(pickable)];
    // Hold the row shown as selected, so a session moving above it doesn't move the selection.
    this.sel = this.key(sel);
    // One continuous strip: each row (and the group title before it) at a fixed
    // y. Scrolling moves the strip only as far as it takes to keep the selected
    // row in view, so the arrows can't run the selection off the list.
    const H = { head: 29, new: 36, ctx: 32, space: 32, "new-space": 32 };
    const tops = [];
    let y = 0;
    rows.forEach((r) => { tops.push(y); y += H[r.kind] ?? 32; });
    const total = y;
    const height = Math.min(320, this.listHeight ?? 320);
    const fixed = total > height;
    const maxScroll = Math.max(0, total - height);
    this.scroll = Math.max(0, Math.min(this.scroll, maxScroll));
    const si = rows.indexOf(sel);
    if (si >= 0) {
      if (tops[si] < this.scroll) this.scroll = tops[si];
      if (tops[si] + (H[sel.kind] ?? 32) > this.scroll + height) this.scroll = tops[si] + (H[sel.kind] ?? 32) - height;
    }
    const place = (el, i) =>
      fixed
        ? el.absolute().left(0).right(0).top(tops[i] - this.scroll).bottom(height - (tops[i] + (H[rows[i].kind] ?? 32) - this.scroll))
        : el;
    const visible = (i) => !fixed || (tops[i] + (H[rows[i].kind] ?? 32) > this.scroll && tops[i] < this.scroll + height);

    // The space's avatar, and its name with its machine, as session and space rows show them.
    const avatar = (w) =>
      h_flex().size(18).flex_none().rounded(5).bg(spaceColor(t, w)).items_center().justify_center().text_size(10.5).font_bold().text_color("#ffffff").child(spaceAvatar(w.name));
    const named = (w, here) =>
      h_flex().flex_1().min_w(0).gap(6).items_center().when(here, (d) => d.font_semibold())
        .child(div().flex_none().max_w(260).truncate().text_color(t.foreground).child(w.name))
        // Spaces of the same name on this Mac and another machine tell apart by it.
        .when(w.machine, (d) => d.child(div().flex_none().text_size(11).text_color(t.dim).child(w.machine)));

    const row = (r) => {
      if (r.kind === "head") {
        return h_flex()
          .px(10)
          .pt(10)
          .pb(3)
          .gap(8)
          .items_center()
          .text_size(11)
          .font_semibold()
          .text_color(t.dim)
          .child(r.title);
      }
      const on = r === sel;
      if (r.kind === "new" || r.kind === "new-space") {
        const label = r.kind === "new" ? "new tab" : r.machine ? `new space on ${r.machine}` : "new space";
        return h_flex()
          .id(r.kind === "new" ? "pk-new" : `pk-space-${r.machine ?? "here"}`)
          .mx(4)
          .when(r.kind === "new", (el) => el.mt(4))
          .px(10)
          .h(32)
          .items_center()
          .rounded(7)
          .gap(8)
          .text_color(t.muted)
          .cursor_pointer()
          .when(on, (el) => el.bg(t.hover))
          .hover((s) => s.bg(t.hover))
          .on_click(() => this.go(r))
          .child(div().w(12).child("+"))
          .child(label);
      }
      if (r.kind === "space") {
        // A space with no session: no status, tab or agents.
        return h_flex()
          .id(`pk-w-${r.w.id}`)
          .mx(4)
          .px(10)
          .h(32)
          .rounded(7)
          .gap(10)
          .items_center()
          .cursor_pointer()
          .when(on, (el) => el.bg(t.hover))
          .hover((s) => s.bg(t.hover))
          .on_click(() => this.go(r))
          .child(div().w(12).flex_none())
          .child(avatar(r.w))
          .child(named(r.w, r.w.active))
          .when(r.opened, (el) => el.child(div().text_size(11).text_color(t.dim).child(`opened ${this.ago(r.opened)}`)));
      }
      const who = [...new Set(r.mine.map((a) => a.program.name))].join(" · ");
      const here = r.w.active && r.ctx.active;
      return h_flex()
        .id(`pk-${r.ctx.id}`)
        .mx(4)
        .px(10)
        .h(32)
        .rounded(7)
        .gap(10)
        .items_center()
        .cursor_pointer()
        .when(on, (el) => el.bg(t.hover))
        .hover((s) => s.bg(t.hover))
        .on_click(() => this.go(r))
        .child(this.glyph(t, r.status))
        .child(avatar(r.w))
        .child(named(r.w, here).child(div().flex_1().truncate().text_color(t.muted).child(r.ctx.name)))
        // In Recent spaces: when you opened its space.
        .when(r.opened, (el) => el.child(div().text_size(11).text_color(t.dim).child(`opened ${this.ago(r.opened)}`)))
        .when(r.status === "blocked", (el) => el.child(div().text_size(11).text_color(t.blocked).child("needs you")))
        .when(r.status === "done", (el) => el.child(div().text_size(11).text_color(t.done).child("finished")))
        .child(div().text_size(11).text_color(t.dim).child(who + (r.team ? `  +${r.team}` : "")));
    };

    return v_flex()
      .id("picker")
      .track_focus(this.handle)
      .w_full()
      .min_h(0)
      .p(18)
      .gap(10)
      .bg(t.popover)
      .text_size(13)
      .on_key_down((e, cx) => {
        const k = e.key;
        if (k === "escape") return this.close();
        if (k === "down") this.sel = this.key(pickable[(this.at(pickable) + 1) % pickable.length]);
        else if (k === "up") this.sel = this.key(pickable[(this.at(pickable) + pickable.length - 1) % pickable.length]);
        else if (k === "d" && e.modifiers.control) {
          const r = pickable[this.at(pickable)];
          if (r?.kind === "ctx") {
            this.close();
            run("tab.close", { id: r.ctx.id });
          }
        } else return;
        cx.stop_propagation();
        cx.notify();
      })
      .child(h_flex().items_center().child(div().flex_1().text_size(15).font_semibold().text_color(t.foreground).child("Go to…")).child(div().id("picker-esc").px(6).py(2).rounded(5).text_size(11).text_color(t.dim).cursor_pointer().hover((s) => s.bg(t.hover).text_color(t.foreground)).on_click(() => this.close()).child("Esc")))
      .child(
        h_flex().h(36).flex_none().px(10).gap(8).items_center().rounded(9).border_1().border_color(t.accent).bg(t.background)
          .child(svg("mods/workspace-chrome/search.svg").size(15).text_color(t.dim))
          .child(Input.new(this.input).flex_1().h_full().text_size(12.8).text_color(t.foreground)),
      )
      .child(
        v_flex()
          .id("pk-list")
          .on_size_change((size, cx) => {
            this.listHeight = size.height / settings().zoom;
            cx.notify();
          })
          .h(Math.min(320, total))
          .min_h(0)
          .mb(6)
          .when(fixed, (el) =>
            el.overflow_hidden().on_scroll_wheel((e, cx) => {
              this.scroll = Math.max(0, Math.min(this.scroll - e.delta.y, maxScroll));
              // The selection follows the wheel, so the next frame doesn't scroll back to it.
              let i = this.at(pickable);
              while (i < pickable.length - 1 && tops[rows.indexOf(pickable[i])] < this.scroll) i++;
              while (i > 0 && tops[rows.indexOf(pickable[i])] + (H[pickable[i].kind] ?? 32) > this.scroll + height) i--;
              this.sel = this.key(pickable[i]);
              cx.notify();
            }))
          .children(rows.map((r, i) => (visible(i) ? place(row(r), i) : null)).filter(Boolean)),
      );
  }
}
