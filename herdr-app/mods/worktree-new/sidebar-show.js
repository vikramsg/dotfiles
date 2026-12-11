// Shows an app in a tab's app-sidebar without moving the keyboard, and reports what happened.
// The request and its answer are app-sidebar's `show` (described in app-sidebar/state.js); a mod
// cannot import another mod's files, so this is the sending half, and
// tests/sidebar-show-contract.test.js checks it against the sidebar's.
// No Herdr imports: `host` is { run, shared, sleep } from "herdr" and the caller's cx.

const RESULTS_KEY = "app-sidebar.shows";
// How long the caller waits for an answer. The sidebar runs one command at a time, so this also
// covers commands queued ahead of the request; after it the request may not change the window.
const WAIT_MS = 15_000;
const POLL_MS = 100;

// `tab`'s sidebar shows `app`, started in `cwd` (absolute) if the tab has none. Resolves to
// { kind: "shown" } | { kind: "superseded" } (the tab stopped being the focused one) |
// { kind: "failed", reason }, also when the sidebar does not answer in time.
export async function showInSidebar({ tab, app, cwd }, host, now = Date.now, id = crypto.randomUUID()) {
  const deadline = now() + WAIT_MS;
  host.run(`app-sidebar.show:${JSON.stringify({ id, tab, app, cwd, deadline })}`);
  for (;;) {
    const outcome = outcomeOf(host.shared(RESULTS_KEY), id);
    if (outcome) return outcome;
    if (now() > deadline) return { kind: "failed", reason: `the sidebar did not answer within ${WAIT_MS / 1000} s.` };
    await host.sleep(POLL_MS);
  }
}

// The sidebar's answer to request `id` in shared(RESULTS_KEY), or null while it has none.
function outcomeOf(results, id) {
  const r = results?.[id];
  if (r?.kind === "shown" || r?.kind === "superseded") return { kind: r.kind };
  if (r?.kind === "failed") return { kind: "failed", reason: typeof r.reason === "string" ? r.reason : "the sidebar gave no reason." };
  return null;
}
