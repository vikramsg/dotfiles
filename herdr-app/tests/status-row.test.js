// usage-limits' step: what status-row.jq makes of main-modded's status bar.

import { test } from "node:test";
import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { fileURLToPath } from "node:url";

const SCRIPT = fileURLToPath(new URL("../status-row.jq", import.meta.url));

// The status bar `layout` has after the step, or the step's exit status when it fails.
function step(bar) {
  const layout = { id: "root", type: "row", children: [{ id: "work", type: "column", children: [{ id: "tabs", type: "block", content: { mod: "tabs" } }, bar] }] };
  const r = spawnSync("jq", ["-f", SCRIPT], { input: JSON.stringify(layout), encoding: "utf8" });
  if (r.status !== 0) return { status: r.status };
  return JSON.parse(r.stdout).children[0].children[1];
}

const status = { id: "status", type: "block", size: { weight: 1.2 }, content: { mod: "status-side", props: { side: "left" } } };
const usage = { id: "usage-limits", type: "block", size: { weight: 1 }, min: 150, content: { mod: "usage-limits" } };
const oldHint = { id: "status-hint", type: "block", size: { weight: 1 }, content: { mod: "status-side", props: { side: "right" } } };
const arrows = { id: "back-forward", type: "block", size: { px: 76 }, content: { mod: "back-and-forward" } };
const row = (children) => ({ id: "status-row", type: "row", size: { px: 28 }, resizable: false, children });

const thirds = (bar) => bar.children.map((c) => c.size);
const right = (bar) => bar.children[2];

test("the three-block bar keeps its blocks and moves the hint and arrows into a right third with the date", () => {
  const bar = step(row([status, usage, oldHint, arrows]));
  assert.deepEqual(bar.children.slice(0, 2), [status, usage]);
  assert.deepEqual(right(bar).children.map((c) => c.id), ["date-time", "status-hint", "back-forward"]);
  assert.equal(right(bar).resizable, false);
  assert.deepEqual(right(bar).size, { weight: 1 });
  const [date, hint, back] = right(bar).children;
  assert.deepEqual(date.size, { weight: 1 });
  assert.deepEqual(hint.content, oldHint.content);
  assert.ok(hint.size.px > 0 && hint.size.weight === undefined);
  assert.deepEqual(back, arrows);
});

test("the three-block bar without the arrows gets a right third without them", () => {
  const bar = step(row([status, usage, oldHint]));
  assert.deepEqual(right(bar).children.map((c) => c.id), ["date-time", "status-hint"]);
});

test("the bar the step makes stays as it is, with or without the arrows", () => {
  const made = step(row([status, usage, oldHint]));
  assert.deepEqual(step(made), made);
  const withArrows = { ...made, children: [...made.children.slice(0, 2), { ...right(made), children: [...right(made).children, arrows] }] };
  assert.deepEqual(step(withArrows), withArrows);
  const resized = { ...made, children: [made.children[0], made.children[1], { ...right(made), children: right(made).children.map((c) => (c.id === "status-hint" ? { ...c, size: { px: 140 } } : c)) }] };
  assert.deepEqual(step(resized), resized);
});

test("Herdr's one-block status bar becomes equal thirds with the date beside the hint", () => {
  const bar = step({ id: "status", type: "block", size: { px: 28 }, content: { mod: "workspace-status" } });
  assert.deepEqual(thirds(bar), [{ weight: 1 }, { weight: 1 }, { weight: 1 }]);
  assert.deepEqual(right(bar).children.map((c) => c.content.mod), ["date-time", "status-side"]);
});

test("a bar the installers didn't make fails", () => {
  assert.notEqual(step(row([status, { id: "clock", type: "block", content: { mod: "clock" } }])).status, 0);
});
