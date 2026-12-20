---
name: coding
description: >-
  Use by default before designing, writing, editing or reviewing code or tests in this repository that are intended for merging or deploying.
  Holds the core principles and scope for how we create software.
metadata:
  inspired_by: https://github.com/jamesward/skills/blob/main/skills/zen-of-james/SKILL.md
---

# Coding

## Core Principles

- **P1 Ownership.** Every value, rule and responsibility has one owner: a model, a function, the settings or a layer. Find the existing owner before adding one. No layers that only forward, no abstractions nothing needs yet, and no timeout, cache or retry without a stated requirement named next to it.
- **P2 Types model reality.** Parse and validate external input once at the boundary. Pass domain types inward instead of raw input, loose fields or structure hidden in primitives. Encode alternatives as variants rather than boolean flags and handle closed sets exhaustively. Keep values valid only together in one type instead of guarding separate parameters. Use optional fields only for independent absence. Do not duplicate state alongside the object that owns it.
- **P3 Explicit inputs, immutability and effects.** A reader sees what a function depends on, what it changes and which changes succeed or fail together. Prefer pure functions and immutable values; pass side-effecting dependencies in instead of patching globals. A late or stale result cannot overwrite newer state. The code that opens a file, process, connection or stream releases it after success, failure and cancellation.
- **P4 Behaviour-first testing.** Use the test onion, innermost first: types, pure unit tests, fake-backed integration tests, real-service tests. Tests check behaviour and invariants with plain boolean assertions, never that recently changed text, labels or presentation are present, and never what the type checker proves. A copy-only or cosmetic change may add no test.
- **P5 Description matches meaning.** Names, docstrings, comments and docs change in the same change as the meaning they describe.

## Scope

- Applies to new and changed code, even where the surrounding code breaks it; unrelated files are not swept.
- When following it makes a change differ from its surroundings, cite the principle or anti-pattern ID in the PR description.
- When ownership or the right type is unclear, raise it before writing code instead of picking a fix.
- Loading this skill grants no authority to deploy, install or edit the live configuration.

## Anti-patterns

| Read | When |
| --- | --- |
| [docs/anti-patterns.md](../../../docs/anti-patterns.md) | Always: cross-language anti-patterns `AP-*` and worked examples |
| [docs/python-anti-patterns.md](../../../docs/python-anti-patterns.md) | The change touches Python code or pytest tests: `PY-*` |
