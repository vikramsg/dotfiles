# Review focus

Check these first when reviewing a change, your own or someone else's.

- Coding: check changed code and tests against the principles in [.agents/skills/coding/SKILL.md](.agents/skills/coding/SKILL.md), [docs/anti-patterns.md](docs/anti-patterns.md) and, for Python, [docs/python-anti-patterns.md](docs/python-anti-patterns.md).
- Layering: outer layers call inner ones; IO and settings only at entry points. Tools, their config and their services sit where [AGENTS.md](AGENTS.md) says (`bin/<tool>/`, `<tool>/`, `lch/config.toml`, the root `justfile`).
- Patterns: does it follow the surrounding code and the repo's other tools, or invent a new pattern?
- Writing: can a reader who has only the comment, doc or PR description and its links follow it? Check changed text against [docs/writing.md](docs/writing.md).
- Reader usefulness: Judge documentation, docstrings and comments by their usefulness to the intended reader, not their coverage of the implementation. Flag implementation notes disguised as documentation, even when technically accurate.
- Principles: use [stick-to-your-principles](skills/principles/references/stick-to-your-principles.md) to check whether this change follows the applicable mapped principles.
