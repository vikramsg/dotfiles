// zone-nav's commands, which zone has the keyboard, and where each move goes (zones.js).

import { test } from "node:test";
import assert from "node:assert/strict";
import { parseCommand, plan, zoneOf } from "../mods/zone-nav/zones.js";

test("go takes a direction and, from a panel mod's keys, the panel tab", () => {
  assert.deepEqual(parseCommand("go:left"), { verb: "go", direction: "left", claim: null });
  assert.deepEqual(parseCommand("go:up:files"), { verb: "go", direction: "up", claim: "files" });
  assert.deepEqual(parseCommand("go:right:changes"), { verb: "go", direction: "right", claim: "changes" });
  assert.deepEqual(parseCommand("find-file"), { verb: "find-file" });
  assert.deepEqual(parseCommand("close"), { verb: "close" });
});

test("unknown verbs, directions and panel tabs are refused", () => {
  for (const raw of ["go:back", "go:left:search", "go:left:files:x", "go", "find-file:x", "close:pane", "jump:left"]) {
    assert.throws(() => parseCommand(raw), Error, raw);
  }
});

const pane = { pane: "p1", terminal: "t1" };
const sidebar = { pane: null, terminal: "t9" };
const filesShown = { shown: true, active: "files" };

test("a key from a panel mod counts as the panel's only while that tab of the panel shows", () => {
  assert.equal(zoneOf({ claim: "files", panel: filesShown, sidebarTerminal: null, focused: pane }), "panel");
  assert.equal(zoneOf({ claim: "changes", panel: { shown: true, active: "changes" }, sidebarTerminal: null, focused: pane }), "panel");
  assert.equal(zoneOf({ claim: "files", panel: { shown: false, active: "files" }, sidebarTerminal: null, focused: pane }), "panes");
  assert.equal(zoneOf({ claim: "changes", panel: filesShown, sidebarTerminal: null, focused: pane }), "panes");
});

test("gitview's own pane (Cmd+G's tab) is a pane, also while the Changes panel shows", () => {
  const changes = { shown: true, active: "changes" };
  assert.equal(zoneOf({ claim: "changes", panel: changes, sidebarTerminal: null, focused: pane, paneMod: "gitview" }), "panes");
});

test("without a claim, the sidebar's terminal is the sidebar and a focused pane the panes", () => {
  assert.equal(zoneOf({ claim: null, panel: filesShown, sidebarTerminal: "t9", focused: sidebar }), "sidebar");
  assert.equal(zoneOf({ claim: null, panel: filesShown, sidebarTerminal: "t9", focused: pane }), "panes");
});

test("another terminal without a pane, or no focus, is no zone", () => {
  assert.equal(zoneOf({ claim: null, panel: filesShown, sidebarTerminal: "t9", focused: { pane: null, terminal: "t4" } }), null);
  assert.equal(zoneOf({ claim: null, panel: filesShown, sidebarTerminal: null, focused: null }), null);
});

test("within the panes, and right without a sidebar, Herdr's pane.go moves", () => {
  for (const direction of ["left", "up", "down"]) assert.deepEqual(plan({ from: "panes", direction, sidebar: true, panel: "files" }), { kind: "native" });
  assert.deepEqual(plan({ from: "panes", direction: "right", sidebar: false, panel: "files" }), { kind: "native" });
});

test("right from the panes probes for a pane, with the panel out of reach while it shows", () => {
  assert.deepEqual(plan({ from: "panes", direction: "right", sidebar: true, panel: "changes" }), { kind: "probe", hidePanel: true });
  assert.deepEqual(plan({ from: "panes", direction: "right", sidebar: true, panel: null }), { kind: "probe", hidePanel: false });
});

test("the sidebar goes left to the panes and right to the mod the panel shows", () => {
  assert.deepEqual(plan({ from: "sidebar", direction: "left", sidebar: true, panel: "files" }), { kind: "pane" });
  assert.deepEqual(plan({ from: "sidebar", direction: "right", sidebar: true, panel: "files" }), { kind: "panel", mod: "file-tree" });
  assert.deepEqual(plan({ from: "sidebar", direction: "right", sidebar: true, panel: "changes" }), { kind: "panel", mod: "gitview" });
});

test("the sidebar goes nowhere right of a hidden or unknown panel tab, or up and down", () => {
  assert.deepEqual(plan({ from: "sidebar", direction: "right", sidebar: true, panel: null }), { kind: "none" });
  assert.deepEqual(plan({ from: "sidebar", direction: "right", sidebar: true, panel: "search" }), { kind: "none" });
  assert.deepEqual(plan({ from: "sidebar", direction: "up", sidebar: true, panel: "files" }), { kind: "none" });
});

test("the panel goes left to the sidebar when it shows, else to the panes, and nowhere else", () => {
  assert.deepEqual(plan({ from: "panel", direction: "left", sidebar: true, panel: "files" }), { kind: "sidebar" });
  assert.deepEqual(plan({ from: "panel", direction: "left", sidebar: false, panel: "files" }), { kind: "pane" });
  for (const direction of ["right", "up", "down"]) assert.deepEqual(plan({ from: "panel", direction, sidebar: true, panel: "files" }), { kind: "none" });
});
