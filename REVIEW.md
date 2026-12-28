# Review focus

Check these first when reviewing a change, your own or someone else's.

- Coding: check changed code and tests against the principles in [.agents/skills/coding/SKILL.md](.agents/skills/coding/SKILL.md), [docs/anti-patterns.md](docs/anti-patterns.md) and, for Python, [docs/python-patterns.md](docs/python-patterns.md).
- Tests: When reporting a bug, check whether existing tests expect the incorrect behaviour. If so, point out those assertions and explain what they should expect instead. Request new tests only for behaviour not already covered.
- Layering: outer layers call inner ones; IO and settings only at entry points. Tools, their config and their services sit where [AGENTS.md](AGENTS.md) says (`bin/<tool>/`, `<tool>/`, `lch/config.toml`, the root `justfile`).
- Patterns: follow surrounding code and the repo's other tools except where they break the coding or Python guides above. Bring changed code into line with the guides instead of copying drift.
- Writing: read changed docs, help text and open PR descriptions in full as a first-time reader with no knowledge of this PR, not only as diff hunks. Check against [docs/writing.md](docs/writing.md).
- Documentation audience: check each changed doc for what its intended reader needs. User guides should explain how to use the tool and what to expect, including any behavior users rely on, without making them learn how the components work together internally. If a passage serves maintainers rather than users, cite it in the review and recommend moving it to developer documentation.
- Documentation duplication: compare changed README, AGENTS.md and other reference doc passages with the relevant implementation and code comments. Flag passages that restate what the code defines or its comments explain without adding guidance the intended reader needs. Cite the duplicated passage and its source, and recommend removing the passage, shortening it to what the reader needs, or replacing it with a link to the authoritative code.
