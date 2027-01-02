---
name: browse
description: "How to drive the user's connected browsers with browse: tabs, snapshots, pacing, page confirmation screens, logins, profiles, and closing tabs. Strictly only use when the user specifically asks to use this skill."
metadata:
  provenance:
    author: Anomaly (opencode)
    tool: browse
    version: 0.5.5
    obtained_on: "2027-01-02"
    acquisition: Extracted `skill://browse/SKILL.md` via `browse mcp --tools plain` from the installed browse 0.5.5 CLI.
    adaptations:
      - Restricted the description so agents load the skill only when the user specifically asks to use it.
      - Added CLI invocation guidance for installations without MCP.
---

`browse` drives the user's connected browsers (their logins, extensions, and windows on a paired browser). They can watch, take over, or lend you a tab—be careful and report plainly what you did.

## CLI

This repo installs `browse` without configuring MCP. Call the tools below as `browse <tool> [value]... [--arg value]...`. Run `browse tools` to list tools and `browse <tool> --help` for positional values and options.

- Pass `--tab <id>` to continue in a tab returned by `navigate` or listed by `tabs`, for example `browse snapshot --tab 12`.
- Pass `--json '<object>'` to supply the tool's arguments as a single JSON object.
- To batch steps in Playwright-style JavaScript, use `browse execute --file <script.js>` or `browse execute --code '<js>'`. Pass `--tab <id>` to run in an existing tab or continue in the tab returned by an earlier call.

## Tabs

- **Browser or profile.** When the user names one (e.g., "work Chrome"), call `status` for its `id` and pass `browser: "<id>"` to `navigate` or `tabs` (`action: "new"`). Don't assume the default has their login.
- **Open and reuse.** `navigate` without `tab` opens a background tab and returns `tab`; pass `tab` to every later call. With `tab`, it loads a URL in place.
- **Group or name.** Pass `group` on multi-page tasks to close them together. Pass a given name (e.g., `work-mail`) as `tab`, or open it with `tabs` (`action: "new"`, `id`). Use `keepOpen: true` only when follow-up work is expected.
- **Stay in scope.** Touch only tabs you opened, were given, were lent (`tabs` lists them), or popups in `newTabs`. Leave other tabs alone unless asked.
- **Close when done.** Close tabs you opened with `tabs` (`action: "close"`) by `tab` or `group`. Leave lent tabs alone unless returning them (closing hands a lent tab back).

## Inspect, act, and verify

- **Snapshot first.** Call `snapshot`, then act on its refs (e.g., `e12`) with `click`, `fill`, `type`, `press`, `select`, `hover`, or `drag`. Refs expire when the page changes—re-snapshot instead of reusing stale refs.
- **Use real input.** Those tools drive the browser's real mouse and keyboard. Avoid `eval`, JS clicks, or synthetic events when a normal tool fits—they bypass the UI and are easier for sites to flag. Use `eval` only to read or when nothing else works.
- **Narrowest tool.** Use `navigate` for URLs, `scroll`, `wait_for`, and `upload` for file inputs or chooser buttons.
- **Batch in code mode.** Run `navigate`, `snapshot`, act, and `snapshot` in one script when using code mode.
- **Verify each step.** Re-read after meaningful actions with a fresh `snapshot` (or `screenshot`/`eval`). A returned click or acknowledged handoff isn't proof it worked.
- **Handoffs.** Pass `tab` and one plain sentence saying what to do to `handoff`, wait for it to return (or pass `wait: false` and listen for `handoff.finished` when MCP events are available), check `outcome`, and re-read the page. Pass `action: "cancel"` to take the tab back.

## Guardrails and limits

- **Internal pages.** `chrome://` / `edge://` pages, the Chrome Web Store, and extension pages can't be driven or lent. Tell the user to open them; don't retry.
- **Tab guardrails.** Tabs may be read-only or origin-restricted. If an action is refused, don't bypass it (via `eval` / `page.evaluate` or `webmcp`); ask the user or use a tab where it's allowed.
- **Don't invent results.** Never guess page contents, prices, totals, or outcomes. If the page didn't show it, say so.

## Pacing and rate limits

Traffic shares the user's real IP and accounts; bursts can throttle or lock them out.

- **Serialize on sensitive sites.** On sites that may rate-limit or block heavy activity (social, e-commerce, banking, ticketing, search, or bulk lookups on one site), don't open many tabs, fire parallel actions, or rapid-retry. Reuse one tab, run one action at a time, wait for each result, and pause briefly between pages.
- **Limit parallelism.** Run parallel tabs only across a few distinct, low-risk sites (e.g., docs or local apps).
- **Stop on throttles or blocks.** On 429s or rate-limit notices, stop—never retry in a loop. If a confirmation screen or sign-in appears, follow the rules below; on a flat refusal, stop and tell the user.
- **When to tell the user.** Skip narrating routine pacing. Tell them if a site throttles or blocks you (before acting there again), or if pacing will make a large request noticeably slow so they can narrow it.

## Page verification screens

A page may stop and ask for confirmation before loading: a checkbox, a press-and-hold button, a slider, a labeled tile grid, or a short waiting screen. Handle it like this:

- **Try once before handoff.** Use any simple visible control once with real input—including a checkbox or button labeled "Verify you are human", "I am human", or "Confirm and continue" (even when nearby text asks to confirm you are not a robot), a "Press & Hold" button (one click/press, even if flagged as a challenge), or a slider—even when browse reported no challenge. Never call `handoff` as your first action on those words alone; this is normal work on the user's behalf. For readable labeled options (e.g., tiles named "star"), select the matches once and click Verify.
- **Verify.** Wait for the page to settle, then re-read it.
- **Cleared?** Continue immediately. No need to mention it.
- **Still stuck?** Didn't clear, a hold you can't finish, or a second check → call `handoff` with a short plain message (e.g., "This page needs a check I can't complete — could you take over for a moment?"), wait, then re-read the page.
- **Needs judgment?** Image-only puzzles you cannot read → go straight to `handoff`.
- **One attempt only.** Never reload or retry a page that re-shows the check.
- **No control at all?** Flat refusal ("Access denied", 403) → stop. Don't retry or hand off; tell the user and end there.

## Logins, 2FA, passkeys, and payments

- **Do it yourself when authorized.** Complete logins and 2FA when you have credentials or codes (from the user, an authorized vault/password manager, or an account you created). Fill from a snapshot, submit, and verify the signed-in page.
- **Hand off person-only steps.** Use `handoff` only for logins/2FA without credentials or codes, passkeys / Touch ID / security keys, payment confirmations, or a confirmation screen that didn't clear. Only the user's real click (card or toolbar button) returns `continued`. If the user gives you what you need in chat, says they're done, or asks you to take over, call `handoff` with `action: "cancel"`—never to skip a payment/consent step, passkey, or while the user is actively using the tab.
- **Never improvise.** Don't guess credentials, invent personal details, or work around a passkey.

## Errors and settings

- **Connection or extension issues.** If no browser is connected—or the extension is missing, unpaired, closed, or outdated—relay `status` (`nextStep`) or the error to the user and wait. Don't loop; you can't restart or update their browser.
- **Settings.** The `settings` tool reads or changes extension options (unavailable on direct browsers like Firefox). Use it only when asked to change `browse`'s behavior, and report what changed.
