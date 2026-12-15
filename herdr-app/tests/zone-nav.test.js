// zone-nav's commands, which zone has the keyboard, and where each move goes (zones.js).

import { test } from "node:test";
import assert from "node:assert/strict";
import { afterPanel, parseCommand, plan, resizeStep, zoneOf } from "../mods/zone-nav/zones.js";

test("go takes a direction and, from a panel mod's keys, :panel", () => {
  assert.deepEqual(parseCommand("go:left"), { verb: "go", direction: "left", fromPanel: false });
  assert.deepEqual(parseCommand("go:up:panel"), { verb: "go", direction: "up", fromPanel: true });
  assert.deepEqual(parseCommand("resize:right:panel"), { verb: "resize", direction: "right", fromPanel: true });
  assert.deepEqual(parseCommand("find-file"), { verb: "find-file" });
  assert.deepEqual(parseCommand("close"), { verb: "close", fromPanel: false });
  assert.deepEqual(parseCommand("close:panel"), { verb: "close", fromPanel: true });
});

test("unknown verbs, directions and claims are refused", () => {
  for (const raw of ["go:back", "go:left:files", "go:left:panel:x", "go", "resize", "resize:left:pane", "find-file:x", "close:pane", "close:panel:x", "jump:left"]) {
    assert.throws(() => parseCommand(raw), Error, raw);
  }
});

const pane = { pane: "p1", terminal: "t1" };
const sidebar = { pane: null, terminal: "t9" };
const files = { mod: "file-tree" };
const hidden = { mod: null };

test("a key from a panel mod counts as the panel's only while the panel shows", () => {
  assert.equal(zoneOf({ fromPanel: true, panel: files, sidebarTerminal: null, focused: pane }), "panel");
  assert.equal(zoneOf({ fromPanel: true, panel: hidden, sidebarTerminal: null, focused: pane }), "panes");
});

test("without a claim, the sidebar's terminal is the sidebar and a focused pane the panes", () => {
  assert.equal(zoneOf({ fromPanel: false, panel: files, sidebarTerminal: "t9", focused: sidebar }), "sidebar");
  assert.equal(zoneOf({ fromPanel: false, panel: files, sidebarTerminal: "t9", focused: pane }), "panes");
});

test("another terminal without a pane, or no focus, is no zone", () => {
  assert.equal(zoneOf({ fromPanel: false, panel: files, sidebarTerminal: "t9", focused: { pane: null, terminal: "t4" } }), null);
  assert.equal(zoneOf({ fromPanel: false, panel: files, sidebarTerminal: null, focused: null }), null);
});

test("within the panes, and right without a sidebar, Herdr's pane.go moves", () => {
  for (const direction of ["left", "up", "down"]) assert.deepEqual(plan({ from: "panes", direction, sidebar: true, panel: files }), { kind: "native" });
  assert.deepEqual(plan({ from: "panes", direction: "right", sidebar: false, panel: files }), { kind: "native" });
});

test("right from the panes probes for a pane, with the panel out of reach while it shows", () => {
  assert.deepEqual(plan({ from: "panes", direction: "right", sidebar: true, panel: { mod: "git-changes" } }), { kind: "probe", hidePanel: true });
  assert.deepEqual(plan({ from: "panes", direction: "right", sidebar: true, panel: hidden }), { kind: "probe", hidePanel: false });
});

test("the sidebar goes left to the panes and right to the mod the panel shows", () => {
  assert.deepEqual(plan({ from: "sidebar", direction: "left", sidebar: true, panel: files }), { kind: "pane" });
  assert.deepEqual(plan({ from: "sidebar", direction: "right", sidebar: true, panel: files }), { kind: "panel", mod: "file-tree" });
  assert.deepEqual(plan({ from: "sidebar", direction: "right", sidebar: true, panel: { mod: "git-changes" } }), { kind: "panel", mod: "git-changes" });
});

test("the sidebar goes nowhere right of a hidden panel, or up and down", () => {
  assert.deepEqual(plan({ from: "sidebar", direction: "right", sidebar: true, panel: hidden }), { kind: "none" });
  assert.deepEqual(plan({ from: "sidebar", direction: "up", sidebar: true, panel: files }), { kind: "none" });
});

test("the panel goes left to the sidebar when it shows, else to the panes, and nowhere else", () => {
  assert.deepEqual(plan({ from: "panel", direction: "left", sidebar: true, panel: files }), { kind: "sidebar" });
  assert.deepEqual(plan({ from: "panel", direction: "left", sidebar: false, panel: files }), { kind: "pane" });
  for (const direction of ["right", "up", "down"]) assert.deepEqual(plan({ from: "panel", direction, sidebar: true, panel: files }), { kind: "none" });
});

// main-copy's work-body at a 1280 px window with no Spaces sidebar: 880 px for the panes and the
// sidebar once the panel's 368 px, two 8 px gaps and 8 px padding each side are taken.
const body = (panel = { px: 368, min: 280, max: 900 }, width = 1280) => ({
  width, padding: 8, gap: 8, main: { id: "main", weight: 1 }, sidebar: { weight: 0.6667, min: 320, max: null }, panel,
});
const sidebarPx = (step, total) => {
  const [main, sidebar] = step.sizes.map((s) => s.size.weight);
  return (total * sidebar) / (main + sidebar);
};

test("the panes resize with Herdr's pane.resize", () => {
  assert.deepEqual(resizeStep({ zone: "panes", direction: "left", body: body() }), { kind: "pane" });
});

test("the sidebar's left border moves: Left widens it and Right narrows it by 40 px, the panel kept", () => {
  for (const panel of [{ px: 368, min: 280, max: 900 }, null]) {
    const total = panel ? 1600 - 16 - 16 - 368 : 1600 - 16 - 8;
    const now = (total * 0.6667) / 1.6667;
    const wider = resizeStep({ zone: "sidebar", direction: "left", body: body(panel, 1600) });
    const narrower = resizeStep({ zone: "sidebar", direction: "right", body: body(panel, 1600) });
    assert.ok(Math.abs(sidebarPx(wider, total) - (now + 40)) < 0.01);
    assert.ok(Math.abs(sidebarPx(narrower, total) - (now - 40)) < 0.01);
    assert.deepEqual(wider.sizes.map((s) => s.id), ["main", "app-sidebar"]);
    // Both weights rescale within their sum, as a drag does.
    assert.ok(Math.abs(wider.sizes[0].size.weight + wider.sizes[1].size.weight - 1.6667) < 1e-9);
  }
});

test("the sidebar stops at its min and the panes at the drag floor", () => {
  const atMin = { ...body(), sidebar: { weight: 320 / 560, min: 320, max: null } };
  assert.deepEqual(resizeStep({ zone: "sidebar", direction: "right", body: atMin }), { kind: "none" });
  const wide = { ...body(), sidebar: { weight: 100, min: 320, max: null } };
  const step = resizeStep({ zone: "sidebar", direction: "left", body: wide });
  assert.ok(Math.abs(sidebarPx(step, 880) - (880 - 24)) < 0.01);
});

test("the panel's left border moves within its min and max; up and down move nothing", () => {
  assert.deepEqual(resizeStep({ zone: "panel", direction: "left", body: body() }), { kind: "layout", sizes: [{ id: "panel", size: { px: 408 } }] });
  assert.deepEqual(resizeStep({ zone: "panel", direction: "right", body: body({ px: 300, min: 280, max: 900 }) }), { kind: "layout", sizes: [{ id: "panel", size: { px: 280 } }] });
  assert.deepEqual(resizeStep({ zone: "panel", direction: "left", body: body({ px: 900, min: 280, max: 900 }) }), { kind: "none" });
  for (const zone of ["panel", "sidebar"]) assert.deepEqual(resizeStep({ zone, direction: "up", body: body() }), { kind: "none" });
});

test("Cmd+W in the panel gives the keyboard to the sidebar unless the sidebar shows a preview that goes with the panel", () => {
  assert.deepEqual(afterPanel({ focused: sidebar, sidebarTerminal: "t9", preview: false }), { kind: "sidebar" });
  assert.deepEqual(afterPanel({ focused: sidebar, sidebarTerminal: "t9", preview: true }), { kind: "pane" });
  assert.deepEqual(afterPanel({ focused: pane, sidebarTerminal: "t9", preview: false }), { kind: "pane" });
});
