# Anti-patterns

Cross-language symptoms that keep recurring in this repository's code, with IDs `AP-<n>`.

Each entry names the principle it breaks and the question to answer, not a fix, because the fix depends on the design. The list is not the whole rule: code that breaks a principle is not acceptable because no entry names it. Add a new entry in its own PR.

| ID | Symptom | Breaks | Question to answer |
| --- | --- | --- | --- |
| AP-1 | Module-level variables and constants: clients, settings, limits, thresholds, lookup tables. Type definitions are not values and stay at module level | Ownership, explicit inputs | Who should provide this value? Often a model or the settings already passed in. |
| AP-2 | A name that still describes the old behaviour after a change | Description matches meaning | What does this do or hold now? |
| AP-3 | Repeated `isinstance` or field checks that group a union's variants | Types model reality | What concept are the callers reconstructing, and is the union the right shape? |
| AP-4 | Appending another read or rule to a function that already does several things | Ownership | Which unit owns this new responsibility? |
| AP-5 | A helper that checks an invariant without returning a value that carries the proof, such as an `if ... raise` guard followed by passing the loose arguments inward separately | Ownership, types model reality | Which existing model should enforce the invariant? If no model owns the combination, parse the inputs at the boundary into a domain type or discriminated union that represents the proven state. Return that value from the parser and pass it inward. |
| AP-7 | Separate fields or parameters allowed only in certain combinations; `None` or a boolean flag standing for a distinct mode; a value stored or passed alongside the object that already owns it | Types model reality, ownership | Which type represents the valid states and their transitions? Who owns each value? |
| AP-8 | Standalone module-level functions in a model file (`models.py`, `models/`, `schemas.py`) | Ownership | Why does this function exist? Usually it is a method or constructor on an existing model, a missing domain type, or workflow logic for a stage or service. Moving it into a new single-caller helper module is not a fix. |
| AP-9 | Stringly typed values: a `str` carries structure, format rules, aliases or a closed set of states, and code parses, splits, normalizes or re-validates it where it is used | Types model reality, ownership | What distinguishes a valid value from an arbitrary `str`, and what operations belong on it? Parse it once at the boundary into a domain type or `Enum`/`Literal` so inner code cannot accept an unparsed string. |
| AP-10 | A function whose whole body is one `return` expression, such as a model constructor call spread over many lines | Ownership | Which model owns this construction? Make it that model's `from_<source>` constructor, or inline it where it is used. |
| AP-11 | A new file for one function without first checking whether an existing module or model should own it | Ownership | Which existing module or model could own this? Prefer refactoring it before creating a file. Multiple callers justify sharing a function, not necessarily a module. Under P2 (Types model reality), a small domain model or discriminated union that rules out invalid states or eliminates cross-parameter guards owns a real decision (AP-5, AP-7, AP-9, AP-12) and is not AP-11. |
| AP-12 | Boolean state flags (`checked: bool`, `is_valid: bool`) or repeated multi-field `if` predicates that re-check a state or identity downstream instead of encoding it in a type | Types model reality, ownership | Which state was established at the boundary, and which domain type or frozen key encodes it so inner code cannot receive or re-filter invalid values? |
| AP-13 | Tests that monkeypatch: `monkeypatch.setattr`, `setenv`/`delenv` or `mock.patch` to swap a module's functions, globals, environment or `PATH` lookups | Explicit inputs, behaviour-first testing | Which entry point should read this dependency and pass it in, so a test passes a fake as an argument? |
| AP-14 | A parameterized test branches on its input to choose which assertions to run | Explicit inputs, behaviour-first testing | Do these cases check the same behaviour with different values, or do they share only setup and deserve separately named tests? |
| AP-15 | Conditional branches and repeated or nested exception handlers interleave business decisions, effects and recovery until the success path is hard to follow | Explicit inputs and effects, ownership | Can you read the successful steps in order without tracing each failure handler? Who owns recovery when a step fails? |
| AP-16 | An unasked fallback or compatibility branch: a default for a value every deployment sets, a second parse path for a format nothing sends, or a `try` that swallows an error and continues | Types model reality, explicit effects | Which requirement or current caller needs this branch? |
| AP-17 | Production code whose only caller is a test: a function, parameter, branch or module that no production caller uses | Ownership | Which production caller needs it in the same change? |
| AP-18 | A guard for a state the types or an earlier check already rule out, or the same check repeated at several layers | Ownership, types model reality | Where does the check belong, and what type lets downstream code rely on it? |
| AP-19 | A safety flag, option or mode that every caller sets the same way | Types model reality, explicit effects | Which caller needs the other setting? |
| AP-20 | A service or controller class, including a `@dataclass(frozen=True)`, bundles injected dependencies such as clients, commands, paths or panes solely to group stateless workflow steps and private helpers as methods on `self` | Ownership, explicit inputs | Does this class own mutable runtime state or an open resource lifecycle, or should these be plain functions taking explicit inputs? |

## Examples

Each example shows one answer to an entry's question, not the fix for every case.

### AP-7: states kept apart by optional fields

An email can be queued, sent at a time, or failed with a reason. Two optional fields also allow "sent and failed", so every reader has to decide what that means:

```python
class EmailDelivery(BaseModel):
    sent_at: datetime | None
    failure_reason: str | None
```

A discriminated union lists the three real states, each with only its own fields:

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

### AP-9: stringly typed values

A tenant key carries a namespace and an item name with format and alias rules. As a `str`, callers re-normalize and re-split it, and any unparsed string satisfies the type:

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

### AP-15: a success path buried in branches

A release command publishes to a new target path. It reads a JSON manifest with a nonempty version, stages `version.txt`, and activates the release by renaming the staged directory.

**Before:** Manifest validation wraps the whole operation. Activation sits inside the staging handler's success branch, and both steps manage cleanup:

```python
import json
from pathlib import Path
from shutil import rmtree
from tempfile import mkdtemp


def _publish_release(raw: str, target: Path) -> None:
    data = json.loads(raw)
    if isinstance(data, dict) and isinstance(data.get("version"), str) and data["version"]:
        workspace = Path(mkdtemp(dir=target.parent))
        staging = workspace / "release"
        try:
            staging.mkdir()
            (staging / "version.txt").write_text(data["version"], encoding="utf-8")
        except OSError:
            rmtree(workspace)
            raise
        else:
            try:
                staging.rename(target)
            except OSError:
                rmtree(workspace)
                raise
            else:
                rmtree(workspace)
    else:
        raise ValueError("manifest requires a nonempty version")
```

**After:** The manifest owns validation. The context manager owns temporary files and stages beside the target so activation stays on the same filesystem. The release function reads in execution order and lets errors reach the caller.

```python
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from pydantic import BaseModel, Field


class Manifest(BaseModel):
    version: str = Field(min_length=1)


@contextmanager
def _staging_dir(target: Path) -> Iterator[Path]:
    with TemporaryDirectory(dir=target.parent) as workspace:
        staging = Path(workspace) / "release"
        staging.mkdir()
        yield staging


def _publish_release(raw: str, target: Path) -> None:
    manifest = Manifest.model_validate_json(raw)
    with _staging_dir(target) as staging:
        (staging / "version.txt").write_text(manifest.version, encoding="utf-8")
        staging.rename(target)
```

### External shapes past their boundary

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

### Types owned by the wrong module

A result type defined in the module that reads the input, and imported by the module that decides on it, makes the decision depend on the input layer, even through a type-only import. A type shared by several modules belongs to the domain model; a type only one module uses stays in that module.

### Layers that only forward

```python
def list_detections(repository: DetectionRepository, criteria: DetectionCriteria) -> list[Detection]:
    return repository.list_detections(criteria)
```

This function adds no decision: either the caller calls the repository itself, or the operation has a real step for this layer to own. A file, class or model created only because a layer list names it is the same symptom.

### Mechanisms without a requirement

A timeout, a cache, a retry or a second connection is a behaviour with its own failure modes. Add one when a measured or stated requirement asks for it, and name the requirement next to it; a defensive default in a shared helper is not a requirement.
