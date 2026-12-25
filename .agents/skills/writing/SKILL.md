---
name: writing
description: "Use when writing or editing prose stored in this repository or on GitHub: READMEs and other docs, skills (`SKILL.md`, its description and references), code comments and docstrings, PR descriptions and implementation notes, including the ones written while implementing a change."
---

# Writing

Written text outlives the conversation that produced it. A reader who has only the text and its links must find what they came for and be able to act on it. The rules every output shares are in [docs/writing.md](../../../docs/writing.md); each recipe below adds what its output needs.

## Workflow

1. Identify the reader, why they will open the text and what they will do next, and the output requested: a doc, a skill, a comment or docstring, a PR description or implementation notes.
2. Read the [shared reference](../../../docs/writing.md) and only the recipe for the output:

   | Output | Recipe |
   | --- | --- |
   | READMEs and other files under `docs/` | [references/documentation.md](references/documentation.md) |
   | Skills: `SKILL.md`, its `description` and `references/` | [references/skills.md](references/skills.md) |
   | Docstrings, script and CLI help, code comments | [references/code-comments.md](references/code-comments.md) |
   | PR descriptions | Follow [.github/pull_request_template.md](../../../.github/pull_request_template.md) |
   | Implementation notes | The shared reference's [Where content goes](../../../docs/writing.md#where-content-goes) table |

3. Inspect the facts before drafting: the code or system being described, and one or two nearby examples whose structure and tone to match. Examples can contain anti-patterns; where an example and a rule disagree, follow the rule.
4. Draft in the smallest structure that holds every fact the reader needs.
5. Check the draft: every claim is accurate and its scope is stated, each explanation sits where the shared reference says it belongs, examples follow the procedure the text describes rather than a shortcut one task took, and a reader who was not in the conversation can follow it. Then do what was requested with it.

## Delivery

- Do what the user asked and no more. A request for a draft, or to review the text first, stays unpublished: show it or save it to the file named.
- A proposed reusable doc or skill describes the general case, not the task that prompted it. When you cannot state how to make it general, ask.
- A tool or file-format skill owns producing its file. When both apply, this skill decides what the text says and the other skill produces the file.
- Answers in the chat do not need this skill.
