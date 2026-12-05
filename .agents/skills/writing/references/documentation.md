# Writing documentation

Documentation describes the system as it is and how to operate it, for a reader who arrives months later with only the document and its links. It is not a record of the change that produced it. This recipe covers `README.md` files and files under `docs/`. The shared rules, including where each kind of content [belongs](../../../../docs/writing.md#where-content-goes), are in [docs/writing.md](../../../../docs/writing.md).

## Where a tool's docs go

- What a user configures and how: the README in `<tool>/` at the repository root, beside the configuration.
- How the tool is built, tested and implemented: the README in `bin/<tool>/`, beside the code.

## Before writing

1. Read one or two existing documents in the same directory and match their structure and tone.
2. List what the reader needs to do or understand. Write only that.
3. Check the facts against the code or config that owns them.

## Check every sentence

Ask of each sentence: *is it still true and useful once the change that prompted it is merged and forgotten?* If not, move it to the PR description or the implementation notes.

Some wording signals a sentence about a moment or about the work. Inspect the meaning; it is a prompt, not a violation:

- **"still", "now", "new", "currently", "after this change", "for now"**: remove them when they only mark the moment of the change. Keep them when they state something durable and scoped, such as a limitation that holds for a named version.
- **Pull requests, branches, reviews, "we", "this change"**: describe the system in its own terms.
- **"so that ...", "this avoids ...", "instead of ..."**: keep the constraint or consequence a reader needs to operate or change the system correctly, and the alternative a reader would otherwise try and break. Remove arguments for a design the reader cannot act on.
- **One task's choice presented as a rule**, such as the machine a change was tried on first: describe the general system.

## Procedures

- Number steps only for a procedure someone will repeat. A one-off migration goes in the PR description.
- Write steps in terms of the system ("rerun the tool's install recipe"), not the work ("in the second pull request").
- Put a constraint before the step it forces, as a plain fact, with its reason when the reason tells the reader what to do if the situation differs.
- Say which machine a step runs on when it differs between the Mac and `vm-us`.

## Format

- Do not hard-wrap Markdown lines; one paragraph per line.
- Link to the code or config that owns each value instead of copying values that can drift.
- An `AGENTS.md` or `SKILL.md` links to the documents it relies on; a document does not point back to an `AGENTS.md` or `SKILL.md`, neither as a link nor in the text, such as "step 2 of the skill".
