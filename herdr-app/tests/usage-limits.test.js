// usage-limits' popup actions and codex-resets' redemption, as patched by herdr-app/patches,
// on nozikov's stub host. `just --justfile herdr-app/justfile test` sets the two folders:
// USAGE_LIMITS, the patched source mod with its tests; CODEX_RESETS, the dialog as installed.
// Every exec is answered here: no Codex process, no network, no real credit.

import { test } from "node:test";
import assert from "node:assert/strict";
import { join } from "node:path";
import { pathToFileURL } from "node:url";

const from = (dir, file) => pathToFileURL(join(dir, file)).href;
const { USAGE_LIMITS, CODEX_RESETS } = process.env;
await import(from(USAGE_LIMITS, "test/stubs/hooks.mjs"));
const { fakeCx, host, nodeOf, resetHost, settle } = await import(from(USAGE_LIMITS, "test/stubs/host.mjs"));
const { default: UsageLimits } = await import(from(USAGE_LIMITS, "main.js"));
const { default: codex } = await import(from(USAGE_LIMITS, "providers/codex.js"));
const { default: CodexResets } = await import(from(CODEX_RESETS, "main.js"));

const NOW_S = Math.floor(Date.now() / 1000);
const HELPER = "/app/mods/codex-resets/read-quota.cjs";
const REDEEMED = "codex.reset.redeemedAt";
const ok = (value) => ({ code: 0, stdout: typeof value === "string" ? value : JSON.stringify(value) });

const limits = { primary: { usedPercent: 90, windowDurationMins: 300, resetsAt: NOW_S + 3600 }, secondary: { usedPercent: 40, windowDurationMins: 10080, resetsAt: NOW_S + 86400 }, planType: "plus" };
const codexReply = (resets) => JSON.stringify({ id: 2, result: { rateLimits: limits, rateLimitResetCredits: { availableCount: resets } } });
const credit = (id, days) => ({ id, type: "codexRateLimits", status: "available", expires_at: NOW_S + days * 86400, title: "Full reset", description: null });

// The account: the bar's helper and the dialog's, answering from one count of resets.
function account({ outcome = "reset" } = {}) {
  const state = { resets: 5, held: null };
  host.exec = async (bin, args) => {
    if (bin === "/bin/zsh") {
      if (args.includes("--consume")) {
        if (outcome === "reset") state.resets -= 1;
        return ok({ outcome });
      }
      return ok({ timestamp: new Date().toISOString(), resets_available: state.resets, reset_credits: [credit("later", 9), credit("sooner", 2)] });
    }
    if (args[0].endsWith("/codex-limits.sh")) {
      const reply = ok(codexReply(state.resets));
      return state.held ? new Promise((answer) => state.held.push(() => answer(reply))) : reply;
    }
    return { code: 127, stdout: "" };
  };
  return state;
}

const codexReads = () => host.execs.filter(([, args]) => args[0]?.endsWith?.("/codex-limits.sh")).length;
const helperRuns = () => host.execs.filter(([bin]) => bin === "/bin/zsh").map(([, args]) => args.slice(3));
const text = (id) => host.ids.get(id).calls.find(([name]) => name === "child")[1][0];
const press = (id, cx) => host.ids.get(id).handlers.on_click({}, cx);
const shared = (key) => host.shared[key] ?? null;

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

// A drawn element's recorded slot (the HoverCard's `trigger` or `content`), and what is in it.
const slot = (node, name) => node.calls.find(([call]) => call === name)?.[1][0]
  ?? node.calls.flatMap(([, args]) => args).filter((arg) => arg?.calls).map((child) => slot(child, name)).find(Boolean);
function within(node) {
  const nodes = [node];
  for (const [, args] of node.calls) for (const arg of args.flat()) if (arg?.calls) nodes.push(...within(arg));
  return nodes;
}
const ids = (node) => within(node).flatMap((n) => n.calls.filter(([call]) => call === "id").map(([, [id]]) => id));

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
  assert.equal(codex.parse(codexReply(5), NOW_S).resets, 5);
  const noCredits = JSON.stringify({ id: 2, result: { rateLimits: limits } });
  assert.equal(codex.parse(noCredits, NOW_S).resets, null);
  const snapshot = { timestamp: new Date().toISOString(), payload: { rate_limits: { primary: { used_percent: 10, window_minutes: 300, resets_at: NOW_S + 60 } } } };
  const logged = codex.parse(JSON.stringify({ snapshot }), NOW_S);
  assert.equal(logged.fallback.resets, undefined);
});

test("the popup opens the usage pages in this Mac's browser, also for a space on the VM, and the resets dialog", async () => {
  resetHost();
  account();
  host.focused = { space: { machine: "vm-us" } };
  const b = await bar();
  assert.equal(text("ul-codex-resets"), "Codex resets 5");

  press("ul-page-claude", b.cx);
  press("ul-page-codex", b.cx);
  await settle(b.cx);
  assert.deepEqual(host.execs.filter(([bin]) => bin === "/usr/bin/open"), [
    ["/usr/bin/open", ["https://claude.ai/settings/usage"]],
    ["/usr/bin/open", ["https://chatgpt.com/settings/usage?tab=overview"]],
  ]);

  press("ul-codex-resets", b.cx);
  assert.deepEqual(host.overlays, [{ mod: "codex-resets", kind: "dialog", width: 550, height: 540 }]);
});

test("with no readings the bar shows text, not a gauge, and its popup, in Settings, still opens the pages and the dialog", async () => {
  resetHost();
  host.exec = async () => ({ code: 127, stdout: "" });
  const b = await bar();
  const drawn = b.draw();

  const trigger = slot(drawn, "trigger");
  assert.ok(within(trigger).every((n) => n.kind !== "svg" && n.kind !== "image"));
  assert.ok(within(trigger).some((n) => n.calls.some(([call, [arg]]) => call === "child" && typeof arg === "string")));
  const actions = ["ul-page-claude", "ul-page-codex", "ul-codex-resets"];
  assert.deepEqual(ids(trigger).filter((id) => actions.includes(id)), []);
  const popup = ids(slot(drawn, "content"));
  assert.ok(popup.includes("opt-bars"), "the popup is the settings panel");
  assert.deepEqual(popup.filter((id) => actions.includes(id)), actions);

  host.exec = async () => ({ code: 0, stdout: "" });
  for (const id of actions) press(id, b.cx);
  await settle(b.cx);
  assert.deepEqual(host.execs.filter(([bin]) => bin === "/usr/bin/open").map(([, [url]]) => url),
    ["https://claude.ai/settings/usage", "https://chatgpt.com/settings/usage?tab=overview"]);
  assert.deepEqual(host.overlays, [{ mod: "codex-resets", kind: "dialog", width: 550, height: 540 }]);
});

test("a page that doesn't open says so", async () => {
  resetHost();
  account();
  const b = await bar();
  host.exec = async () => ({ code: 1, stdout: "", stderr: "no browser" });
  press("ul-page-claude", b.cx);
  await new Promise(setImmediate);
  assert.deepEqual(host.notes, [{ title: "Could not open Claude Usage", body: "no browser", level: "error" }]);
});

test("opening the dialog, choosing a reset and cancelling spends nothing and reads Codex no more", async () => {
  resetHost();
  account();
  const b = await bar();
  const before = codexReads();

  const d = await dialog();
  assert.deepEqual(helperRuns(), [[HELPER, "--details"]]);
  assert.deepEqual([...host.ids.keys()].filter((id) => id.startsWith("select-")), ["select-sooner", "select-later"]);

  press("select-sooner", d.cx);
  d.draw();
  press("cancel-reset", d.cx);
  await settle(d.cx);
  press("refresh-resets", d.cx);
  await settle(d.cx);

  assert.ok(!helperRuns().some((args) => args.includes("--consume")));
  assert.equal(shared(REDEEMED), null);
  b.draw();
  await settle(b.cx);
  assert.equal(codexReads(), before);
});

test("a confirmed reset is redeemed once, then the bar reads Codex once and shows the new count", async () => {
  resetHost();
  account();
  const b = await bar();
  const before = codexReads();

  const d = await dialog();
  press("select-sooner", d.cx);
  d.draw();
  press("confirm-reset", d.cx);
  await settle(d.cx);

  const consumes = helperRuns().filter((args) => args.includes("--consume"));
  assert.equal(consumes.length, 1);
  assert.deepEqual(consumes[0].slice(0, 5), [HELPER, "--consume", "--confirmed", "--credit", "sooner"]);
  assert.equal(consumes[0][5], "--idempotency-key");
  assert.match(consumes[0][6], /^[a-zA-Z0-9-]{16,120}$/);
  assert.deepEqual(helperRuns().at(-1), [HELPER, "--details"]);

  b.draw();
  await settle(b.cx);
  b.draw();
  await settle(b.cx);
  assert.equal(codexReads(), before + 1);
  assert.equal(text("ul-codex-resets"), "Codex resets 4");
});

test("a redemption that resets nothing leaves the bar alone", async () => {
  resetHost();
  account({ outcome: "nothingToReset" });
  const b = await bar();
  const before = codexReads();

  const d = await dialog();
  press("select-sooner", d.cx);
  d.draw();
  press("confirm-reset", d.cx);
  await settle(d.cx);

  assert.equal(shared(REDEEMED), null);
  b.draw();
  await settle(b.cx);
  assert.equal(codexReads(), before);
});

test("a reset during a Codex reading is read again after it, so the older reading isn't the last", async () => {
  resetHost();
  const state = account();
  const b = await bar();
  const before = codexReads();

  state.held = [];
  host.shared["usage-limits.refresh"] = Date.now();
  b.draw();
  assert.equal(codexReads(), before + 1);

  const d = await dialog();
  press("select-sooner", d.cx);
  d.draw();
  press("confirm-reset", d.cx);
  await settle(d.cx);
  b.draw();
  assert.equal(codexReads(), before + 1, "no second reading while the first runs");

  state.held.shift()();
  await settle(b.cx);
  b.draw();
  assert.equal(codexReads(), before + 2, "read again once the first ended");
  assert.equal(text("ul-codex-resets"), "Codex resets 5", "the first reading started before the reset");

  state.held.shift()();
  await settle(b.cx);
  b.draw();
  await settle(b.cx);
  assert.equal(codexReads(), before + 2);
  assert.equal(text("ul-codex-resets"), "Codex resets 4");
});
