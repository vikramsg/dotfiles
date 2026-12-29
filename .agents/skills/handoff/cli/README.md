# Handoff CLI

Run these from the coordinator's checkout.

```sh
uv run --project .agents/skills/handoff/cli handoff check
uv run --project .agents/skills/handoff/cli handoff worktree task --base main
uv run --project .agents/skills/handoff/cli handoff open task  # attach to the prepared worktree
uv run --project .agents/skills/handoff/cli handoff open --pr 42  # or open an existing PR
uv run --project .agents/skills/handoff/cli handoff send task < brief.md
uv run --project .agents/skills/handoff/cli handoff wait task &  # from agy
uv run --project .agents/skills/handoff/cli handoff diagnose task
uv run --project .agents/skills/handoff/cli handoff answer task "$request_id" submit < answer.json
uv run --project .agents/skills/handoff/cli handoff review task --range "$base_sha..$head_sha"  # use full commit SHAs
uv run --project .agents/skills/handoff/cli handoff stop task
uv run --project .agents/skills/handoff/cli handoff remove task
```

See `handoff <command> --help` for flags.
