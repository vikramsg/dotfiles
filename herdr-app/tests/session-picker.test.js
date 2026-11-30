// session-picker's list: which tabs it shows and in what order, from fake spaces and agents.

import { test } from "node:test";
import assert from "node:assert/strict";
import { sessionGroups } from "../mods/session-picker/sessions.js";

// One space per entry, each tab holding the agents given as [app, status, seq].
function host(layout, terminals = []) {
  const spaces = Object.entries(layout).map(([name, tabs]) => ({
    id: name,
    name,
    tabs: Object.keys(tabs).map((tab) => ({ id: `${name}/${tab}`, name: tab })),
  }));
  const agents = Object.entries(layout).flatMap(([name, tabs]) =>
    Object.entries(tabs).flatMap(([tab, list]) =>
      list.map(([app, status, seq], i) => ({ address: `${name}/${tab}/${i}`, tab: `${name}/${tab}`, app, status, seq, program: { name: app } })),
    ),
  );
  return { spaces: () => spaces, agents: () => agents, terminals: () => terminals };
}

const listed = (groups) => groups.map((g) => [g.title, g.sessions.map((s) => `${s.w.name} ${s.ctx.name}`)]);

test("working sessions come first, then blocked, then finished and idle ones, newest first", () => {
  const groups = sessionGroups(host({
    alpha: { 1: [["opencode", "idle", 1]] },
    beta: { 1: [["opencode", "working", 2]] },
    gamma: { 1: [["opencode", "blocked", 3]] },
    delta: { 1: [["opencode", "idle", 7]] },
    epsilon: { 1: [["opencode", "done", 4]] },
    zeta: { 1: [["opencode", "working", 6]] },
  }));
  assert.deepEqual(listed(groups), [
    ["Active", ["zeta 1", "beta 1"]],
    ["Needs you", ["gamma 1"]],
    ["Recent", ["epsilon 1", "delta 1", "alpha 1"]],
  ]);
});

test("Ziggity is no agent: its tabs are left out and it never makes a tab active", () => {
  const groups = sessionGroups(host({
    zig: { 1: [["ziggity", "working", 9]] },
    mixed: { 1: [["opencode", "idle", 1], ["ziggity", "working", 8]], Ziggity: [["ziggity", "working", 7]] },
    shell: { 1: [] },
  }));
  assert.deepEqual(listed(groups), [["Recent", ["mixed 1"]]]);
  assert.deepEqual(groups[0].sessions[0].mine.map((a) => a.app), ["opencode"]);
});

test("a tab takes the status of its most pressing agent and counts their live sub-agents", () => {
  const groups = sessionGroups(host(
    { mixed: { 1: [["opencode", "blocked", 1], ["opencode", "working", 2]] } },
    [
      { address: "child", parent: "mixed/1/0", state: "live" },
      { address: "grandchild", parent: "child", state: "live" },
      { address: "gone", parent: "mixed/1/1", state: "finished" },
    ],
  ));
  assert.deepEqual(listed(groups), [["Active", ["mixed 1"]]]);
  assert.equal(groups[0].sessions[0].team, 2);
});
