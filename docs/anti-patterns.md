# Anti-patterns

New code follows the patterns of the code around it, except the anti-patterns listed here. They are not copied into new code because the surrounding code uses them, and code you change is brought in line with this list even when the rest of the file is not. When that makes a change differ from its surroundings, cite the ID (for example `AP-3`) in the PR description.

Each anti-pattern is a symptom of breaking a principle below. The fix depends on the design, so each entry names the question to answer, not a fix. If the answer is not clear, raise it before writing code instead of picking a fix.

The list names symptoms that keep recurring; it is not the whole rule. Code that breaks a principle below or the layering rule in [REVIEW.md](../REVIEW.md) is not acceptable just because no entry names it. Add a new entry in its own PR rather than deviating from existing code ad hoc. Reviews check changed code against the principles and this list.

Python code also avoids the entries in [python-anti-patterns.md](python-anti-patterns.md).

## Principles

- **P1 Ownership.** Every value, rule and responsibility has one owner: a model, a function, the settings or a layer. Before adding something, find its existing owner. Creating a new owner is a design decision, not the default.
- **P2 Types model the distinctions the code makes.** When callers keep asking a type the same question, the type is missing a concept. The fix belongs in the type, not in each caller. A type also admits only the states that can happen: values that are only valid together live in one variant, so no caller has to guard against combinations that never occur.
- **P3 Inputs, effects and atomicity are visible in the structure.** A reader can see what a function depends on, what it changes, and which changes succeed or fail together, without reading its whole body.
- **P4 A change includes its description.** When meaning changes, the names, docstrings and comments that describe it change in the same change.

## Anti-patterns

| ID | Symptom | Breaks | Question to answer |
| --- | --- | --- | --- |
| AP-1 | Module-level variables and constants: clients, settings, limits, thresholds, lookup tables. Type definitions are not values and stay at module level | P1, P3 | Who should provide this value? Often a model or the settings that are already passed in. |
| AP-2 | A name that still describes the old behaviour after a change | P4 | What does this do or hold now? |
| AP-3 | Repeated `isinstance` or field checks that group a union's variants | P2 | What concept are the callers reconstructing, and is the union the right shape? |
| AP-4 | Appending another read or rule to a function that already does several things | P1 | Which unit owns this new responsibility? |
| AP-5 | A helper that checks an invariant and raises | P1 | Which existing model owns this data, and does the invariant belong there? |
| AP-7 | Values that change together stored as separate optional fields or flags, whose combinations include states that never happen and are kept apart by defaults or guard checks | P2, P1 | Which states are valid, which type lists them, and which one transition moves between them? |
| AP-8 | Standalone module-level functions in a model file (`models.py`, `models/`, `schemas.py`) | P1 | Why does this function exist? It is usually a method or constructor on an existing model, a missing domain type of its own, or workflow logic that belongs in a stage or service. Moving it into a new single-caller helper module is not a fix. |
| AP-9 | Stringly typed values: a `str` carries structure, format rules, aliases or a closed set of states, and code parses, slices, splits, normalizes or re-validates that string where it is used instead of parsing it once into a type | P2, P1 | What distinguishes a valid value from an arbitrary `str`, and what operations belong on it? Parse it once at the boundary into a domain type or `Enum`/`Literal` so inner code cannot accept or confuse an unparsed string. |
| AP-10 | A function whose whole body is one `return` expression, such as a model constructor call spread over many lines | P1 | Which model owns this construction? Make it that model's `from_<source>` constructor, or inline it where it is used. |
| AP-11 | A new file for one function without first checking whether an existing module or model should own it | P1 | Which existing modules or model methods could own this responsibility, and why are they unsuitable? Inspect those owners and prefer refactoring them before creating a file. A new file and import boundary count as an abstraction; multiple callers justify sharing a function, not necessarily a new module. |
| AP-12 | Boolean state flags (`checked: bool`, `is_valid: bool`) or repeated multi-field `if` predicates that re-check a state or identity downstream instead of encoding it in a type | P2, P1 | Which state has already been established at the boundary, and which domain type or frozen key encodes it so inner code cannot receive or re-filter invalid values? |
| AP-13 | Tests that monkeypatch: `monkeypatch.setattr`, `setenv`/`delenv` or `mock.patch` to swap a module's functions, globals, environment or `PATH` lookups | P3 | Which entry point should read this dependency and pass it in, so a test passes a fake as an argument? |
| AP-14 | A parameterized test branches on its input to choose which assertions to run. | P3 | Are these cases checking the same behavior with different values, or do they share only setup and deserve separately named tests? |

## Examples

An example shows one answer to an entry's question. It is not the fix for every case.

### AP-7

An email can be queued, sent at a time, or failed with a reason. Two optional fields also allow "sent and failed", so every reader has to decide what that means:

```python
class EmailDelivery(BaseModel):
    sent_at: datetime | None
    failure_reason: str | None
```

A discriminated union lists the three real states, and each carries only the fields that state has:

```python
class QueuedEmail(BaseModel):
    kind: Literal["queued"]


class SentEmail(BaseModel):
    kind: Literal["sent"]
    sent_at: datetime


class FailedEmail(BaseModel):
    kind: Literal["failed"]
    failure_reason: str


EmailDelivery = Annotated[QueuedEmail | SentEmail | FailedEmail, Field(discriminator="kind")]
```

### AP-9

A tenant key carries a namespace and an item name with format and alias rules. Passing it as `str` forces callers to re-normalize and re-split it, and any unparsed string satisfies the type:

```python
def _canonical_key(raw: str) -> str:
    ...


def same_namespace(left: str, right: str) -> bool:
    return _canonical_key(left).split("/", 1)[0] == _canonical_key(right).split("/", 1)[0]
```

Parse the raw text once at the boundary into a model that owns its invariants and comparison:

```python
class TenantKey(BaseModel):
    model_config = ConfigDict(frozen=True)

    namespace: str
    item: str

    @classmethod
    def from_raw(cls, raw: str) -> "TenantKey":
        ...

    def same_namespace(self, other: "TenantKey") -> bool:
        return self.namespace == other.namespace
```

### External shapes past their boundary (P2)

Command output, a file or an API response is parsed where it enters, not carried inward under a new name. Here the code decides on raw values, so every caller repeats the meaning of `status` and of a missing coordinate:

```python
def latest_detection(rows: list[dict[str, Any]]) -> dict[str, Any] | None:
    detections = [row for row in rows if row["status"] == "OVERPASS - DETECTION" and row["emission_latitude"] is not None]
    return max(detections, key=lambda row: row["summary_date"], default=None)
```

The code that reads the input returns models whose types carry that meaning, and the rest works with them:

```python
class SourceLocation(BaseModel):
    latitude: float
    longitude: float


class Detection(BaseModel):
    summary_date: date
    source: SourceLocation | None
```

### Types owned by the wrong module (P1)

A result type defined in the module that reads the input, and imported by the module that decides on it, makes the decision depend on the input layer, even through a type-only import. A type shared by several modules belongs to the domain model; a type only one module uses stays in that module.

### Layers that only forward (P1)

```python
def list_detections(repository: DetectionRepository, criteria: DetectionCriteria) -> list[Detection]:
    return repository.list_detections(criteria)
```

This function adds no decision: either the caller calls the repository itself, or the operation has a real step for this layer to own. A file, class or model created only because a layer list names it is the same symptom.

### Mechanisms without a requirement (P1, P3)

A timeout, a cache, a retry or a second connection is a behaviour with its own failure modes. Add one when a measured or stated requirement asks for it, and name the requirement next to it; a defensive default in a shared helper is not a requirement.
