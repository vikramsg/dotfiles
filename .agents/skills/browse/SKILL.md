---
name: browse
description: "How to drive the user's connected browsers with browse: tabs, snapshots, pacing, page confirmation screens, logins, profiles, and closing tabs. Strictly only use when the user specifically asks to use this skill."
metadata:
  provenance:
    author: Anomaly (opencode)
    tool: browse
    version: 0.5.5
    obtained_on: "2027-01-02"
    acquisition: Derived from `browse --help`, `browse tools`, and `browse <tool> --help`; `browse skill` was removed in 0.5.5.
    adaptations:
      - Restricted the description so agents load the skill only when the user specifically asks to use it.
      - Require handoff or stopping at bot checks.
---

`browse` drives the user's connected browsers with their existing profiles and logins.

## Inspect, act, verify

1. **Open.** `browse navigate <url>` opens a background tab and returns its `tab` ID. To load another URL in the same tab, pass `--tab <id>` to `navigate`.
2. **Inspect.** Run `browse snapshot --tab <id>` to read the page and find element refs such as `e12`.
3. **Act.** Use the refs with commands such as `browse click --tab <id> --ref e12` or `browse fill --tab <id> --ref e5 --value hello`. Pass `--tab <id>` to `type`, `press`, `select`, `hover`, `drag`, and `scroll` too. Prefer these input tools over synthetic events. Use `wait_for --tab <id>` when you know what page state to wait for.
4. **Verify.** Take a fresh snapshot after each meaningful action, especially after navigation or changes to a list. Use `browse screenshot --tab <id>` for visual checks or `browse eval --tab <id> --expression '<js>'` to read DOM state the snapshot doesn't show. Check the actual outcome before reporting success.

## Tabs

- Run `browse tabs` to list agent and lent tabs. Use only tabs you opened, their popups, or tabs the user gave you.
- When the user names a browser or profile, find its ID in `browse status --json` and pass `--browser <id>` when opening a tab with `navigate` or `tabs new`.
- Run `browse tabs close --tab <id>` when done with a tab you opened. Closing a lent tab returns it to the user, so do that only when returning it.
- Respect read-only and origin restrictions. If a browser or tab refuses an action, tell the user; do not work around the restriction.

## Handoff and demonstration

- Use `browse handoff --tab <id> --message 'Sign in, then click Continue.'` for steps the user needs to do, such as a login or 2FA without authorized credentials or codes, a passkey, or payment confirmation. Wait for `outcome: continued` and verify the page before resuming. The user can run `browse show <id>` to bring the waiting tab to the front.
- Use `browse demonstrate --tab <id> --message 'Show me how to export the report, then click Continue.'` when the user can show you an unfamiliar flow. Review the returned `steps` and `summary` before repeating it.
- Never solve or bypass CAPTCHAs or bot checks, even simple checkboxes. Hand off an interactive check. Stop and tell the user if the site outright blocks access or rate-limits you. Do not retry or switch tabs or profiles to get around a block. On sites likely to throttle, reuse one tab and act one step at a time.

## Scripts and capture

- On Chrome-family browsers, batch steps with `browse execute --tab <id> --code '<js>'` or `browse execute --tab <id> --file <script.js>`. Use the Playwright-style `page`, `snapshot()`, and `ref()` in the script to inspect, act, and verify.
- Start capture before the actions you want to observe. Pass `--tab <id>` and `--action <action>` to `browse network` (`start`, then `stop` to retrieve exchanges), `browse console` (`start`, then `read` and `stop`), or `browse recording` (`start` with `--path <file>`, then `stop` to finalize the video).

## Troubleshooting

Run `browse status --json` for relay and browser connection state. If no browser is connected, relay `nextStep` to the user if supplied. Run `browse tools` to list tools and `browse <tool> --help` for syntax and options.
