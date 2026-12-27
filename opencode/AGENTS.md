## OpenCode hygiene

NEVER switch to a different worktree unless asked.
I am launching you from a workspace because I want to follow code changes.
By changing to a worktree in a different location you are making it harder to work.
- In replies, link every PR, issue, commit or other web page by its full URL, never only by its number, ID or title.

## Plans

If the user asks for a plan as a file, always put in `.agents/plans/`.

Maintain implementation notes in a markdown file and at the end add a section for what I should look for in a review.
- Put the notes in .agents/implementation-notes/ 
- Write every decision you took that we did not already agree on
    - Separate out each decision as a separate list item with sublist on decision, why and where in code you took it
- Write every single decision that requires a review. 
- Also write every change I asked for during implementation that is not in the agreed plan.
- Tag every decision with its source:
    - `agent`: you decided it on your own
    - `user`: I asked for it during implementation
- End the notes with what I should look for in review.

Use this template:

```markdown
## Decisions

- <Short title of the decision>
    - Decision: <what was done>
    - Why: <reason>
    - Where: <file:line or module>
    - Source: agent | user
    - Origin: <only for user: one line on what was asked>
<newline>
- <Next decision>




