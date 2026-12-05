# Agent retro

Findings from surveys of agent work in this repository, newest first, ranked within each survey. Each row names its evidence: a merged PR, a local implementation note (`.agents/implementation-notes/` is git-ignored, so it exists only on the machine that wrote it), or an OpenCode session transcript (not public). [How to run a retro](#how-to-run-a-retro) gives the steps and a blank entry.

## 2026-12-04 to 2026-12-05: implementation survey

Scope: the 29 local implementation notes selected by modification time across Dec 4–5, and selected surviving OpenCode sessions; the original search worker's session was removed, its coordinator session and notes survived.

| Finding | Evidence and impact | Takeaway |
| --- | --- | --- |
| Extra approval gates and blanket stops | The Gitview wrapping coordinator prescribed two baselines, then the worker sat idle waiting for coordinator approval; meanwhile the base-picker installer landed and made one verification target obsolete (local note `gitview-diff-wrap.md`, [#533](https://github.com/vikramsg/dotfiles/pull/533), [#531](https://github.com/vikramsg/dotfiles/pull/531)). A deploy stopped over unrelated local `herdr-app/settings.json` work before checking whether it conflicted (coordinator transcript). Review itself paid off: it found the paging and grapheme bugs. | Keep review for concrete bugs. When authority and target are clear, skip repeat approvals and checks against a target that has moved on. |
| Passing checks missed the real workflow | Gitview search tests driven as background commands proved rendering and selection but never got native input focus; foreground keys proved typing, editing, Enter and Esc, and paste stayed untested ([#535](https://github.com/vikramsg/dotfiles/pull/535)). The first Mac wrapper E2E passed while a normal login shell still resolved the real binary ([#492](https://github.com/vikramsg/dotfiles/pull/492)). A real Macflow drop rejected text-only notes until the payload included a file ([#526](https://github.com/vikramsg/dotfiles/pull/526)). | Verify through the entry point the user exercises. |
| Parallel changes shared runtime and merge state | A deploy switched the checkout during Power Tools work (local note `herdr-powertools-files.md`, [#505](https://github.com/vikramsg/dotfiles/pull/505)). Concurrent screenshot loops starved Gitview redraws (local note `gitview-quit-speed.md`, [#522](https://github.com/vikramsg/dotfiles/pull/522)); Macflow and Gitview workers did coordinate foreground access successfully. The wrapping PR merged before its review fixes, which needed a second PR, [#534](https://github.com/vikramsg/dotfiles/pull/534); opening that one as a draft prevented the same race. | Isolate state that is really shared, or coordinate access to it. Keep a PR in draft until review fixes land. |
| Local requests became global policy | Handoff-only implementation-note requirements went into global OpenCode guidance because implementation notes were already mentioned there, followed by instruction routing; the correction put both table formats in one handoff-local reference ([#532](https://github.com/vikramsg/dotfiles/pull/532), its row in [agent notes](agent-notes.md)). | Put a rule where the workflow that needs it lives. |
| Handoff hid blockers and made cleanup brittle | A nested reviewer's permission request could make its worker look idle ([#493](https://github.com/vikramsg/dotfiles/pull/493)); cancelling a reviewer could wake an idle worker during cleanup ([#497](https://github.com/vikramsg/dotfiles/pull/497)). A later search deploy succeeded, but cleanup refused because of an unexpected extra diff pane (coordinator transcript). | Surface the child that blocks. Check ownership and state across the worker's whole lifecycle, not one snapshot. |

## Appendix

### Entry template

```markdown
## YYYY-MM-DD to YYYY-MM-DD: <survey name>

Scope: <which local notes, sessions and PRs were read, and what was missing>.

| Finding | Evidence and impact | Takeaway |
| --- | --- | --- |
| | | |
```

### How to run a retro

The commands run from the repository checkout that holds the implementation notes, and need `jq`, `rg` and a running OpenCode service. Set the window for each survey; `until` is the day after the last day surveyed:

```sh
since='2026-12-04 00:00:00'
until='2026-12-06 00:00:00'
```

#### 1. Inventory

Select local implementation notes by modification time:

```sh
find .agents/implementation-notes -maxdepth 1 -type f -name '*.md' \
  -newermt "$since" ! -newermt "$until"
```

Modification time is a coverage heuristic: a note edited later falls outside the window, and an older note touched in the window falls inside. Cross-check against what merged in the window:

```sh
git log --oneline --since="$since" --until="$until" origin/main
```

Find concrete failures in the notes. The notes are git-ignored, so `rg` needs `--no-ignore`:

```sh
rg -n -i --no-ignore 'fail|denied|timed out|404' .agents/implementation-notes
```

#### 2. Find sessions

List recent sessions; raise `limit` to reach further back:

```sh
opencode api get '/api/session?limit=100' \
  | jq -r '.data[] | [.id, (.parentID // "-"), .title] | @tsv'
```

Titles and `parentID` identify the coordinator, its forks, workers and reviewers: a child's `parentID` is the session that started it. Set `id` to a session's first column, as in `id='<first column>'`, or select the most recently updated session whose title matches:

```sh
id=$(opencode api get '/api/session?limit=100' \
  | jq -r '.data[] | select((.title // "") | test("gitview"; "i")) | .id' | head -n 1)
```

The session list and export routes are in the [OpenCode API reference](https://opencode.ai/docs/api); `opencode api` finds the local service and handles auth. The export route is experimental, so its shape can change. The fields used below (`.data.info` and `.data.messages[]`, and the message and tool fields) were checked against a running service, not against the reference. When the service cannot find a session, export prints `HTTP 404` with `SessionNotFoundError` and exits 1: record it as a gap and use the surviving coordinator session and local notes instead. When this guide was written, OpenCode's built-in agent tools had no transcript export, so `opencode api` is the way in.

#### 3. Inspect

Stream the export into `jq` so no transcript is written into the checkout. User prompts:

```sh
opencode api get "/api/experimental/session/$id/export" \
  | jq -r '.data.messages[] | select(.type=="user") | .text'
```

Assistant text:

```sh
opencode api get "/api/experimental/session/$id/export" \
  | jq -r '.data.messages[] | select(.type=="assistant") | .content[]
    | select(.type=="text") | .text'
```

Tool calls, as name and status; failed calls have status `error` and an `.state.error` message:

```sh
opencode api get "/api/experimental/session/$id/export" \
  | jq -r '.data.messages[] | select(.type=="assistant") | .content[]
    | select(.type=="tool") | [.name, .state.status] | @tsv'
```

Read a tool call's `.state.input` or its output only for the calls a finding depends on. Narrow to a topic with `test`, for example the user prompts that mention a feature:

```sh
opencode api get "/api/experimental/session/$id/export" \
  | jq -r '.data.messages[] | select(.type=="user")
    | select(.text | test("gitview"; "i")) | .text'
```

Compare what a session claims with what its tool output shows: a worker reporting a check passed against the command that ran it.

#### 4. Synthesize

For each candidate finding, label every piece of evidence as one of:

- a user prompt or correction;
- a failure or permission request from a tool call;
- an observation from tool output or a merged change;
- an inference drawn from these.

Rank the findings by impact, then add an entry above the previous one using the template. Cite merged PRs by full URL; name local notes and transcripts in plain text, since readers of the repository cannot open them. Record sources and conclusions, never full transcripts, auth, or session IDs.
