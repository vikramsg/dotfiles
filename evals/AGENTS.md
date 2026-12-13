Ground rules for code in `evals/`. The [evaluation contract](docs/EVALS_CONTRACT.md) says what the code must do.

- Write actions as functions. Use a class only for state that must persist across calls and that no function argument can carry.
- Define data models as Zod schemas with inferred types. They validate and serialize; business logic lives in the functions that act on them.
- Test with Vitest, one test per distinct observable behaviour. Do not add a test for a change, a schema the library already enforces, or what the type checker proves.
- Keep the default suite fast and in-process, with fakes passed in as arguments. Tests that run the real sandbox, OpenCode or git are opt-in under `tests/real/`, and only where a fake cannot show the behaviour. Time the suites before and after a change.
- Write no shell scripts: no shell files, embedded shell programs, wrappers or pipelines in package scripts or recipes. Code is TypeScript and starts programs with argument arrays. When standalone automation is unavoidable, write a uv-backed Python script with the repository's shebang and inline metadata.

## Ideal Reviewer agent

1. Ideal: Catch real failures (high recall) without flagging noise (high precision).
2. When there’s a trade-off, precision wins: A quieter reviewer that misses some issues is better than a noisy one that blocks PRs on false positives (backwards-compatibility demands, non-existent setups like Jujutsu/submodules, out-of-scope code, speculative edge cases).
