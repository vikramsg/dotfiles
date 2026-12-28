# Python patterns

Conventions for Python code and pytest tests. See the [cross-language anti-patterns](anti-patterns.md) for ownership, boundaries and effects.

## Domain models

- Use Pydantic for domain models and boundary parsing. Parse external inputs at the boundary and pass the resulting domain models inward.
- Give structured domain data named, typed fields rather than representing it with `dict`, `tuple`, `Any`, `object` or `cast`.
- Avoid `RootModel` and single-member wrappers unless they add invariants or domain semantics.
- Keep external serialization formats at the final boundary that requires them.

## Functions and classes

- Put all imports at the top of the module.
- Do not define nested functions.
- Prefix private helpers with `_` and place them before public functions. Importing a helper from a test does not make it public.
- Give public functions docstrings.
- Pass IO dependencies explicitly and name the effect in the function name.
- Add a function when it owns a distinct responsibility, such as a pure transformation or calculation, a real branch, an IO operation, shared production logic or a separate step in an already-complex function. A distinct responsibility can have just one caller.
- Name the concrete thing the function creates or transforms. Avoid vague `build_*` and `normalize_*` names.
- Reserve classes for Pydantic data models, framework patterns, or objects that own mutable state or an external resource lifecycle. A `@dataclass(frozen=True)` that bundles injected dependencies to group workflow methods is still a function bag ([AP-20](anti-patterns.md)). Use plain functions that take their dependencies as explicit inputs.

## Tests

- Put tests at the top of the module and fixtures at the bottom, never above or between tests (PY-2).
- Structure every test with `# GIVEN`, `# WHEN` and `# THEN`, keeping test-specific preconditions visible in `# GIVEN` rather than hiding them in one-off fixtures (PY-3).
- Mirror production paths in test filenames.
- Reuse shared setup through fixtures ([PY-1](#py-1-example)). Return concrete data, models or files rather than callables.
- Put fixtures shared across test modules in their nearest common `conftest.py`. Let pytest discover that file; never import it.
- Put a fake used by one test module in that module below the tests. Put shared fakes in `fakes.py` in the nearest common test package. See [AP-13](anti-patterns.md) for dependency replacement in tests.
- Add tests for new logic and bug regressions. Type- or representation-only refactors need no new tests when existing tests cover the affected behaviour.
- When a refactor breaks behaviour, fix the code rather than changing assertions to match it. Delete an assertion only when it checked an internal detail that changed.
- Do not assert `isinstance` on declared fields or assert on logs, comments, docstrings or implementation text.
- Skip tests that only re-check Pydantic's default validation or serialization on models without custom parsing or invariants. Test caller-visible serialization contracts, such as the JSON a CLI emits.

## Python anti-patterns

| ID | Symptom | Breaks | Question to answer |
| --- | --- | --- | --- |
| PY-1 | Helper functions in a pytest test module or `conftest.py` that build test payloads, wrap the call under test, or prepare environment or paths, including a fixture that returns such a helper as a callable | Explicit inputs, behaviour-first testing | Which fixture should provide this shared setup or dependency, so the test signature declares what it uses, and do the data and the call under test belong inline in the test or in `@pytest.mark.parametrize`? |
| PY-2 | Fixtures precede or interrupt tests, or shared fixtures live in a test module | Behaviour-first testing | Can readers scan the tests together and find shared setup without opening another test module? |
| PY-3 | Unmarked test phases or setup hidden in a one-off fixture | Explicit inputs, behaviour-first testing | Can readers identify the preconditions, action and expected result without leaving the test? |

### PY-1 example

Two helpers own the payload shape and the call under test, and each test goes through them:

```python
def order_payload(**fields: object) -> dict[str, object]:
    return {"sku": "default", "quantity": 1, **fields}


def run_cli(payload: dict[str, object], env: dict[str, str]) -> str:
    return subprocess.run([CLI], input=json.dumps(payload), env=env, capture_output=True, text=True, check=True).stdout


def test_reports_quantity(tmp_path: Path) -> None:
    output = run_cli(order_payload(quantity=3), {"HOME": str(tmp_path)})
    assert output.strip() == "3 items"
```

A fixture below the test provides the shared environment. The test defines its own payload and invokes the CLI directly:

```python
@pytest.mark.parametrize(("quantity", "shown"), [(1, "1 item"), (3, "3 items")])
def test_reports_quantity(cli_env: dict[str, str], quantity: int, shown: str) -> None:
    # GIVEN
    payload = {"sku": "default", "quantity": quantity}

    # WHEN
    result = subprocess.run(
        [CLI], input=json.dumps(payload), env=cli_env, capture_output=True, text=True, check=True
    )

    # THEN
    assert result.stdout.strip() == shown


@pytest.fixture
def cli_env(tmp_path: Path) -> dict[str, str]:
    return {"HOME": str(tmp_path)}
```
