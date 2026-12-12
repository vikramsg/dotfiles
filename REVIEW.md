# Review focus

Check these first when reviewing a change, your own or someone else's.

- Coding: check changed code and tests against the principles in [.agents/skills/coding/SKILL.md](.agents/skills/coding/SKILL.md), [docs/anti-patterns.md](docs/anti-patterns.md) and, for Python, [docs/python-anti-patterns.md](docs/python-anti-patterns.md).
- Tests: for each behavioral defect, read the relevant assertions, even if the tests pass. If a test expects the faulty behavior, cite it in the same finding and say what it should assert instead. Ask for regression coverage for any distinct failure the corrected assertion would not catch.
- Layering: outer layers call inner ones; IO and settings only at entry points. Tools, their config and their services sit where [AGENTS.md](AGENTS.md) says (`bin/<tool>/`, `<tool>/`, `lch/config.toml`, the root `justfile`).
- Patterns: does it follow the surrounding code and the repo's other tools, or invent a new pattern?
- Writing: can a reader who has only the comment, doc or PR description and its links follow it? Check changed text against [docs/writing.md](docs/writing.md).
- Documentation audience: check each changed doc for what its intended reader needs. User guides should explain how to use the tool and what to expect, including any behavior users rely on, without making them learn how the components work together internally. If a passage serves maintainers rather than users, cite it in the review and recommend moving it to developer documentation.
