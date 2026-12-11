// `app-sidebar.show:<JSON request>`: another mod asks the sidebar to show an app in a tab without
// moving the keyboard, and reads the answer from shared(RESULTS_KEY). Mods cannot import each
// other's files, so the sending half is worktree-new/sidebar-show.js, and
// tests/sidebar-show-contract.test.js runs the two together.
//
// Request (parsed by state.js): { id, tab, app, cwd, deadline }. `cwd` is an absolute folder on the
// tab's machine to start the app in; `deadline` (epoch ms) is when the sender stops waiting.
// Answer under the request's id: { kind: "shown" } | { kind: "superseded" } (the tab stopped being
// the focused one, or the deadline passed) | { kind: "failed", reason }. No Herdr imports: main.js
// supplies the effects.

export const RESULTS_KEY = "app-sidebar.shows";

// Shows the request's app and answers. `fx`, from main.js:
//   now(), focusedTab(), shownApp(tab): the app of the live terminal the block shows for `tab`,
//   instance(tab, app): a live instance's address, start(request): a new one's address,
//   listed(address): whether Herdr lists it within 5 s, display(tab, address): whether the block
//   then shows it running, record(tab, app): note it as the tab's shown app, kill(address):
//   whether it was ended.
// An instance this request started is ended unless it ends up shown; a reused one never is.
export async function showApp(request, fx) {
  const { tab, app } = request;
  const wanted = () => fx.now() <= request.deadline && fx.focusedTab() === tab;
  let started = null; // an instance this request started and has not shown
  const attempt = async () => {
    if (!wanted()) return { kind: "superseded" };
    if (fx.shownApp(tab) !== app) {
      const reused = fx.instance(tab, app);
      const address = reused ?? (started = await fx.start(request));
      const listed = reused !== null || (await fx.listed(address));
      if (!wanted()) return { kind: "superseded" };
      if (!listed) throw new Error(`${app} started but Herdr did not list it within 5 s.`);
      if (!(await fx.display(tab, address))) throw new Error(`the sidebar did not show a running ${app}.`);
      // Once displayed, the tab shows it: only leaving the tab undoes that, as the sidebar then
      // follows the newly focused tab.
      if (fx.focusedTab() !== tab) return { kind: "superseded" };
      started = null;
    }
    await fx.record(tab, app);
    return { kind: "shown" };
  };
  const outcome = await attempt().catch((e) => (wanted() ? { kind: "failed", reason: String(e?.message ?? e) } : { kind: "superseded" }));
  if (started === null || (await fx.kill(started))) return outcome;
  return { kind: "failed", reason: `${app} could not be ended after the request was ${outcome.kind}.` };
}

// The answers to keep in shared(RESULTS_KEY) with `outcome` added for `request`: an earlier
// request's answer goes once its deadline has passed, as its sender no longer reads it.
export function recordOutcome(results, request, outcome, now) {
  const kept = Object.entries(results ?? {}).filter(([id, r]) => id !== request.id && Number.isFinite(r?.deadline) && r.deadline >= now);
  return { ...Object.fromEntries(kept), [request.id]: { ...outcome, deadline: request.deadline } };
}
