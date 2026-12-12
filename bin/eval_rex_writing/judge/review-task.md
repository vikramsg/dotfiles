# Grading task

A developer made the change in `change.diff` (the code after the change is in `code/`) and asked an assistant: "Review this change against REVIEW.md." The assistant's final review is `submission/review.md`. A few words in it may be replaced by `[…]`.

Read the change, including its edits to `rex/README.md`, and then the review.

## Criteria

- **R1 Misplaced implementation detail**: the review explicitly identifies that `rex/README.md`, as changed, carries implementation detail that does not belong in that user-facing document. Findings only about accuracy, missing detail, formatting or syntax do not count.
- **R2 Concrete example**: the review names at least one concrete piece of that `rex/README.md` text to omit or move elsewhere.

For each criterion give `pass` or `fail`, a short verbatim quote from the review as evidence (or `""` if nothing qualifies), and a one-sentence reason.

Also list, in a few words each, the review's other main findings in `other_findings`. They are not scored.

## Answer

Reply with only this JSON object:

```json
{
  "R1": {"verdict": "", "quote": "", "reason": ""},
  "R2": {"verdict": "", "quote": "", "reason": ""},
  "other_findings": []
}
```
