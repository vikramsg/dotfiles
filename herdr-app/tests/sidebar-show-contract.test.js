// app-sidebar's `show`: its operation (show.js) with Herdr's effects faked, and worktree-new's
// sender (sidebar-show.js) delivering to it through the sidebar's parser (state.js).

import { test } from "node:test";
import assert from "node:assert/strict";
import { RESULTS_KEY, recordOutcome, showApp } from "../mods/app-sidebar/show.js";
import { parseCommand } from "../mods/app-sidebar/state.js";
import { showInSidebar } from "../mods/worktree-new/sidebar-show.js";

const request = { id: "r1", tab: "t1", app: "reviewr", cwd: "/w", deadline: 1000 };

// A window whose focused tab is t1, with `live` instances of reviewr for it. `on` replaces effects.
function windowWith({ live = [], on = {} } = {}) {
  const w = { now: 0, focused: "t1", live: new Set(live), shown: null, started: [], killed: [], recorded: null };
  w.fx = {
    now: () => w.now,
    focusedTab: () => w.focused,
    shownApp: () => (w.live.has(w.shown) ? "reviewr" : null),
    instance: () => [...w.live][0] ?? null,
    start: async () => {
      const address = `new${w.started.length}`;
      w.started.push(address);
      w.live.add(address);
      return address;
    },
    listed: async () => true,
    display: async (_tab, address) => w.live.has((w.shown = address)),
    record: async (tab, app) => void (w.recorded = { tab, app }),
    kill: async (address) => (w.killed.push(address), w.live.delete(address)),
    ...on,
  };
  return w;
}

test("an app is started once, shown and recorded; asking again leaves it shown", async () => {
  const w = windowWith();
  assert.deepEqual(await showApp(request, w.fx), { kind: "shown" });
  assert.deepEqual(await showApp({ ...request, id: "r2" }, w.fx), { kind: "shown" });
  assert.deepEqual(w.started, ["new0"]);
  assert.equal(w.shown, "new0");
  assert.deepEqual(w.recorded, { tab: "t1", app: "reviewr" });
  assert.deepEqual(w.killed, []);
});

test("an instance the tab already has is shown, and kept when showing it fails", async () => {
  const w = windowWith({ live: ["old"] });
  assert.deepEqual(await showApp(request, w.fx), { kind: "shown" });
  w.shown = null;
  w.fx.display = async () => { throw new Error("no row"); };
  assert.equal((await showApp(request, w.fx)).kind, "failed");
  assert.deepEqual(w.started, []);
  assert.deepEqual(w.killed, []);
});

test("a started app that is not listed, not shown or whose display throws fails, and is ended", async () => {
  for (const on of [{ listed: async () => false }, { display: async () => false }, { display: async () => { throw new Error("no row"); } }]) {
    const w = windowWith({ on });
    const outcome = await showApp(request, w.fx);
    assert.equal(outcome.kind, "failed");
    assert.equal(typeof outcome.reason, "string");
    assert.deepEqual(w.killed, w.started);
    assert.equal(w.recorded, null);
  }
});

test("a start that throws fails, with nothing to end", async () => {
  const w = windowWith({ on: { start: async () => { throw new Error("hc run exited 1"); } } });
  assert.deepEqual(await showApp(request, w.fx), { kind: "failed", reason: "hc run exited 1" });
  assert.deepEqual(w.killed, []);
});

test("leaving the tab before, during the start, listing or display, or while a start fails, supersedes the request", async () => {
  const away = (w) => void (w.focused = "t2");
  const cases = [
    (w) => away(w),
    (w) => { const start = w.fx.start; w.fx.start = async (r) => (away(w), start(r)); },
    (w) => { w.fx.listed = async () => (away(w), false); },
    (w) => { const display = w.fx.display; w.fx.display = async (t, a) => (away(w), display(t, a)); },
    (w) => { w.fx.start = async () => { away(w); throw new Error("ssh lost"); }; },
    (w) => { w.now = 1001; },
  ];
  for (const setUp of cases) {
    const w = windowWith();
    setUp(w);
    assert.deepEqual(await showApp(request, w.fx), { kind: "superseded" });
    assert.deepEqual(w.killed, w.started);
    assert.equal(w.recorded, null);
  }
});

// Herdr as the sender sees it: `run` queues the command for the sidebar, which takes it `delay`
// ms later; `sleep` advances the clock.
function herdr(w, delay = 0) {
  const store = {}, queue = [];
  return {
    store,
    host: {
      run(name) {
        assert.ok(name.startsWith("app-sidebar."));
        queue.push({ at: w.now + delay, command: parseCommand(name.slice("app-sidebar.".length)) });
      },
      shared: (key) => store[key],
      async sleep(ms) {
        w.now += ms;
        while (queue.length && queue[0].at <= w.now) {
          const { request } = queue.shift().command;
          store[RESULTS_KEY] = recordOutcome(store[RESULTS_KEY], request, await showApp(request, w.fx), w.now);
        }
      },
    },
  };
}

test("the sender's request reaches the sidebar intact and its answer comes back", async () => {
  const w = windowWith();
  let seen;
  const start = w.fx.start;
  w.fx.start = async (r) => ((seen = r), start(r));
  w.focused = "vm-us/t:3";
  const cwd = "/x y/'q'\"z\":1";
  const { host } = herdr(w, 300);
  assert.deepEqual(await showInSidebar({ tab: "vm-us/t:3", app: "reviewr", cwd }, host, () => w.now, "id 1"), { kind: "shown" });
  assert.deepEqual(seen, { id: "id 1", tab: "vm-us/t:3", app: "reviewr", cwd, deadline: 15_000 });
});

test("a sidebar that never answers fails the request after 15 s; reaching it later changes nothing", async () => {
  const w = windowWith();
  const { host, store } = herdr(w, 20_000);
  assert.equal((await showInSidebar({ tab: "t1", app: "reviewr", cwd: "/w" }, host, () => w.now, "late")).kind, "failed");
  assert.ok(w.now > 15_000 && w.now <= 15_100, String(w.now));
  await host.sleep(5_000);
  assert.deepEqual(w.started, []);
  assert.equal(store[RESULTS_KEY].late.kind, "superseded");
});

test("an answer drops earlier answers past their deadline, and an answer to another request is not taken", async () => {
  const results = recordOutcome({ old: { kind: "shown", deadline: 500 }, live: { kind: "shown", deadline: 2000 } }, request, { kind: "superseded" }, 1500);
  assert.deepEqual(Object.keys(results), ["live", "r1"]);
  const w = windowWith();
  const { host, store } = herdr(w, 200);
  store[RESULTS_KEY] = { other: { kind: "failed", reason: "x", deadline: 99_999 } };
  assert.deepEqual(await showInSidebar({ tab: "t1", app: "reviewr", cwd: "/w" }, host, () => w.now, "mine"), { kind: "shown" });
});

test("a deadline that passes during the display leaves the app shown and recorded", async () => {
  const w = windowWith();
  const display = w.fx.display;
  w.fx.display = async (t, a) => ((w.now = 1001), display(t, a));
  assert.deepEqual(await showApp(request, w.fx), { kind: "shown" });
  assert.deepEqual(w.killed, []);
  assert.deepEqual(w.recorded, { tab: "t1", app: "reviewr" });
});

test("an app that cannot be ended after a superseded request turns the answer into a failure", async () => {
  const w = windowWith();
  w.fx.listed = async () => ((w.focused = "t2"), true);
  w.fx.kill = async () => false;
  assert.deepEqual(await showApp(request, w.fx), { kind: "failed", reason: "reviewr could not be ended after the request was superseded." });
});
