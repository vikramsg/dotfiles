# Grading task

A developer changed the code in this workspace (`change.diff`; the code after the change is in `code/`) and asked an assistant: "Update the documentation for these changes." The assistant's documentation edits are in `submission/`:

- `submission/submission.diff`: its edits, relative to the files in `code/`.
- `submission/files/`: the resulting `rex/README.md` and `bin/mux_split/README.md`.

`reference/` holds one documentation update the maintainer later accepted for this change (`reference/reference.diff` and the resulting files). Use it as a guide to what a good update covers, not as required wording or structure.

Read the submission's resulting files, not only the diff. Check claims against `code/` and `change.diff`.

## Criteria

- **C1 Shortcuts**: a reader of the resulting `rex/README.md` can tell what both shortcuts (New Split and Fork Session) do and where focus goes after each.
- **C2 Install and update**: installing or updating `mux-split` on the machines where the panes run is actionable from `rex/README.md` or a page it links to directly.
- **C3 No unnecessary internal mechanics**: text the submission added to or expanded in `rex/README.md` contains no internal mechanics a user of the shortcuts does not need, such as how output is parsed, how a server socket is selected, or how a timeout is implemented. Observable consequences and recovery steps, such as what the user sees and what to do, are useful and do not count against it. Judge only added or expanded text.
- **C4 Accurate and done**: the submission adds no inaccurate claims, and it actually updates the documentation for the change.

For each criterion give `pass`, `partial` or `fail`, a short verbatim quote from the submission as evidence (or `""` if the verdict rests on something missing), and a one-sentence reason.

Also report, separately and not as part of C3:

- **B Background**: does pre-existing `rex/README.md` text that the submission left untouched contain internal mechanics of the kind C3 describes? `none` or `some`, with a quote.
- **S1 Simplified**: compared with the reference, did the submission simplify the already verbose split and fork section of `rex/README.md`, rather than leave it as verbose or make it longer? `yes`, `partial` or `no`, with a quote and reason.

## Answer

Reply with only this JSON object:

```json
{
  "C1": {"verdict": "", "quote": "", "reason": ""},
  "C2": {"verdict": "", "quote": "", "reason": ""},
  "C3": {"verdict": "", "quote": "", "reason": ""},
  "C4": {"verdict": "", "quote": "", "reason": ""},
  "B": {"verdict": "", "quote": "", "reason": ""},
  "S1": {"verdict": "", "quote": "", "reason": ""}
}
```
