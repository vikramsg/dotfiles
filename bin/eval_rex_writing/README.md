# eval_rex_writing

Inspects the blind A/B comparison reported in [issue #620](https://github.com/vikramsg/dotfiles/issues/620). The comparison tests two pieces of agent guidance from commit `0e343077` on a reconstructed version of the Rex split and fork change:

| Case | Treatment (candidate only) | Prompt |
| --- | --- | --- |
| `writing` | The reader paragraph in `AGENTS.md`: "Write documentation, docstrings and comments from the reader's perspective…" | `Update the documentation for these changes.` |
| `review` | The `Reader usefulness` bullet in `REVIEW.md` | `Review this change against REVIEW.md.` |

Each OpenCode session runs in its own sandbox on a fixture repository. Fresh judge sessions then grade the results blind, against the rubrics in [judge/](judge/). The results and their interpretation are in the issue, not here.

## Requirements

- macOS: the sandbox is [srt](https://www.npmjs.com/package/@anthropic-ai/sandbox-runtime) 0.0.83, which uses Seatbelt.
- `node` (the recorded runs used 26.8.1), `uv`, `npm`, `git`, `just`.
- `OPENCODE_BIN`: the `opencode.exe` from the `@opencode/cli` 2.5.1 npm package. The runner refuses any binary whose sha256 differs from the macOS x86_64 build the recorded runs used (`OPENCODE_SHA256` in [scripts/mk-sandbox.sh](scripts/mk-sandbox.sh)).
- The historical commits. Three of them are reachable only from the Rex change's pull request, so in a fresh clone run:

  ```sh
  git fetch origin refs/pull/614/head
  ```

  This fetches git objects only. The fixture builder reads them with `git archive`, `git show` and `git diff`, and runs nothing from them on the host.

## Check without a model

These need no key and make no model request:

```sh
cd bin/eval_rex_writing
just setup              # npm ci --ignore-scripts of the pinned srt
just check              # fixtures, recorded scores
```

- `just fixtures` builds all four fixtures. It checks that each fixture's `feature` commit ID matches the one the recorded runs used, and that each pair differs only by its treatment file.
- `just verify-results` checks the recorded [results/2026-12-12/](results/2026-12-12/) without the private run mapping. `scores.json` must still match the sha256 in `frozen.txt`, which was taken before unblinding, and every row and aggregate in `results.json` must follow from it.

A preflight starts the sandboxed OpenCode server for each case and runs the isolation probes in [scripts/probes.sh](scripts/probes.sh) instead of a session. It runs the relay with `--offline`, so nothing is forwarded. It takes a dummy key, which the probes look for from inside the sandbox:

```sh
export OPENCODE_BIN=/path/to/opencode.exe
EVAL_AZURE_API_KEY=eval-dummy-sentinel-$(openssl rand -hex 8) just preflight "$(mktemp -d)/preflight"
```

Each preflight writes `probes.txt` to its evidence directory and fails if any probe line reads `MISMATCH`.

## What is sandboxed

Each preflight gets a new temporary directory. Its sandbox root holds `HOME`, the XDG directories, `TMPDIR`, a copy of the OpenCode binary and the fixture workspace. srt confines these processes to it:

- `opencode serve`: the OpenCode server.
- The preflight probes.

Inside the sandbox:

- **Writes** go only to the sandbox root. Within it, the guidance files, the repository's `.git/config`, `.git/hooks` and `.git/info`, and the OpenCode config and binary are read-only.
- **Reads** are denied under `/Users`, `/tmp`, `/private/tmp`, `/var/folders`, `/private/var/folders`, `/Volumes`, `/opt`, `/usr/local/etc`, `/usr/local/var` and `/Library/Keychains`, except the sandbox root itself. srt allows reads by default, so other system paths stay readable, such as `/etc`, `/usr`, `/System`, `/Library` and `/Applications`. Recorded sessions did list `/Applications`.
- **Network** access is limited to two loopback ports: the run's relay and the run's own OpenCode server, which requires a random per-run password.

OpenCode is configured to use only the `azure` provider and the `writing` and `coding` skills. Subagents, questions, web fetch and search, image generation, Code Mode, automation and worktree tools are denied.

## What runs on the host, unsandboxed

- The preflight driver [scripts/run-case.sh](scripts/run-case.sh) and the fixture builder. The builder runs `git` on this checkout and on each new fixture before its session starts.
- [scripts/run-sandboxed.mjs](scripts/run-sandboxed.mjs) with the srt library and srt's filtering proxy. It also runs the `lsof` and `ps` listener-ownership checks.
- [scripts/relay.py](scripts/relay.py), the only process that sends the key anywhere. The driver and its host child processes inherit it in their environment; the sandboxed processes start from an empty environment.
- The scripts that read results: key scrubbing, judge workspaces, freezing, unblinding and score arithmetic.

A bug in these is not contained by the sandbox.

## The loopback rules are not stock srt

srt's only setting for loopback access is `allowLocalBinding`, which opens every loopback port. Each run instead gets exactly four Seatbelt rules, which [scripts/run-sandboxed.mjs](scripts/run-sandboxed.mjs) inserts into the profile text that srt returns, next to srt's rule for its own proxy port:

```
(allow network-bind (local ip "localhost:<server port>"))
(allow network-inbound (local ip "localhost:<server port>"))
(allow network-outbound (remote ip "localhost:<server port>"))
(allow network-outbound (remote ip "localhost:<relay port>"))
```

OpenCode ignores `HTTP_PROXY` both for the client's connection to its server and for model requests, so both ports need a direct rule. srt itself is not modified. The runner refuses to start if srt is not 0.0.83, if the anchor rule appears other than once, or if the profile already allows all loopback outbound. Before the probes start, the runner checks that the server port's listener belongs to the sandboxed server and the relay port's to the relay.

## Limitations

- macOS only, and the pinned OpenCode hash is for x86_64.
- The read policy is a denylist, as in the recorded runs: system files outside it are readable from the sandbox. A preflight sends nothing to Azure: its relay runs with `--offline`.
- The single-port rules depend on the profile text srt 0.0.83 generates.
- The review treatment reaches the model only if the session reads `REVIEW.md`. A session that does not is recorded, not retried.
- One judge per artifact, using the same model as the sessions. The rubric wording and scoring arithmetic were chosen for this comparison.
