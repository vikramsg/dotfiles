// How the Changes panel takes the keyboard (placement.js PANEL.focusSelf), as
// patches/gitview-focus-from-block.patch changes it, on upstream's stub host: the commands it
// runs for where the keyboard is. `just --justfile herdr-app/justfile test-gitview` sets
// GITVIEW, the patched source checkout.

import { test } from "node:test";
import assert from "node:assert/strict";

const src = process.env.GITVIEW;
const { world, reset } = await import(`${src}/herdr-app/test/stub.mjs`);
const { listPlacement } = await import(`${src}/herdr-app/mods/gitview/placement.js`);

const takeKeyboard = () => listPlacement().focusSelf({ tab: () => "t1", viaApp: true }, { spawn: () => {} });
const RIGHT = ["pane.go", { direction: "right" }];
const nvim = { pane: "p0", tab: "t1", terminal: null, mod: "herdr-nvim", focused: false };
const shell = { pane: "p1", tab: "t1", terminal: "a1", focused: false };
const diff = { pane: "p2", tab: "t1", terminal: null, mod: "gitview-diff", focused: false };
const block = { space: "spA", tab: "t1", pane: null, terminal: "t9" };

test("a layout block has the keyboard: the tab's first pane takes it, then right", () => {
  reset({ panes: [{ ...shell, pane: "other", tab: "t2" }, shell, nvim], focused: block });
  takeKeyboard();
  assert.deepEqual(world.runs, [["pane.focus", { pane: "p1" }], RIGHT]);
});

test("a layout block has the keyboard in a tab of mod panes only: the first mod pane takes it", () => {
  reset({ panes: [nvim], focused: block });
  takeKeyboard();
  assert.deepEqual(world.runs, [["pane.focus", { pane: "p0" }], RIGHT]);
});

test("a layout block has the keyboard and the tab has a diff pane: the diff pane takes it", () => {
  reset({ panes: [shell, diff], focused: block });
  takeKeyboard();
  assert.deepEqual(world.runs, [["pane.focus", { pane: "p2" }], RIGHT]);
});

test("a pane has the keyboard and the tab has no diff pane: right from there", () => {
  reset({ panes: [{ ...shell, focused: true }], focused: { ...block, pane: "p1", terminal: "a1" } });
  takeKeyboard();
  assert.deepEqual(world.runs, [RIGHT]);
});
