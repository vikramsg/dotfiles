# Review focus

Check these first when reviewing a change, your own or someone else's.

- Coding: check changed code and tests against the principles in [.agents/skills/coding/SKILL.md](.agents/skills/coding/SKILL.md), [docs/anti-patterns.md](docs/anti-patterns.md) and, for Python, [docs/python-patterns.md](docs/python-patterns.md).
- Simplification: judge simplifications and overhauls against what the user needs. Flag unnecessary code or doc sections moved rather than removed, even when prior behaviour is preserved.
- Ownership: flag [dependency-bag classes (AP-20)](docs/anti-patterns.md) and code that reaches into another tool's private schema. Ask which tool owns the data and what interface it exposes.
- Tests: When reporting a bug, check whether existing tests expect the incorrect behaviour. If so, point out those assertions and explain what they should expect instead. Request new tests only for behaviour not already covered.
- Layering: outer layers call inner ones; IO and settings only at entry points. Tools, their config and their services sit where [AGENTS.md](AGENTS.md) says (`bin/<tool>/`, `<tool>/`, `lch/config.toml`, the root `justfile`).
- Patterns: follow surrounding code and the repo's other tools except where they break the coding or Python guides above. Bring changed code into line with the guides instead of copying drift.
- Writing: read changed docs, help text and open PR descriptions in full as a first-time reader with no knowledge of this PR, not only as diff hunks. Check against [docs/writing.md](docs/writing.md).
- Documentation audience: check each changed doc for what its intended reader needs. User guides explain how to use the tool and what to expect, without internal mechanics, test-run narratives, or defensive caveats. Flag and cut over-explained prose or implementation notes—even when copying existing bloat in the file—rather than asking authors to add extra disclaimers.
- Documentation duplication: compare changed README, AGENTS.md and other reference doc passages with the relevant implementation and code comments. Flag passages that restate what the code defines or its comments explain without adding guidance the intended reader needs. Cite the duplicated passage and its source, and recommend removing the passage, shortening it to what the reader needs, or replacing it with a link to the authoritative code.
