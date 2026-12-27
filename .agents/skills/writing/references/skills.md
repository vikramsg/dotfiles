# Writing skills

A skill is read by an agent deciding what to do: whether to load the skill, which workflow to follow and in what order. This recipe covers `SKILL.md`, its frontmatter `description` and the files under its `references/`. The shared rules are in [docs/writing.md](../../../../docs/writing.md).

## Where a skill lives

- `skills/`: global skills, linked into `~/.config/opencode/skills/` and loaded in any repository. They name no path, tool or workflow of this repository.
- `.agents/skills/`: skills for working on this repository.

## Layering

- `SKILL.md` is the only file that holds the order of the work and routes into the references. Only it points to sections of a reference.
- A reference stands on its own. It never sends its reader to the skill that loads it, a sibling reference or an `AGENTS.md`: no link to them, no "see the skill" and no step number of the skill's `SKILL.md`. A reader who opens only the reference can act on it. A reference about writing skills or `AGENTS.md` files still names them as its subject.
- A workflow that combines steps of `SKILL.md` with sections of a reference is an ordered list in `SKILL.md`, with a link to each reference section it uses.
- A skill that wraps a CLI or helper script says when to run each command and how to act on its output and refusals. The CLI README owns caller-facing usage, inputs, outputs, observable behaviour and refusals; the skill links to it for that contract. Internal steps, state-file layouts and API calls belong in code and in comments beside the relevant code.

## Other skills

Name another skill to load it, for example "load the `herdr` skill and drive the pane as it describes". Never give a path into another skill's files, such as its scripts, CLI or the records it keeps: they are that skill's internals and move without notice.

## Triggers

- Write the `description` and every "use when" from the request as the user gave it. Do not add a condition the user did not state: an agent follows the condition literally and skips the skill or workflow when its case does not match.
- When one workflow is the default, say so in plain words.

## Variants

A recipe, mode or table row must do something different from the others: other inputs, other steps or another way to judge the result. Two that differ only by a value are one workflow with a parameter. Apply this to proposals made in chat as well.

## Facts

For every field, config key, flag or command the text relies on, read the code that writes its value and the code that reads it, not only its definition. A schema says what can be set, not what a program reads; a flag can be ignored by the caller that builds the command.

## Check before done

Read the skill as an agent given a realistic request that does not name the workflow, such as "deploy" or "hand this to a worker". The `description` must make it load the skill, the routing in `SKILL.md` must pick the intended workflow, and the steps must produce the intended plan without further prompting.
