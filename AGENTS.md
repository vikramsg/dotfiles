## Before editing

Read every guide that applies before your first edit or command:

| When | Read |
| --- | --- |
| Making any repo change (unless asked otherwise) | `handoff` skill |
| Designing, writing, editing or reviewing code or tests | `coding` skill, [docs/anti-patterns.md](docs/anti-patterns.md) |
| Touching Python code or pytest tests | [docs/python-patterns.md](docs/python-patterns.md) |
| Writing, editing or reviewing prose, comments, docstrings, PRs or agent guidance | `writing` skill, [docs/writing.md](docs/writing.md) |
| Working on `herdr-app/` | `herdr-app` skill |

## Principles

- **Simplicity:** Keep only guards, flags, layers and abstractions that serve a stated requirement or observed failure. Rely on the existing check or tool owner, and narrow accepted inputs or add failure conditions only when required. When simplifying or overhauling, read the code and docs cold—question whether existing features, backends, fallbacks, retries and doc sections are still needed instead of rearranging them. Propose what to delete first (getting approval before removing supported behaviour unless already asked).
- **Fix root causes, not symptoms:** When a check, tool, or reviewer flags a problem, fix the underlying boundary or interface instead of adding a workaround that silences it. Never weaken, suppress, or bypass a check that catches a real defect; to resolve a finding, change shared tool configuration only when a rule false-positives on required safe behavior or blocks a standard layout.
- **No unasked compatibility:** Add backward compatibility, migrations or legacy fallbacks only when explicitly asked.
- **Concise user docs:** Keep READMEs and user guides to how to use the tool. Do not write implementation notes, internal mechanics, log traces, or defensive caveats into committed docs, and do not copy bloat already in the file. Delete passages contradicted by code changes.
- **Corrections are classes of defect:** When corrected, find and fix every instance of the defect class in the change. Log context-doc changes in [docs/agents/](docs/agents/).

## Rules

- **Config:** Edit settings in this repo. Check symlinked home-directory paths only to debug broken links.
- **Layout:** Custom tools live in `bin/<tool>/` (code, build files, `justfile`, tests and implementation docs); user config and docs live in `<tool>/`. The root `justfile` only links config and delegates to `bin/<tool>/justfile`.
- **Persistent services:** For services and watchers that run inside Rex, prefer the owning Rex server's APIs and sessions. Declare other persistent services in `lch/config.toml`.
- **Skills:** Global agent skills go in `skills/` without repo-specific paths, tools or workflows. Repo-only skills go in `.agents/skills/`.
- **Standalone Python scripts:** Run via `uv` with `#!/usr/bin/env -S uv run --no-project --script` and inline `# /// script` metadata.
- **Justfiles:** Use `$VAR` for shell variables, `$(...)` for command substitution and `{{...}}` for `just` interpolation. Never use `$$VAR`.
- **Companion repos:** Use the `handoff` skill to work on `@vikramsg/evals` (`vikramsg/evals`) against `../evals`, the sibling of the primary dotfiles checkout.
- **PRs:** Never commit or push directly to `main`. PR titles use Conventional Commits (`type(scope): summary` or `type: summary`) without `!`. Use `gh stack` to stack PRs. Never open or suggest issues or PRs in other repos except managed companion repos.

## Workflow

- **Default monitoring:** Monitor and triage CI checks for PRs you own without waiting for instructions.
- **Pre-finish self-check:** Before finishing, inspect your full diff (read past truncated output) against the request and applicable guides. Cut any speculative guard, lock, fallback or abstraction not tied to a stated requirement or observed failure—including ones suggested during review—and fix any drift in tests, error paths or public contracts.
