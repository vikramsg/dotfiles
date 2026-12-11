# Python anti-patterns

Python and pytest symptoms that keep recurring in this repository's code, with IDs `PY-<n>`. Entries take the form of the [cross-language anti-patterns](anti-patterns.md), whose rules for reading and adding entries apply here.

| ID | Symptom | Breaks | Question to answer |
| --- | --- | --- | --- |
| PY-1 | Standalone helper functions in a pytest test module or `conftest.py` that build test payloads, wrap the call under test, or prepare environment or paths | Explicit inputs, behaviour-first testing | Which fixture should provide this shared setup, dependency or invoker, so the test signature declares what it uses, or do the data and call belong inline or in `@pytest.mark.parametrize`? |

## PY-1 example

Two helpers own the payload shape and the invocation, and each test calls them:

```python
def order_payload(**fields: object) -> dict[str, object]:
    return {"sku": "default", "quantity": 1, **fields}


def run_cli(payload: dict[str, object], env: dict[str, str]) -> str:
    return subprocess.run([CLI], input=json.dumps(payload), env=env, capture_output=True, text=True, check=True).stdout


def test_reports_quantity(tmp_path: Path) -> None:
    output = run_cli(order_payload(quantity=3), {"HOME": str(tmp_path)})
    assert "3 items" in output
```

A fixture provides the invoker with its environment, and each test writes its own data, inline or parametrized:

```python
@pytest.fixture
def run_cli(tmp_path: Path) -> Callable[[dict[str, object]], str]:
    def run(payload: dict[str, object]) -> str:
        return subprocess.run([CLI], input=json.dumps(payload), env={"HOME": str(tmp_path)}, capture_output=True, text=True, check=True).stdout

    return run


@pytest.mark.parametrize(("quantity", "shown"), [(1, "1 item"), (3, "3 items")])
def test_reports_quantity(run_cli: Callable[[dict[str, object]], str], quantity: int, shown: str) -> None:
    assert shown in run_cli({"sku": "default", "quantity": quantity})
```

The `run` callable that the fixture returns is part of that fixture, not a standalone helper.
