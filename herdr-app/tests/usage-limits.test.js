// usage-limits' popup actions and codex-resets' redemption, as patched by herdr-app/patches,
// on nozikov's stub host. `just --justfile herdr-app/justfile test` sets the two folders:
// USAGE_LIMITS, the patched source mod with its tests; CODEX_RESETS, the dialog as installed.
// Every exec is answered here: no Codex process, no network, no real credit.

import { test } from "node:test";
import assert from "node:assert/strict";

await import(`${process.env.USAGE_LIMITS}/test/stubs/hooks.mjs`);
const { fakeCx, host, nodeOf, resetHost, settle, setShared, shared } = await import(`${process.env.USAGE_LIMITS}/test/stubs/host.mjs`);
const { default: UsageLimits } = await import(`${process.env.USAGE_LIMITS}/main.js`);
const { default: codex } = await import(`${process.env.USAGE_LIMITS}/providers/codex.js`);
const { default: CodexResets } = await import(`${process.env.CODEX_RESETS}/main.js`);

// The Codex account both helpers ask: the bar's reading and the dialog's helper answer from one
// count of resets, and the account records what each asked. While `held` is a list, readings
// wait in it until the test answers them.
function fakeAccount({ outcome = "reset" } = {}) {
  const nowS = Math.floor(Date.now() / 1000);
  const account = { resets: 5, held: null, codexReads: 0, helperArgs: [] };
  account.exec = async (bin, args) => {
    if (bin === "/bin/zsh") {
      account.helperArgs.push(args.slice(3));
      if (args.includes("--consume")) {
        if (outcome === "reset") account.resets -= 1;
        return { code: 0, stdout: JSON.stringify({ outcome }) };
      }
      return { code: 0, stdout: JSON.stringify({ timestamp: new Date().toISOString(), resets_available: account.resets, reset_credits: [
        { id: "later", type: "codexRateLimits", status: "available", expires_at: nowS + 9 * 86400, title: "Full reset", description: null },
        { id: "sooner", type: "codexRateLimits", status: "available", expires_at: nowS + 2 * 86400, title: "Full reset", description: null },
      ] }) };
    }
    if (bin === "sh" && args[0].endsWith("/codex-limits.sh")) {
      account.codexReads += 1;
      const reply = { code: 0, stdout: JSON.stringify({ id: 2, result: {
        rateLimits: { primary: { usedPercent: 90, windowDurationMins: 300, resetsAt: nowS + 3600 }, secondary: { usedPercent: 40, windowDurationMins: 10080, resetsAt: nowS + 86400 }, planType: "plus" },
        rateLimitResetCredits: { availableCount: account.resets },
      } }) };
      return account.held ? new Promise((answer) => account.held.push(() => answer(reply))) : reply;
    }
    if (bin === "/usr/bin/open") return { code: 0, stdout: "" };
    return { code: 127, stdout: "" };
  };
  return account;
}

async function bar() {
  const cx = fakeCx();
  const view = new UsageLimits();
  view.init({}, cx);
  await settle(cx);
  const draw = () => {
    host.ids.clear();
    return nodeOf(view.render(cx));
  };
  draw();
  await settle(cx);
  return { cx, draw };
}

async function dialog() {
  const cx = fakeCx();
  const view = new CodexResets();
  view.init({}, cx);
  await settle(cx);
  const draw = () => {
    host.ids.clear();
    view.render(cx);
  };
  draw();
  return { cx, draw };
}

test("the Codex reading carries the available resets; a reading from the session log has none", () => {
  const nowS = Math.floor(Date.now() / 1000);
  const rateLimits = { primary: { usedPercent: 10, windowDurationMins: 300, resetsAt: nowS + 60 } };
  assert.equal(codex.parse(JSON.stringify({ id: 2, result: { rateLimits, rateLimitResetCredits: { availableCount: 5 } } }), nowS).resets, 5);
  assert.equal(codex.parse(JSON.stringify({ id: 2, result: { rateLimits } }), nowS).resets, null);
  const snapshot = { timestamp: new Date().toISOString(), payload: { rate_limits: { primary: { used_percent: 10, window_minutes: 300, resets_at: nowS + 60 } } } };
  assert.equal(codex.parse(JSON.stringify({ snapshot }), nowS).fallback.resets, undefined);
});

test("the popup opens the usage pages in this Mac's browser, also for a space on the VM, and the resets dialog", async () => {
  const account = fakeAccount();
  resetHost({ exec: account.exec, focused: { space: { machine: "vm-us" } } });
  const b = await bar();
  assert.equal(host.ids.get("ul-codex-resets").calls.find(([call]) => call === "child")[1][0], "Codex resets 5");

  host.ids.get("ul-page-claude").handlers.on_click({}, b.cx);
  host.ids.get("ul-page-codex").handlers.on_click({}, b.cx);
  await settle(b.cx);
  assert.deepEqual(host.execs.filter(([bin]) => bin === "/usr/bin/open"), [
    ["/usr/bin/open", ["https://claude.ai/settings/usage"]],
    ["/usr/bin/open", ["https://chatgpt.com/settings/usage?tab=overview"]],
  ]);

  host.ids.get("ul-codex-resets").handlers.on_click({}, b.cx);
  assert.deepEqual(host.overlays, [{ mod: "codex-resets", kind: "dialog", width: 550, height: 540 }]);
});

test("with no readings the bar shows text, not a gauge, and its popup, in Settings, still opens the pages and the dialog", async () => {
  resetHost({ exec: async (bin) => ({ code: bin === "/usr/bin/open" ? 0 : 127, stdout: "" }) });
  const b = await bar();
  const card = b.draw().calls.find(([call]) => call === "child")[1][0];
  // Every element drawn inside `node`, the node included.
  function within(node) {
    const nodes = [node];
    for (const [, args] of node.calls) for (const arg of args.flat()) if (arg?.calls) nodes.push(...within(arg));
    return nodes;
  }
  const trigger = within(card.calls.find(([call]) => call === "trigger")[1][0]);
  const triggerIds = trigger.flatMap((n) => n.calls.filter(([call]) => call === "id").map(([, [id]]) => id));
  const popupIds = within(card.calls.find(([call]) => call === "content")[1][0]).flatMap((n) => n.calls.filter(([call]) => call === "id").map(([, [id]]) => id));
  const actions = ["ul-page-claude", "ul-page-codex", "ul-codex-resets"];

  assert.ok(trigger.every((n) => n.kind !== "svg" && n.kind !== "image"));
  assert.ok(trigger.some((n) => n.calls.some(([call, [arg]]) => call === "child" && typeof arg === "string")));
  assert.deepEqual(triggerIds.filter((id) => actions.includes(id)), []);
  assert.ok(popupIds.includes("opt-bars"), "the popup is the settings panel");
  assert.deepEqual(popupIds.filter((id) => actions.includes(id)), actions);

  for (const id of actions) host.ids.get(id).handlers.on_click({}, b.cx);
  await settle(b.cx);
  assert.deepEqual(host.execs.filter(([bin]) => bin === "/usr/bin/open").map(([, [url]]) => url),
    ["https://claude.ai/settings/usage", "https://chatgpt.com/settings/usage?tab=overview"]);
  assert.deepEqual(host.overlays, [{ mod: "codex-resets", kind: "dialog", width: 550, height: 540 }]);
});

test("a page that doesn't open says so", async () => {
  resetHost({ exec: async () => ({ code: 1, stdout: "", stderr: "no browser" }) });
  const b = await bar();
  host.ids.get("ul-page-claude").handlers.on_click({}, b.cx);
  await new Promise(setImmediate);
  assert.deepEqual(host.notes, [{ title: "Could not open Claude Usage", body: "no browser", level: "error" }]);
});

test("opening the dialog, choosing a reset and cancelling spends nothing and reads Codex no more", async () => {
  const account = fakeAccount();
  resetHost({ exec: account.exec });
  const b = await bar();
  const readsBefore = account.codexReads;

  const d = await dialog();
  assert.deepEqual(account.helperArgs, [["/app/mods/codex-resets/read-quota.cjs", "--details"]]);
  assert.deepEqual([...host.ids.keys()].filter((id) => id.startsWith("select-")), ["select-sooner", "select-later"]);

  host.ids.get("select-sooner").handlers.on_click({}, d.cx);
  d.draw();
  host.ids.get("cancel-reset").handlers.on_click({}, d.cx);
  await settle(d.cx);
  host.ids.get("refresh-resets").handlers.on_click({}, d.cx);
  await settle(d.cx);

  assert.ok(!account.helperArgs.some((args) => args.includes("--consume")));
  assert.equal(shared("codex.reset.redeemedAt"), null);
  b.draw();
  await settle(b.cx);
  assert.equal(account.codexReads, readsBefore);
});

test("a confirmed reset is redeemed once, then the bar reads Codex once and shows the new count", async () => {
  const account = fakeAccount();
  resetHost({ exec: account.exec });
  const b = await bar();
  const readsBefore = account.codexReads;

  const d = await dialog();
  host.ids.get("select-sooner").handlers.on_click({}, d.cx);
  d.draw();
  host.ids.get("confirm-reset").handlers.on_click({}, d.cx);
  await settle(d.cx);

  const consumes = account.helperArgs.filter((args) => args.includes("--consume"));
  assert.equal(consumes.length, 1);
  assert.deepEqual(consumes[0].slice(0, 5), ["/app/mods/codex-resets/read-quota.cjs", "--consume", "--confirmed", "--credit", "sooner"]);
  assert.equal(consumes[0][5], "--idempotency-key");
  assert.match(consumes[0][6], /^[a-zA-Z0-9-]{16,120}$/);
  assert.deepEqual(account.helperArgs.at(-1), ["/app/mods/codex-resets/read-quota.cjs", "--details"]);

  b.draw();
  await settle(b.cx);
  b.draw();
  await settle(b.cx);
  assert.equal(account.codexReads, readsBefore + 1);
  assert.equal(host.ids.get("ul-codex-resets").calls.find(([call]) => call === "child")[1][0], "Codex resets 4");
});

test("a redemption that resets nothing leaves the bar alone", async () => {
  const account = fakeAccount({ outcome: "nothingToReset" });
  resetHost({ exec: account.exec });
  const b = await bar();
  const readsBefore = account.codexReads;

  const d = await dialog();
  host.ids.get("select-sooner").handlers.on_click({}, d.cx);
  d.draw();
  host.ids.get("confirm-reset").handlers.on_click({}, d.cx);
  await settle(d.cx);

  assert.equal(shared("codex.reset.redeemedAt"), null);
  b.draw();
  await settle(b.cx);
  assert.equal(account.codexReads, readsBefore);
});

test("a reset during a Codex reading is read again after it, so the older reading isn't the last", async () => {
  const account = fakeAccount();
  resetHost({ exec: account.exec });
  const b = await bar();
  const readsBefore = account.codexReads;

  account.held = [];
  setShared("usage-limits.refresh", Date.now());
  b.draw();
  assert.equal(account.codexReads, readsBefore + 1);

  const d = await dialog();
  host.ids.get("select-sooner").handlers.on_click({}, d.cx);
  d.draw();
  host.ids.get("confirm-reset").handlers.on_click({}, d.cx);
  await settle(d.cx);
  b.draw();
  assert.equal(account.codexReads, readsBefore + 1, "no second reading while the first runs");

  account.held.shift()();
  await settle(b.cx);
  b.draw();
  assert.equal(account.codexReads, readsBefore + 2, "read again once the first ended");
  assert.equal(host.ids.get("ul-codex-resets").calls.find(([call]) => call === "child")[1][0], "Codex resets 5", "the first reading started before the reset");

  account.held.shift()();
  await settle(b.cx);
  b.draw();
  await settle(b.cx);
  assert.equal(account.codexReads, readsBefore + 2);
  assert.equal(host.ids.get("ul-codex-resets").calls.find(([call]) => call === "child")[1][0], "Codex resets 4");
});
