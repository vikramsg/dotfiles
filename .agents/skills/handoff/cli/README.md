# Handoff CLI

`handoff.py` runs every mechanical step of the [handoff skill](../SKILL.md); the skill says when to run each command. It is a uv script with no dependencies: run it directly, or with `uv run --no-project --script handoff.py`.

## Checks

From this folder:

```sh
just check
```

It runs `ruff format --check`, `ruff check`, `ty check` and `pytest` with the development tools in `pyproject.toml` and `uv.lock`. That project is not a member of the repository's uv workspace, and nothing in CI runs it.

## Tests

`tests/test_handoff.py` runs `handoff.py` as a subprocess in a real git repository with a bare `origin`, with `HOME` in pytest's temporary folder. The fakes in `tests/fakes/` (`hc`, `opencode`, `gh`, `rex`) come first on `PATH`. Each keeps its state as JSON in `$FAKE_STATE` and appends every call it receives to `calls.jsonl` there, so a test sets up a scenario by writing JSON and checks the effects by reading it back.

When the CLI calls a new endpoint or subcommand, add it to the matching fake; a fake fails on anything it does not know.
