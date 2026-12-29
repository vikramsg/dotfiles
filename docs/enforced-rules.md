# Enforced rules

Run `just lint-markdown-docs` from the repository root. It scans tracked Markdown outside `.archive/`. For Python, run `just check-scripts` from the root for `scripts/` and `tests/unit/scripts/`, or `just check` in `.agents/skills/handoff/cli/` or the Python tool's `bin/<tool>/` directory. Tach runs in projects with a `tach.toml`; the handoff-specific ast-grep rules are scoped below.

| Rule / Anti-pattern | What it prevents | Enforced by |
| --- | --- | --- |
| Only `AGENTS.md`, `REVIEW.md`, `SKILL.md`, and `README.md` may link to other Markdown docs in the checkout. The repository's GitHub `main` and `HEAD` file URLs also count as checkout links. | Reference docs that send readers to other docs for required context. | `just lint-markdown-docs` (`doc-hierarchy`) |
| `SKILL.md` may not link to a README. | Skills that depend on user-facing documentation to complete their workflows. | `just lint-markdown-docs` (`skill-readme`) |
| Skills and their references may not link to or cite another skill's internal files. | Workflows that break when another skill changes its layout or implementation. | `just lint-markdown-docs` (`cross-skill`) |
| Local Markdown links must point to a file or directory in the Git checkout. | Links that stop working after a file is renamed, removed, or left untracked. | `just lint-markdown-docs` (`broken-link`) |
| Python formatting and lint | Inconsistent formatting, unused imports, blanket suppressions, excessive complexity and other violations of the enabled rules. | Ruff format and lint (`ALL` with configured ignores) |
| Python imports belong at the top level. | Late module imports and imports inside functions or other local scopes flagged by Ruff. | Ruff (`E402`, `PLC0415`) |
| Public functions and methods need docstrings outside the test-file exemption. | Public entry points without API documentation. | Ruff (`D102`, `D103`) |
| Python type checking, with all rules at error level | Incompatible arguments, assignments and return values; invalid attribute access and other type errors. | ty (`all = "error"`) |
| Configured module boundaries, dependencies and public interfaces, including type-only imports | Code outside declared modules, import cycles, undeclared or stale dependencies, and imports of names outside the declared interface. | `tach check` |
| No production module-scope value assignments outside `config.py` (AP-1); type definitions are allowed. | Clients, settings and other values with no explicit owner or input. | `scripts/lint/python/check.py` (`AP-1`) |
| Use `os.environ` and `os.getenv` only in `cli.py` or `config.py`. | Code that reads or changes the process environment outside its boundary. | `scripts/lint/python/check.py` (`environment-boundary`) |
| Define private top-level functions before public ones, excluding recognized pytest fixtures. | Private helpers interleaved with or below the public interface. | `scripts/lint/python/check.py` (`private-first`) |
| No extra top-level helpers in pytest test modules or `conftest.py`; fixtures must not return or yield callables (PY-1). | Setup and calls under test hidden behind helpers or callable fixtures. Pytest hooks are allowed in `conftest.py`. | `scripts/lint/python/check.py` (`PY-1`) |
| Define fixtures after all tests in the same pytest module (PY-2). | Fixtures that interrupt or precede the tests. | `scripts/lint/python/check.py` (`PY-2`) |
| No `isinstance(...)` calls in pytest assertion conditions. | Tests that check the shape of a value instead of its observable value or effect. | `scripts/lint/python/check.py` (`no-isinstance-assertion`) |
| Unused code, including production definitions referenced only from tests (AP-17). | Dead definitions left behind when callers are removed. | [`scripts/lint/python/check.py`](../scripts/lint/python/check.py) with Vulture (`AP-17`) |
| No nested Python function definitions. | Local function definitions that obscure dependencies or hide reusable operations. | ast-grep (`no-nested-functions`) |
| No `@dataclass` or `@dataclasses.dataclass` decorators. | Dataclasses used in place of domain models or explicit inputs. | ast-grep (`no-dataclasses`) |
| No `cast(...)` or `typing.cast(...)` calls. | Overriding the inferred type without validating the value. | ast-grep (`no-typing-cast`) |
| No `build_*` or `normalize_*` function names, including private variants. | Names that don't say what the function creates or changes. | ast-grep (`no-vague-function-names`) |
| No `#!/usr/bin/env python3` shebang in scanned Python files. | Executable Python scripts that bypass the `uv` environment. | ast-grep (`no-env-python3`) |
| No `monkeypatch.setattr`, `monkeypatch.setenv`, `monkeypatch.delenv`, `mock.patch`, `unittest.mock.patch`, or `from [unittest.]mock import patch` (AP-13). | Tests that swap functions, globals or environment variables instead of passing dependencies. | ast-grep (`no-monkeypatch`) |
| No `assert` statements inside `if` or `match` in `test_*` functions under `tests/` (AP-14). | Assertions that can be skipped or chosen at runtime. | ast-grep (`no-branch-assertions`) |
| `test_*` functions in pytest test files under `tests/` must contain `# GIVEN`, `# WHEN` and `# THEN` (PY-3). | Tests without visible labels for setup, action and expected result. | ast-grep (`test-phase-markers`) |
| No standalone functions in `src/handoff/models.py` (AP-8). | Standalone logic mixed into handoff's shared domain models. | ast-grep (`no-functions-in-models`) |
| Handoff production classes must declare a base list (partial check for AP-20). | Bare classes used to group stateless workflow methods. | ast-grep (`no-bare-classes`) |
| In handoff production code, import individual names from modules with a checked public interface. | Whole-module imports that hide individual name usage from Tach's interface check. | ast-grep ([`no-bare-module-imports`](../.agents/skills/handoff/cli/rules/no-bare-module-imports.yml)) |
