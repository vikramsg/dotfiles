// Which rows and columns of a machine's layout document to equalize after panes were added
// or removed, and the document with them equalized. No herdr or gpui-kit imports: main.js
// reads and writes the document and calls these.
//
// The document is the app's `herdr-app` doc on one machine's core: `spaces[].tabs[].root`
// is a pane (`type: "block"`, its `id` the pane id) or a `row`/`column` with `children`,
// each with an optional `size: {weight}` (absent: 1). Herdr's own format, not a public API.

// Herdr stores weights as f32, so a sum of halves can come back a little off.
const EPSILON = 1e-6;

const isContainer = (node) => node?.type === "row" || node?.type === "column";

// shape: { parents: Map<pane id, container id | null (a tab's root)>,
//          counts: Map<container id, number of children> }
export function shapeOf(doc) {
  const parents = new Map();
  const counts = new Map();
  const walk = (node, parent) => {
    if (isContainer(node)) {
      counts.set(node.id, node.children.length);
      for (const child of node.children) walk(child, node.id);
    } else if (node?.type === "block") {
      parents.set(node.id, parent);
    }
  };
  for (const space of doc?.spaces ?? []) for (const tab of space.tabs ?? []) walk(tab.root, null);
  return { parents, counts };
}

// The containers whose children to equalize: the parent of each pane added since `before`
// (in `after`) and of each pane removed (in `before`), if it still has two or more
// children. Their number may be unchanged: a split and a close in one row between two
// syncs leave it uneven. A container new since `before` with two children is left alone:
// Herdr splits a new container evenly, and a mod may resize it right after (worktree-new's
// 70/30), which an equalize that reads the document late would undo. With three or more
// children, it took several splits before a sync and is equalized. Ancestors are never
// candidates, so a split or close leaves their ratios as they are.
export function affected(before, after) {
  const touched = new Set();
  for (const [pane, parent] of after.parents) if (!before.parents.has(pane) && parent !== null) touched.add(parent);
  for (const [pane, parent] of before.parents) if (!after.parents.has(pane) && parent !== null) touched.add(parent);
  const ids = new Set();
  for (const id of touched) {
    const now = after.counts.get(id);
    if (now === undefined || now < 2) continue;
    if (before.counts.has(id) || now >= 3) ids.add(id);
  }
  return ids;
}

const weight = (node) => node.size?.weight ?? 1;
const even = (children) => children.every((child) => Math.abs(weight(child) - weight(children[0])) < EPSILON);

// The document with each container in `ids` holding its children at equal weight, or
// null when every one of them already does. The input is not changed.
export function equalized(doc, ids) {
  let changed = false;
  const walk = (node) => {
    if (!isContainer(node)) return node;
    let children = node.children.map(walk);
    if (ids.has(node.id) && !even(children)) {
      children = children.map((child) => ({ ...child, size: { ...child.size, weight: 1 } }));
      changed = true;
    }
    return children.every((child, i) => child === node.children[i]) ? node : { ...node, children };
  };
  const spaces = (doc.spaces ?? []).map((space) => ({ ...space, tabs: (space.tabs ?? []).map((tab) => ({ ...tab, root: walk(tab.root) })) }));
  return changed ? { ...doc, spaces } : null;
}

// One sync: the document to write (null: nothing to change) and the shape to keep.
export function plan(before, doc) {
  const shape = shapeOf(doc);
  return { doc: equalized(doc, affected(before, shape)), shape };
}

const paneSet = (ids) => [...ids].sort().join(" ");

// The panes of each machine, as one comparable string, from panes(): `vm-us/p1` is pane p1
// on vm-us, a bare `p1` is on this computer (null).
export function paneSets(panes) {
  const byMachine = new Map();
  for (const { pane } of panes) {
    const slash = pane.indexOf("/");
    const machine = slash === -1 ? null : pane.slice(0, slash);
    byMachine.set(machine, [...(byMachine.get(machine) ?? []), pane]);
  }
  return new Map([...byMachine].map(([machine, ids]) => [machine, paneSet(ids)]));
}

// The panes in a shape of machine's document, in paneSets' form: a remote document's ids
// have no machine prefix, panes() gives them one.
export function shapePanes(shape, machine) {
  return paneSet([...shape.parents.keys()].map((id) => (machine === null ? id : `${machine}/${id}`)));
}
