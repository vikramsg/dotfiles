// app-sidebar's `show` across the mod boundary: worktree-new's sender (sidebar-show.js) against
// the sidebar's own parser and decisions (state.js), through a fake Herdr that delivers commands
// and holds shared state on a fake clock.

import { test } from "node:test";
import assert from "node:assert/strict";
import { RESULTS_KEY, afterStart, parseCommand, planShow, recordOutcome } from "../mods/app-sidebar/state.js";
import { showInSidebar } from "../mods/worktree-new/sidebar-show.js";

// A sidebar that takes each request `delay` ms after it is sent (as when commands queue ahead of
// it), plans it with state.js, and starts an app with `start(request)`: "ok", "slow" (the focus
// moves to `movesTo` during the start), "unlisted" (Herdr never lists it, and the focus moves to
// `movesTo` meanwhile, if given) or a failure reason. Like main.js, an app it started and did not
// show is released. `shown` is the tab's app on screen.
function fakeHerdr({ current = "t1", delay = 0, start = () => "ok", movesTo = null } = {}) {
  const h = { now: 0, store: {}, current, shown: null, started: [], released: [], requests: [], pending: [] };
  const take = (request) => {
    const plan = planShow(request, { current: h.current, shownApp: h.shown, now: h.now });
    let outcome = plan;
    if (plan.kind === "start") {
      const result = start(request);
      if (!["ok", "slow", "unlisted"].includes(result)) outcome = { kind: "failed", reason: result };
      else {
        h.started.push(request.id);
        if (result !== "ok" && movesTo) h.current = movesTo;
        const next = afterStart(request, { current: h.current, now: h.now, listed: result !== "unlisted" });
        if (next.kind === "display") {
          h.shown = request.app;
          outcome = { kind: "shown" };
        } else {
          h.released.push(request.id);
          outcome = next.kind === "superseded" ? next : { kind: "failed", reason: "not listed" };
        }
      }
    }
    h.store[RESULTS_KEY] = recordOutcome(h.store[RESULTS_KEY], request, outcome, h.now);
  };
  h.host = {
    run(name) {
      assert.ok(name.startsWith("app-sidebar."), name);
      const { verb, request } = parseCommand(name.slice("app-sidebar.".length));
      assert.equal(verb, "show");
      h.requests.push(request);
      h.pending.push({ at: h.now + delay, request });
    },
    shared: (key) => h.store[key],
    async sleep(ms) {
      h.now += ms;
      for (const p of h.pending.filter((p) => p.at <= h.now)) {
        h.pending.splice(h.pending.indexOf(p), 1);
        take(p.request);
      }
    },
  };
  h.show = (tab = "t1", id = undefined) => showInSidebar({ tab, app: "reviewr", cwd: "/w" }, h.host, () => h.now, id);
  // Runs what is still queued, as the sidebar would after the caller stopped waiting.
  h.drain = async () => { while (h.pending.length) await h.host.sleep(1000); };
  return h;
}

test("the sender's request is the one the sidebar parses, odd tab ids and folders included", async () => {
  let sent;
  const host = { run: (n) => (sent = n), shared: () => ({ "id 1": { kind: "shown" } }), sleep: async () => {} };
  await showInSidebar({ tab: "vm-us/t:3", app: "reviewr", cwd: "/x y/'q'\"z\":1" }, host, () => 5, "id 1");
  const { verb, request } = parseCommand(sent.slice("app-sidebar.".length));
  assert.equal(verb, "show");
  assert.deepEqual(request, { id: "id 1", tab: "vm-us/t:3", app: "reviewr", cwd: "/x y/'q'\"z\":1", deadline: 15_005 });
});

test("a shown app is reported as shown", async () => {
  const h = fakeHerdr({ delay: 300 });
  assert.deepEqual(await h.show(), { kind: "shown" });
  assert.equal(h.shown, "reviewr");
});

test("a failed start is reported with the sidebar's reason", async () => {
  const h = fakeHerdr({ start: () => "reviewr did not start: hc run exited 1" });
  assert.deepEqual(await h.show(), { kind: "failed", reason: "reviewr did not start: hc run exited 1" });
});

test("asking twice leaves the app shown and starts it once", async () => {
  const h = fakeHerdr();
  assert.deepEqual(await h.show(), { kind: "shown" });
  assert.deepEqual(await h.show(), { kind: "shown" });
  assert.equal(h.started.length, 1);
  assert.equal(h.shown, "reviewr");
});

test("a request for a tab that is no longer focused is superseded and starts nothing", async () => {
  const h = fakeHerdr({ current: "t2" });
  assert.deepEqual(await h.show(), { kind: "superseded" });
  assert.deepEqual(h.started, []);
  assert.equal(h.shown, null);
});

test("a tab change during the start supersedes the request and releases what it started", async () => {
  const h = fakeHerdr({ start: () => "slow", movesTo: "t2" });
  assert.deepEqual(await h.show(), { kind: "superseded" });
  assert.deepEqual(h.released, h.started);
  assert.equal(h.shown, null);
});

test("an app Herdr never lists fails the request and is released", async () => {
  const h = fakeHerdr({ start: () => "unlisted" });
  assert.equal((await h.show()).kind, "failed");
  assert.deepEqual(h.released, h.started);
  assert.equal(h.shown, null);
});

test("a tab change while Herdr has not listed the app supersedes the request, without a failure", async () => {
  const h = fakeHerdr({ start: () => "unlisted", movesTo: "t2" });
  assert.deepEqual(await h.show(), { kind: "superseded" });
  assert.deepEqual(h.released, h.started);
});

test("a sidebar that never answers fails the request once the wait is over", async () => {
  const h = fakeHerdr({ delay: Infinity });
  const outcome = await h.show();
  assert.equal(outcome.kind, "failed");
  assert.ok(h.now > 15_000 && h.now <= 15_100, String(h.now));
});

test("a request delivered after the caller stopped waiting changes nothing, and its answer is not another request's", async () => {
  const h = fakeHerdr({ delay: 20_000 });
  assert.equal((await h.show("t1", "late")).kind, "failed");
  await h.drain();
  assert.deepEqual(h.started, []);
  assert.equal(h.shown, null);
  assert.equal(h.store[RESULTS_KEY].late.kind, "superseded");
  // The next request's answer replaces the expired one.
  const next = fakeHerdr();
  next.store = h.store;
  next.now = h.now;
  assert.deepEqual(await next.show("t1", "next"), { kind: "shown" });
  assert.deepEqual(Object.keys(next.store[RESULTS_KEY]), ["next"]);
});

test("answers to other requests and malformed answers are not taken as this one's", async () => {
  const h = fakeHerdr({ delay: 200 });
  h.store[RESULTS_KEY] = { other: { kind: "shown", deadline: 99_999 }, mine: { kind: "nonsense" } };
  const pending = h.show("t1", "mine");
  assert.deepEqual(await pending, { kind: "shown" });
  assert.equal(h.requests.length, 1);
});
