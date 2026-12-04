// session-picker's list: which sessions it shows and in what order, from fake spaces,
// agents and space-history's record of when each space was opened.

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
      list.map(([app, status, seq], i) => ({ address: `${name}/${tab}/${i}`, space: name, tab: `${name}/${tab}`, app, status, seq, program: { name: app } })),
    ),
  );
  return { spaces: () => spaces, agents: () => agents, terminals: () => terminals };
}

const listed = ({ groups }) => groups.map((g) => [g.title, g.rows.map((r) => `${r.w.name} ${r.ctx.name}`)]);

test("working sessions come first, then blocked, then finished and idle ones, newest first", () => {
  const groups = sessionGroups(host({
    alpha: { 1: [["opencode", "idle", 1]] },
    beta: { 1: [["opencode", "working", 2]] },
    gamma: { 1: [["opencode", "blocked", 3]] },
    delta: { 1: [["opencode", "idle", 7]] },
    epsilon: { 1: [["opencode", "done", 4]] },
    zeta: { 1: [["opencode", "working", 6]] },
  }), { opened: {}, here: null, query: "" });
  assert.deepEqual(listed(groups), [
    ["Active", ["zeta 1", "beta 1"]],
    ["Needs you", ["gamma 1"]],
    ["Recent agents", ["epsilon 1", "delta 1", "alpha 1"]],
  ]);
});

test("recent spaces list the other sessions of the spaces you opened last, each session once", () => {
  const groups = sessionGroups(host({
    here: { 1: [["opencode", "idle", 9]] },
    busy: { 1: [["opencode", "working", 1]], 2: [["opencode", "idle", 6]] },
    shell: { 1: [] },
    older: { 1: [["opencode", "idle", 8]] },
    newer: { 1: [["opencode", "done", 2]], 2: [["opencode", "idle", 3]] },
    unopened: { 1: [["opencode", "idle", 5]] },
  }), { opened: { here: 500, busy: 400, shell: 300, older: 100, newer: 200, gone: 600 }, here: "here", query: "" });
  assert.deepEqual(listed(groups), [
    ["Active", ["busy 1"]],
    ["Recent spaces", ["busy 2", "newer 1", "newer 2", "older 1"]],
    ["Recent agents", ["here 1", "unopened 1"]],
  ]);
  assert.deepEqual(groups.groups[1].rows.map((r) => r.opened), [400, 200, 200, 100]);
  const tabs = groups.groups.flatMap((g) => g.rows.map((r) => r.ctx.id));
  assert.equal(new Set(tabs).size, tabs.length);
});

test("a session stays listed, once, as its agent finishes in a space you opened", () => {
  const options = { opened: { app: 100 }, here: null, query: "" };
  const tabs = (status) => listed(sessionGroups(host({ app: { 1: [["opencode", status, 1]] } }), options));
  assert.deepEqual(tabs("working"), [["Active", ["app 1"]]]);
  assert.deepEqual(tabs("done"), [["Recent spaces", ["app 1"]]]);
});

test("typing finds a session by its tab's name, also when its space's name matches", () => {
  const layout = {
    "fix-login": { "fix-login": [["opencode", "idle", 1]], 2: [["opencode", "idle", 2]] },
    busy: { 1: [["opencode", "working", 3]], "fix-login-ui": [["opencode", "done", 4]] },
    other: { 1: [["opencode", "idle", 5]] },
  };
  const groups = sessionGroups(host(layout), { opened: { "fix-login": 200, busy: 100 }, here: null, query: "FIX-LOGIN" });
  assert.deepEqual(listed(groups), [
    ["Recent spaces", ["fix-login 2", "fix-login fix-login", "busy fix-login-ui"]],
  ]);
});

test("the five recent spaces don't change with what their sessions do or with the query", () => {
  const names = ["s1", "s2", "s3", "s4", "s5", "s6"];
  const layout = Object.fromEntries(names.map((n) => [n, { 1: [["opencode", n === "s1" ? "idle" : "working", 1]] }]));
  const opened = Object.fromEntries(names.map((n, i) => [n, i]));
  assert.deepEqual(listed(sessionGroups(host(layout), { opened, here: null, query: "" })), [
    ["Active", ["s2 1", "s3 1", "s4 1", "s5 1", "s6 1"]],
    ["Recent agents", ["s1 1"]],
  ]);
  assert.deepEqual(listed(sessionGroups(host(layout), { opened, here: null, query: "s1" })), [["Recent agents", ["s1 1"]]]);
});

test("only the five spaces opened last are recent spaces", () => {
  const names = ["s1", "s2", "s3", "s4", "s5", "s6"];
  const groups = sessionGroups(
    host(Object.fromEntries(names.map((n) => [n, { 1: [["opencode", "idle", 1]] }]))),
    { opened: Object.fromEntries(names.map((n, i) => [n, i])), here: null, query: "" },
  );
  assert.deepEqual(listed(groups), [
    ["Recent spaces", ["s6 1", "s5 1", "s4 1", "s3 1", "s2 1"]],
    ["Recent agents", ["s1 1"]],
  ]);
});

test("Ziggity is no agent: its tabs are left out and it never makes a tab active", () => {
  const groups = sessionGroups(host({
    zig: { 1: [["ziggity", "working", 9]] },
    mixed: { 1: [["opencode", "idle", 1], ["ziggity", "working", 8]], Ziggity: [["ziggity", "working", 7]] },
    shell: { 1: [] },
  }), { opened: {}, here: null, query: "" });
  assert.deepEqual(listed(groups), [["Recent agents", ["mixed 1"]]]);
  assert.deepEqual(groups.groups[0].rows[0].mine.map((a) => a.app), ["opencode"]);
});

test("a tab takes the status of its most pressing agent and counts their live sub-agents", () => {
  const groups = sessionGroups(host(
    { mixed: { 1: [["opencode", "blocked", 1], ["opencode", "working", 2]] } },
    [
      { address: "child", parent: "mixed/1/0", state: "live" },
      { address: "grandchild", parent: "child", state: "live" },
      { address: "gone", parent: "mixed/1/1", state: "finished" },
    ],
  ), { opened: {}, here: null, query: "" });
  assert.deepEqual(listed(groups), [["Active", ["mixed 1"]]]);
  assert.equal(groups.groups[0].rows[0].team, 2);
});

test("Spaces lists each space with no session once: those you opened newest first, then the rest in order", () => {
  const listed = sessionGroups(host({
    agent: { 1: [["opencode", "idle", 1]], shell: [] },
    first: { 1: [] },
    zig: { 1: [["ziggity", "working", 2]] },
    older: { 1: [] },
    newer: { 1: [], 2: [] },
    last: { 1: [] },
  }), { opened: { agent: 400, older: 100, newer: 200, gone: 300 }, here: "newer", query: "" });
  assert.deepEqual(listed.spaces.map((s) => [s.w.name, s.opened]), [
    ["newer", 200],
    ["older", 100],
    ["first", undefined],
    ["zig", undefined],
    ["last", undefined],
  ]);
});

test("typing filters Spaces by space or tab name, and never moves a space with a session there", () => {
  const layout = {
    "fix-login": { 1: [["opencode", "idle", 1]], "fix-login-shell": [] },
    blog: { "fix-login-notes": [] },
    "fix-login-docs": { 1: [] },
    other: { 1: [] },
  };
  const listed = sessionGroups(host(layout), { opened: {}, here: null, query: "FIX-LOGIN" });
  assert.deepEqual(listed.spaces.map((s) => s.w.name), ["blog", "fix-login-docs"]);
  const unmatched = sessionGroups(host(layout), { opened: {}, here: null, query: "shell" });
  assert.deepEqual(unmatched.groups, []);
  assert.deepEqual(unmatched.spaces, []);
});
