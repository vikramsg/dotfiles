# Writing

Rules for everything written into this repository or onto GitHub: READMEs and other docs, skills, code comments and docstrings, PR descriptions and implementation notes.

A reader arrives later with only the text and its links, looking for one answer: what a tool does, which key does something, what to check after an upgrade. The text is good when they find that answer without reading the rest, and can act on it. Shorter is better only while that stays true (W-6).

Each anti-pattern below names the question to answer, not a fix, because the fix depends on what the reader needs. Review text against the principles, not only the list. Add a new entry in its own PR when a symptom keeps recurring.

## Principles

- **WP1 The reader's question first.** Start with the subject and the main point; background follows for the reader who needs it.
- **WP2 Facts that change behaviour stay.** Constraints, failure conditions, units, ownership, lifetimes and the steps someone must take are content, not padding. Cut anything else before cutting these.
- **WP3 One home per explanation.** A detailed explanation lives where its subject lives: how code works in a comment beside that code, how a tool is used in its README, why a change was made in its PR. Elsewhere, repeat only what a reader needs without following the link.
- **WP4 Structure follows content.** Headings separate questions a reader looks up on their own, numbered lists hold steps or an order, bullet lists hold independent facts, tables compare the same things across cases. Connected prose is right for a causal explanation. Structure with nothing to hold is noise.
- **WP5 Docs describe the system as it is.** A README or comment says how the system behaves and how to operate it. How it got there (what changed, what was tried, what a review found) belongs in the PR or the implementation notes. No written text refers to the conversation that produced it: no "we discussed", "as agreed", "you asked".
- **WP6 One name per thing.** Pick a term, say what it means once, and use only that term.
- **WP7 Established, suspected and proposed are distinguishable.** A reader can tell what was observed, what is believed but unconfirmed, and what is suggested as work.
- **WP8 Reasons are content when they guide use or maintenance.** A non-obvious reason a reader needs to avoid breaking something stays, whatever words introduce it. "Because" and "so that" are not a smell; an argument for a design choice a reader cannot act on is.

## Where content goes

| Content | Goes in |
| --- | --- |
| What a tool, mod or config does for its user, its keys and commands, how to install, upgrade or remove it | The README beside it |
| What a function, class, script or module promises its caller: inputs, outputs, units, effects, failure behaviour, ownership and lifetimes | Docstring, or the script's help |
| A reason or constraint tied to one line or block that the code cannot show | A code comment beside it |
| A constraint that makes a step necessary | Next to that step, in the README |
| When an agent takes on a task and the order of its work | A skill |
| What a change does and why, and what it leaves out | PR description |
| Decisions taken while implementing, what was tried, the checks run and their results, reviewer findings and how they were handled | Implementation notes |
| A change to agent instructions made because the user corrected an agent, and that correction | [Agent notes](agents/agent-notes.md) |
| Findings and takeaways from a survey of agent work | [Agent retro](agents/agent-retro.md) |

## Anti-patterns

| ID | Symptom | Breaks | Question to answer |
| --- | --- | --- | --- |
| W-1 | One paragraph or bullet answers several questions (what it is, how it behaves, why, how to maintain it), so a reader cannot find one answer without reading all of it | WP1, WP4 | Which questions does a reader look up on their own, and where does each answer start? |
| W-2 | A doc repeats a code comment or another doc, or names functions and handlers, and the copies drift | WP3 | Which file owns this explanation, and what must the other say without the link? |
| W-3 | A doc narrates a change ("now", "no longer", "is dropped", "was replaced", "after this PR"), or reads like implementation notes in the present tense, such as a description of what a user sees that explains internal protocol states or test steps | WP5 | What is true of the system once the change is forgotten? Would the intended reader's action or expectation change if this detail were removed? Steps the reader takes stay. |
| W-4 | Rules or an order packed into one sentence with nested brackets and semicolons | WP4 | Is this a list, a numbered order or a table? |
| W-5 | Headings, tables or bullets with nothing to separate, compare or list | WP4 | Does this structure make the content easier to find? |
| W-6 | Shortening drops a failure condition, scope, unit, number or step | WP2 | Can someone act correctly on the shortened text alone? |
| W-7 | The same thing goes by several names | WP6 | Which one term does this text use? |
| W-8 | An unconfirmed cause, or one task's choice, is stated as a general fact | WP5, WP7 | What supports this claim, and what is its actual scope? |
| W-9 | A comment or docstring repeats a type, a name or what the next line of code plainly does | WP2, WP4 | What constraint or consequence does this add beyond the code? |
| W-10 | Docs and skills must not rely on agent-instruction files (`AGENTS.md`, `CLAUDE.md`, `.opencode/rules.md`) as governing references; naming them as documentation subjects is fine | WP2, WP3 | Can the reader follow the doc or skill without agent instructions governing it? |

## Format

- Do not hard-wrap Markdown: one paragraph, list item or table row per line. Wrapped lines turn every edit into a diff of the lines around it and break when edited.
- A list item that needs a second paragraph or several facts becomes a heading with its own list.
- Link to the file or page that owns a value instead of copying a value the reader does not need on the spot. Keys, sizes and times the reader acts on stay in the text (WP2, WP3).

## Examples

Each example answers its entries' questions. It is not a template for every case.

### W-2: a rule repeated in context files

An agent instruction, a handoff skill and a tool skill each repeat the same test-resource permission. Find and reconcile every place that carries the rule, then give each responsibility one home: worker permissions in the handoff skill, tool lifecycle and cleanup in the tool skill. The agent instruction tells its reader to load the tool skill; the brief conveys the operative worker permissions. Elsewhere, keep only the instruction that reader needs to act.

### W-1, W-2, W-3 and W-4: a mod's README entry

From a mod's entry in a README:

> `session-picker`: Go to… on `Cmd+P`, in place of Herdr's `picker`. It lists agent sessions (tabs with an agent), each once with its space: **Active**, then **Needs you**; **Recent spaces**, the other sessions in the five spaces with a session you opened last (from `space-history`, leaving out the one you are in, whatever their sessions are doing), space by space; and **Recent agents**, the rest. Ziggity reports a status of its own, so its tabs are left out. A copy of the shipped `picker`. Ours: `sessions.js`, the section heads in `rows()` and `render()`, and the selection kept by row (`key()`, `at()`); the "earlier" fold is dropped.

The reader who wants the order, the reader who wants to know why a tab is missing, and the reader checking it after a Herdr upgrade all read the whole block. Rewritten, each question gets its own place, the function names stay in the code's comments, and the history goes:

> ### session-picker
>
> `Cmd+P` opens Go to…, which lists agent sessions, each once. A session is a tab with an agent in it; Ziggity reports a status of its own but is not an agent, so a tab with only Ziggity is not a session.
>
> The groups, top to bottom:
>
> 1. Active: an agent is working.
> 2. Needs you: an agent is waiting for you.
> 3. Recent spaces: sessions in the five spaces with a session that you opened last, except the one you are in.
> 4. Recent agents: every other session.
>
> After a Herdr update, compare `mods/picker/main.js` in the app's home with this copy.

### W-8: an unconfirmed cause

An `opencode mini` pane shows a worker's prompts and final replies but none of its tool calls. Only the symptom is established.

- States a guess as a fact: "Mini stops showing live steps when it attaches before the session's first turn."
- Keeps the layers apart: "One mini pane showed only the prompts and final replies of its worker's turns, while a second mini attached to the same session showed every step (confirmed by reading both panes). Why is not confirmed; attaching before the first turn was tried and showed every step."

### W-9: a comment that repeats the code

- Repeats the code: `# Pass --no-parent to hc run.`
- Gives the reason the code cannot show: `# --no-parent: the worker must outlive the coordinator's terminal.`
