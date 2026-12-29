# Python patterns

Conventions for Python code and pytest tests.

## Domain models

- Use Pydantic for domain models and boundary parsing. Parse external inputs at the boundary and pass the resulting domain models inward.
- Give structured domain data named, typed fields rather than passing around dictionaries, tuples or opaque objects that callers have to interpret.
- Avoid `RootModel` and single-member wrappers unless they add invariants or domain semantics.
- Keep external serialization formats at the final boundary that requires them.

## Functions and classes

- Prefix private helpers with `_`, including helpers imported by tests.
- Pass IO dependencies explicitly and name the effect in the function name.
- Add a function when it owns a distinct responsibility, such as a pure transformation or calculation, a real branch, an IO operation, shared production logic or a separate step in an already-complex function. A distinct responsibility can have just one caller.
- Name the concrete thing the function creates or transforms.
- Use classes for data models, enums, exceptions, framework patterns, or objects that own mutable state or an open resource. Pass dependencies directly to stateless workflow functions.

## Tests

- Share common setup through fixtures. Keep test-specific preconditions visible in the test rather than hiding them in a one-off fixture.
- Mirror production paths in test filenames.
- Put fixtures shared across test modules in their nearest common `conftest.py`. Let pytest discover that file; never import it.
- Put a fake used by one test module in that module below the tests. Put shared fakes in `fakes.py` in the nearest common test package.
- Add tests for new logic and bug regressions. Type- or representation-only refactors need no new tests when existing tests cover the affected behaviour.
- When a refactor breaks behaviour, fix the code rather than changing assertions to match it. Delete an assertion only when it checked an internal detail that changed.
- Do not assert on logs, comments, docstrings or implementation text.
- Skip tests that only re-check Pydantic's default validation or serialization on models without custom parsing or invariants. Test caller-visible serialization contracts, such as the JSON a CLI emits.
