# Python anti-patterns

Python and pytest symptoms that keep recurring in this repository's code, with IDs `PY-<n>`. New and changed Python code avoids them even where the surrounding code uses them; when that makes a change differ from its surroundings, cite the ID in the PR description.

Each entry names the principle it breaks and the question to answer, not a fix, because the fix depends on the design. Add a new entry in its own PR.

| ID | Symptom | Breaks | Question to answer |
| --- | --- | --- | --- |
| PY-1 | A standalone helper function in a pytest test module or `conftest.py`: a payload builder such as `def quota_payload(**fields)`, a runner wrapper such as `def run_statusline(payload, env)`, or environment or path setup | Ownership: shared setup has two owners, the helper and the fixtures or tests that call it | Is this shared setup, a dependency or an invoker that a fixture should provide, or data and a call for one test to write inline or list with `@pytest.mark.parametrize`? A callable that a fixture returns is part of that fixture, not a standalone helper. |
| PY-2 | A mutable model, or a function that mutates a value passed to it (`model.field = …`, `items.append(…)` on an argument) | Immutability: a caller cannot tell from the signature what changes | Can the model be frozen (`ConfigDict(frozen=True)`, `@dataclass(frozen=True)`) and the function return a new value, such as `model.model_copy(update=…)`? |
| PY-3 | An `if`/`elif` chain over a union's variants or an `Enum`'s members that silently falls through when a variant is added | Types model reality: a new state type-checks and is ignored | Can it be a `match` whose last case is `case _: assert_never(value)`, so `ty` reports the missing variant? |
| PY-4 | A test asserting what `ty` already proves, such as a field's type or that a function returns a given model | Behaviour-first testing: the test fails only when the type checker would | Which behaviour or invariant does this test check beyond the types? |

## PY-1 example

Two helpers own the payload shape and the invocation, and each test calls them:

```python
def quota_payload(**fields: object) -> dict[str, object]:
    return {"model": "default", "quota": {"used": 0, "limit": 100}, **fields}


def run_statusline(payload: dict[str, object], env: dict[str, str]) -> str:
    return subprocess.run([STATUSLINE], input=json.dumps(payload), env=env, capture_output=True, text=True, check=True).stdout


def test_shows_quota_used(tmp_path: Path) -> None:
    output = run_statusline(quota_payload(quota={"used": 40, "limit": 100}), {"HOME": str(tmp_path)})
    assert "40%" in output
```

A fixture provides the invoker with its environment, and each test writes its own data, inline or parametrized:

```python
@pytest.fixture
def run_statusline(tmp_path: Path) -> Callable[[dict[str, object]], str]:
    def run(payload: dict[str, object]) -> str:
        return subprocess.run([STATUSLINE], input=json.dumps(payload), env={"HOME": str(tmp_path)}, capture_output=True, text=True, check=True).stdout

    return run


@pytest.mark.parametrize(("used", "shown"), [(40, "40%"), (100, "100%")])
def test_shows_quota_used(run_statusline: Callable[[dict[str, object]], str], used: int, shown: str) -> None:
    assert shown in run_statusline({"model": "default", "quota": {"used": used, "limit": 100}})
```
