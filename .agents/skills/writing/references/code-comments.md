# Writing docstrings and code comments

A docstring is the contract a caller reads without opening the function. A comment records a reason the code cannot show. This recipe covers docstrings, script and CLI help, and code comments in every language here: Python, Swift, Go, JavaScript and TypeScript, Lua, shell and `justfile` recipes. The shared rules are in [docs/writing.md](../../../../docs/writing.md).

## Format

- Use the language's own form: a Python docstring after [PEP 257](https://peps.python.org/pep-0257/), a Go doc comment that starts with the name it documents, `///` in Swift, `/** */` in JavaScript and TypeScript, `--` in Lua, a `#` line above a `justfile` recipe, which `just --list` shows.
- Start with a one-line summary. Add detail after a blank line only when the reader needs it.
- Add a section such as `Args`, `Returns` or `Raises` only when it holds content the reader needs. Skip it when names and types say everything.
- Line length is the formatter's, such as the 120 columns the Python packages' `pyproject.toml` sets. The Markdown rule against hard-wrapping does not apply in code files.
- Do not restate what types, defaults or names already say. A unit, range, ownership rule or failure mode adds something.

## What a docstring owes the caller

Start with the summary line. Add a sentence only for an item below that the signature and names do not already answer, and delete any sentence that answers none of them:

- What it does and why it exists, when the name does not make that obvious.
- Units, ranges and meaning of inputs and outputs, including what `None`, empty and not-found mean.
- Edge cases handled on purpose and the ones deliberately rejected.
- How and when it fails, and whether that happens before any side effect or part-way through.
- Partial effects: what has been created, written or left running when a failure occurs.
- Ownership and lifetimes: what is kept, for how long, and who removes it.
- Where another program must agree with it, such as a path or format a second tool also reads.

A one-line docstring is right when that is the whole contract. A concept several functions use is explained once, where it is owned; the others name it and do not explain it again (W-2).

```python
def worktree_for(self, branch: str) -> Path:
    """`~/.herdr/worktrees/<repo>/<slug>`, where the Herdr app's New worktree dialog puts the branch.

    `<repo>` is the folder name of the main checkout. The slug matches the one the app computes, so this CLI and the
    app agree on a branch's folder.
    """
```

A private helper whose name and body say what it does needs no docstring. Add one when callers can get its contract wrong.

## Scripts and CLIs

A runnable script says what it does, what it changes (files, services, other machines), what it needs, and a usage line that can be copied. The usage line must match the options the script declares.

## Comments

A comment gives the reason next to code that would otherwise look arbitrary: a tool or app constraint, a choice between two correct options, where a number comes from, a case skipped on purpose, a behaviour the next editor must keep. It does not narrate the code, repeat a docstring or record that something changed. A decision the code and names make plain needs no comment (W-9).

```python
# --no-parent: the worker must outlive the coordinator's terminal.
argv = ["hc", "run", "--json", "--bg", "--no-parent", "--cwd", str(worktree), "--", "opencode", "mini", "--session"]
```

A patch to a vendored or upstream file marks its lines as this repository's, with the reason, so the next upgrade can tell them from upstream's.
