# Writing

Rules for everything written into this repository or onto GitHub: READMEs and other docs, skills, code comments and docstrings, PR descriptions and implementation notes.

A reader arrives later with only the text and its links, looking for one answer: what a tool does, which key does something, what to check after an upgrade. The text is good when they find that answer without reading the rest, and can act on it. Shorter is better only while that stays true (W-6).

Each anti-pattern below names the question to answer, not a fix, because the fix depends on what the reader needs. Add a new entry in its own PR when a symptom keeps recurring.

## Principles

- **WP1 The reader's question first.** Start with the subject and the main point; background follows for the reader who needs it.
- **WP2 Facts that change behaviour stay.** Constraints, failure conditions, units, ownership, lifetimes and the steps someone must take are content, not padding. Cut anything else before cutting these.
- **WP3 One home per explanation.** A detailed explanation lives where its subject lives: how code works in a comment beside that code, how a tool is used in its README, why a change was made in its PR. Elsewhere, repeat only what a reader needs without following the link.
- **WP4 Structure follows content.** Headings separate questions a reader looks up on their own, numbered lists hold steps or an order, bullet lists hold independent facts, tables compare the same things across cases. Connected prose is right for a causal explanation. Structure with nothing to hold is noise.
- **WP5 Docs describe the system as it is.** A README or comment says how the system behaves and how to operate it. How it got there (what changed, what was tried, what a review found) belongs in the PR or the implementation notes.
- **WP6 One name per thing.** Pick a term, say what it means once, and use only that term.

## Where content goes

| Content | Goes in |
| --- | --- |
| What a tool, mod or config does for its user, its keys and commands, how to install, upgrade or remove it | The README beside it |
| How a piece of code works: which function does what, why a line is the way it is | A code comment beside that code |
| A constraint that makes a step necessary | Next to that step, in the README |
| Why a change was made, what was dropped or tried, how it was tested, review findings | PR description, implementation notes |

## Anti-patterns

| ID | Symptom | Breaks | Question to answer |
| --- | --- | --- | --- |
| W-1 | One paragraph or bullet answers several questions (what it is, how it behaves, why, how to maintain it), so a reader cannot find one answer without reading all of it | WP1, WP4 | Which questions does a reader look up on their own, and where does each answer start? |
| W-2 | A doc repeats a code comment or another doc, or names functions and handlers, and the copies drift | WP3 | Which file owns this explanation, and what must the other say without the link? |
| W-3 | A doc narrates a change: "now", "no longer", "is dropped", "was replaced", "after this PR" | WP5 | What is true of the system once the change is forgotten? |
| W-4 | Rules or an order packed into one sentence with nested brackets and semicolons | WP4 | Is this a list, a numbered order or a table? |
| W-5 | Headings, tables or bullets with nothing to separate, compare or list | WP4 | Does this structure make the content easier to find? |
| W-6 | Shortening drops a failure condition, scope, unit, number or step | WP2 | Can someone act correctly on the shortened text alone? |
| W-7 | The same thing goes by several names | WP6 | Which one term does this text use? |

## Format

- Do not hard-wrap Markdown: one paragraph, list item or table row per line. Wrapped lines turn every edit into a diff of the lines around it and break when edited.
- A list item that needs a second paragraph or several facts becomes a heading with its own list.
- Link to the file or page that owns a value instead of copying a value the reader does not need on the spot. Keys, sizes and times the reader acts on stay in the text (WP2, WP3).

## Example

W-1, W-2, W-3 and W-4 together, from a mod's entry in a README:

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
