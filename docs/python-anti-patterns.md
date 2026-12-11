# Python anti-patterns

Python and pytest symptoms that keep recurring in this repository's code, with IDs `PY-<n>`. Entries take the form of the [cross-language anti-patterns](anti-patterns.md), whose rules for reading and adding entries apply here.

| ID | Symptom | Breaks | Question to answer |
| --- | --- | --- | --- |
| PY-1 | Helper functions in a pytest test module or `conftest.py` that build test payloads, wrap the call under test, or prepare environment or paths, including a fixture that returns such a helper as a callable | Explicit inputs, behaviour-first testing | Which fixture should provide this shared setup or dependency, so the test signature declares what it uses, and do the data and the call under test belong inline in the test or in `@pytest.mark.parametrize`? |

## PY-1 example

Two helpers own the payload shape and the call under test, and each test goes through them:

```python
def order_payload(**fields: object) -> dict[str, object]:
    return {"sku": "default", "quantity": 1, **fields}


def run_cli(payload: dict[str, object], env: dict[str, str]) -> str:
    return subprocess.run([CLI], input=json.dumps(payload), env=env, capture_output=True, text=True, check=True).stdout


def test_reports_quantity(tmp_path: Path) -> None:
    output = run_cli(order_payload(quantity=3), {"HOME": str(tmp_path)})
    assert "3 items" in output
```

A fixture provides only the shared environment, and the test makes the call under test itself with its own data:

```python
@pytest.fixture
def cli_env(tmp_path: Path) -> dict[str, str]:
    return {"HOME": str(tmp_path)}


@pytest.mark.parametrize(("quantity", "shown"), [(1, "1 item"), (3, "3 items")])
def test_reports_quantity(cli_env: dict[str, str], quantity: int, shown: str) -> None:
    result = subprocess.run([CLI], input=json.dumps({"sku": "default", "quantity": quantity}), env=cli_env, capture_output=True, text=True, check=True)
    assert shown in result.stdout
```
