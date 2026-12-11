# Python anti-patterns

Python code avoids these anti-patterns in addition to those in [anti-patterns.md](anti-patterns.md). They apply the same way and break the principles P1–P4 listed there. When a change differs from its surroundings because of one, cite the ID (for example `PY-1`) in the PR description.

## Anti-patterns

| ID | Symptom | Breaks | Question to answer |
| --- | --- | --- | --- |
| PY-1 | A standalone helper function in a pytest test module or `conftest.py` that builds test data, wraps the call under test, or prepares the environment or paths, such as `def quota_payload(**fields)` or `def run_statusline(payload, env)` | P3, P1 | Is this setup or an invoker that several tests share, or data that belongs to one test? Make shared setup, dependencies and invokers fixtures, so each test's signature names what it uses; write one test's data and call inline in the test, or list its cases with `@pytest.mark.parametrize`. |

## Examples

An example shows one answer to an entry's question. It is not the fix for every case.

### PY-1

Module-level helpers build each payload and run the script, so a test's signature does not show what it depends on:

```python
def quota_payload(**fields: Any) -> dict[str, Any]:
    ...


def run_statusline(payload: dict[str, Any], env: dict[str, str]) -> str:
    ...


def test_shows_remaining_quota(tmp_path: Path) -> None:
    output = run_statusline(quota_payload(remaining=40, limit=100), {"HOME": str(tmp_path)})
    assert "40/100" in output
```

A fixture provides the invoker and the test writes its payload inline:

```python
@pytest.fixture
def run_statusline(tmp_path: Path) -> Callable[[dict[str, Any]], str]:
    def run(payload: dict[str, Any]) -> str:
        ...

    return run


def test_shows_remaining_quota(run_statusline: Callable[[dict[str, Any]], str]) -> None:
    output = run_statusline({"quota": {"remaining": 40, "limit": 100}})
    assert "40/100" in output
```

The function the fixture returns is not a standalone helper: the test's signature names the fixture it depends on.
