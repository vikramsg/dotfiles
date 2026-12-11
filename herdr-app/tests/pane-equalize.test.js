// pane-equalize's decisions (equalize.js): which rows and columns to equalize after panes
// were added or removed, and the layout document it writes. Docs are shaped as Herdr's.

import { test } from "node:test";
import assert from "node:assert/strict";
import { affected, equalized, paneSets, plan, shapeOf, shapePanes } from "../mods/pane-equalize/equalize.js";

const pane = (id, weight) => ({ id, type: "block", content: { terminal: `t-${id}` }, ...(weight === undefined ? {} : { size: { weight } }) });
const row = (id, children, weight) => ({ id, type: "row", children, ...(weight === undefined ? {} : { size: { weight } }) });
const column = (id, children, weight) => ({ id, type: "column", children, ...(weight === undefined ? {} : { size: { weight } }) });
const doc = (...roots) => ({ theme: "kept", spaces: [{ id: "sp1", tabs: roots.map((root, i) => ({ id: `tb${i}`, root })) }] });
const weights = (node) => node.children.map((child) => child.size?.weight ?? 1);
const step = (before, after) => plan(shapeOf(before), after);

test("a split in a row of two equalizes that row and leaves the rest of the document alone", () => {
  const other = column("c9", [pane("x"), pane("y")], 1);
  const before = doc(row("r1", [pane("a", 0.5), pane("b", 0.5)]), other);
  const after = doc(row("r1", [pane("a", 0.25), pane("n", 0.25), pane("b", 0.5)]), other);

  const { doc: written } = step(before, after);

  assert.deepEqual(weights(written.spaces[0].tabs[0].root), [1, 1, 1]);
  assert.deepEqual(written.spaces[0].tabs[1], after.spaces[0].tabs[1]);
  assert.equal(written.theme, "kept");
});

test("a split across the direction makes an even container and changes nothing", () => {
  const before = doc(row("r1", [pane("a", 0.7), pane("b", 0.3)]));
  const after = doc(row("r1", [column("c1", [pane("a"), pane("n")], 0.7), pane("b", 0.3)]));

  const { doc: written, shape } = step(before, after);

  assert.equal(written, null);
  assert.equal(shape.counts.get("c1"), 2);
});

test("worktree-new's 70/30 column keeps its ratio through a split and a close in its top row", () => {
  const start = doc(column("tb0", [row("r1", [pane("oc", 0.5), pane("x", 0.5)], 0.7), pane("sh", 0.3)]));
  const split = doc(column("tb0", [row("r1", [pane("oc", 0.25), pane("n", 0.25), pane("x", 0.5)], 0.7), pane("sh", 0.3)]));

  const afterSplit = step(start, split);
  assert.deepEqual(weights(afterSplit.doc.spaces[0].tabs[0].root), [0.7, 0.3]);
  assert.deepEqual(weights(afterSplit.doc.spaces[0].tabs[0].root.children[0]), [1, 1, 1]);

  const closed = doc(column("tb0", [row("r1", [pane("oc", 2), pane("x", 1)], 0.7), pane("sh", 0.3)]));
  const afterClose = plan(afterSplit.shape, closed);
  assert.deepEqual(weights(afterClose.doc.spaces[0].tabs[0].root), [0.7, 0.3]);
  assert.deepEqual(weights(afterClose.doc.spaces[0].tabs[0].root.children[0]), [1, 1]);
});

test("a close in a row of three equalizes the two left", () => {
  const before = doc(row("r1", [pane("a"), pane("b"), pane("c")]));
  // Herdr gives the closed pane's weight to the one before it.
  const after = doc(row("r1", [pane("a", 2), pane("c", 1)]));

  assert.deepEqual(weights(step(before, after).doc.spaces[0].tabs[0].root), [1, 1]);
});

test("a split and a close in one row between two syncs still equalize it", () => {
  const before = doc(row("r1", [pane("a", 0.5), pane("b", 0.5)]));
  // a split (a and n at 0.25), then b closed, its weight going to n.
  const after = doc(row("r1", [pane("a", 0.25), pane("n", 0.75)]));

  assert.deepEqual(weights(step(before, after).doc.spaces[0].tabs[0].root), [1, 1]);
});

test("a close that collapses a container changes nothing, and its parent keeps its ratio", () => {
  const before = doc(row("r1", [pane("a", 0.6), column("c1", [pane("b"), pane("c")], 0.4)]));
  // The column's last pane takes the column's place and size.
  const after = doc(row("r1", [pane("a", 0.6), pane("b", 0.4)]));

  assert.equal(step(before, after).doc, null);
});

test("a container whose children are already equal needs no write", () => {
  const before = doc(row("r1", [pane("a"), pane("b")]));
  assert.equal(step(before, doc(row("r1", [pane("a", 0.5), pane("n", 0.5), pane("b", 0.5)]))).doc, null);
  assert.equal(step(before, doc(row("r1", [pane("a"), pane("n"), pane("b")]))).doc, null);
});

test("weights within 1e-6 of each other count as equal", () => {
  const before = doc(row("r1", [pane("a"), pane("b")]));
  const after = doc(row("r1", [pane("a", 0.333333333), pane("n", 0.3333333343), pane("b", 0.3333333)]));

  assert.equal(step(before, after).doc, null);
});

test("a pane moved between containers, with none added or removed, changes nothing", () => {
  const before = doc(row("r1", [pane("a"), pane("b"), pane("c")], 0.5), row("r2", [pane("d"), pane("e")]));
  const after = doc(row("r1", [pane("a", 1), pane("b", 3)], 0.5), row("r2", [pane("d"), pane("c"), pane("e", 2)]));

  assert.equal(step(before, after).doc, null);
});

test("the first read of a machine is only its baseline: uneven ratios stay", () => {
  const first = doc(row("r1", [pane("a", 0.2), pane("b", 0.8)]), column("c1", [pane("c", 0.1), pane("d", 0.6), pane("e", 0.3)]));

  assert.equal(plan(shapeOf(first), first).doc, null);
});

test("a new container is equalized only once it has three or more children", () => {
  const before = doc(pane("a"));
  const two = doc(row("tb0", [pane("a", 0.7), pane("n", 0.3)]));
  const three = doc(row("tb0", [pane("a", 0.5), pane("n", 0.25), pane("m", 0.25)]));

  assert.equal(step(before, two).doc, null);
  assert.deepEqual(weights(step(before, three).doc.spaces[0].tabs[0].root), [1, 1, 1]);
});

test("affected names only the parents of added and removed panes", () => {
  const before = shapeOf(doc(row("r1", [pane("a"), column("c1", [pane("b"), pane("c")])])));
  const after = shapeOf(doc(row("r1", [pane("a"), column("c1", [pane("b"), pane("c"), pane("n")])])));

  assert.deepEqual([...affected(before, after)], ["c1"]);
});

test("equalized keeps a child's other size keys and does not change its input", () => {
  const input = doc(row("r1", [pane("a", 2), { ...pane("b"), size: { weight: 1, min: 10 } }]));
  const copy = structuredClone(input);

  const written = equalized(input, new Set(["r1"]));

  assert.deepEqual(input, copy);
  assert.deepEqual(written.spaces[0].tabs[0].root.children[1].size, { weight: 1, min: 10 });
});

test("paneSets groups panes by machine, whatever their order", () => {
  const a = paneSets([{ pane: "vm-us/p2" }, { pane: "p1" }, { pane: "vm-us/p1" }]);
  const b = paneSets([{ pane: "vm-us/p1" }, { pane: "vm-us/p2" }, { pane: "p1" }]);

  assert.deepEqual(a, b);
  assert.deepEqual([...a.keys()].sort(), [null, "vm-us"].sort());
  assert.notEqual(a.get("vm-us"), paneSets([{ pane: "vm-us/p1" }]).get("vm-us"));
});

test("a document's panes compare equal to panes()' for its machine, and differ while a close is unsaved", () => {
  const remote = shapeOf(doc(row("r1", [pane("p2"), pane("p1")])));
  const local = shapeOf(doc(pane("p1")));
  const shown = paneSets([{ pane: "vm-us/p1" }, { pane: "p1" }, { pane: "vm-us/p2" }]);

  assert.equal(shapePanes(remote, "vm-us"), shown.get("vm-us"));
  assert.equal(shapePanes(local, null), shown.get(null));
  assert.notEqual(shapePanes(remote, "vm-us"), paneSets([{ pane: "vm-us/p1" }]).get("vm-us"));
});
