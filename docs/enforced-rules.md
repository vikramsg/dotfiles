# Enforced Markdown rules

Run `just lint-markdown-docs` from the repository. The same check runs on pull requests.

| Rule | What it prevents | Enforced by |
| --- | --- | --- |
| Only `AGENTS.md`, `REVIEW.md`, `SKILL.md`, and `README.md` may link to other Markdown docs in the repository. Same-page fragments and external links are allowed. | Reference docs that send readers to other docs for required context. | `just lint-markdown-docs` (`doc-hierarchy`) |
| `SKILL.md` may not link to a README. | Skills that depend on user-facing documentation to complete their workflows. | `just lint-markdown-docs` (`skill-readme`) |
| Skills and their references may not link to or cite another skill's internal files. | Workflows that break when another skill changes its layout or implementation. | `just lint-markdown-docs` (`cross-skill`) |
| Local Markdown links must point to a file or directory in the Git checkout. | Links that stop working after a file is renamed, removed, or left untracked. | `just lint-markdown-docs` (`broken-link`) |
