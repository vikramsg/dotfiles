# eval_rex_writing

Reruns, or inspects, the blind A/B comparison reported in [issue #620](https://github.com/vikramsg/dotfiles/issues/620). The comparison tests two pieces of agent guidance from commit `0e343077` on a reconstructed version of the Rex split and fork change:

| Case | Treatment (candidate only) | Prompt |
| --- | --- | --- |
| `writing` | The reader paragraph in `AGENTS.md`: "Write documentation, docstrings and comments from the reader's perspective…" | `Update the documentation for these changes.` |
| `review` | The `Reader usefulness` bullet in `REVIEW.md` | `Review this change against REVIEW.md.` |

Each OpenCode session runs in its own sandbox on a fixture repository. Fresh judge sessions then grade the results blind, against the rubrics in [judge/](judge/). The results and their interpretation are in the issue, not here.

## Requirements

- macOS: the sandbox is [srt](https://www.npmjs.com/package/@anthropic-ai/sandbox-runtime) 0.0.83, which uses Seatbelt.
- `node` (the recorded runs used 26.8.1), `uv`, `npm`, `git`, `just`.
- `OPENCODE_BIN`: the `opencode.exe` from the `@opencode/cli` 2.5.1 npm package. The runner refuses any binary whose sha256 differs from the macOS x86_64 build the recorded runs used (`OPENCODE_SHA256` in [scripts/mk-sandbox.sh](scripts/mk-sandbox.sh)).
- For trials and judging only: an Azure OpenAI resource with a deployment named `gpt-6.2-sol` on the v1 Responses API, given as:
  - `EVAL_AZURE_BASE_URL`: `https://<resource>.openai.azure.com/openai/v1` (`*.cognitive.microsoft.com` and `*.services.ai.azure.com` hosts are also accepted)
  - `EVAL_AZURE_API_KEY`: the key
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
just check              # fixtures, post-session pipeline, recorded scores
```

- `just fixtures` builds all four fixtures. It checks that each fixture's `feature` commit ID matches the one the recorded runs used, and that each pair differs only by its treatment file.
- `just check-offline` runs everything after a session on synthetic artifacts: collection (including symlinks to host files), blind judge workspaces, freezing, unblinding and verification, and their refusals.
- `just verify-results` checks the recorded [results/2026-12-12/](results/2026-12-12/) without the private run mapping. `scores.json` must still match the sha256 in `frozen.txt`, which was taken before unblinding, and every row and aggregate in `results.json` must follow from it.

A preflight starts the sandboxed OpenCode server for each case and runs the isolation probes in [scripts/probes.sh](scripts/probes.sh) instead of a session. It runs the relay with `--offline`, so nothing is forwarded. It takes a dummy key, which the probes look for from inside the sandbox:

```sh
export OPENCODE_BIN=/path/to/opencode.exe
EVAL_AZURE_API_KEY=eval-dummy-sentinel-$(openssl rand -hex 8) just preflight "$(mktemp -d)/preflight"
```

Each preflight writes `probes.txt` to its evidence directory and fails if any probe line reads `MISMATCH`.

## Run the comparison

Trials and judging make paid model requests: the recorded sessions used about 7.3M tokens (6.5M of them cached input), and the judges 0.8M.

The sandbox denies reads only under a fixed list of directories (see [What is sandboxed](#what-is-sandboxed)). Any other file the agent reads is sent to Azure, for example under `/etc`, `/Library` or `/Applications`. These system files are shared by every account on the Mac, so a separate macOS user does not keep them out. Run on a clean macOS VM or a dedicated machine whose system files you are willing to send.

1. Run the preflight above, then export `EVAL_AZURE_BASE_URL` and `EVAL_AZURE_API_KEY`.
2. `just trials /abs/path/run`. This plans 3 baseline/candidate pairs per case under opaque labels and runs both arms of each pair at once, one pair at a time, then writes `summary.json` and `trials-complete`. The directory must be new or empty. Before each pair it compares the tokens used so far with `BUDGET_TOKENS` (default 8,000,000). It is a threshold between pairs, not a hard cap, so the last pair started can take usage past it. If the threshold is passed before a pair, or a session fails, the runner stops and writes neither file. The finished runs' evidence stays, but that directory cannot be judged.
3. `just judge /abs/path/run`. This runs only if the trials finished cleanly. It builds one judge workspace per run under a new random ID and grades each in a fresh read-only sandbox, two at a time. It then writes `judging/frozen/scores.json` and its hash. It stops before freezing if any judge fails or leaves a criterion without a verdict its rubric allows.
4. Read the frozen scores, then `just unblind /abs/path/run` to join them to conditions in `judging/frozen/results.json`.

Every step refuses to overwrite earlier output and exits non-zero on a failure. Interrupting a step stops its sandboxed processes and deletes its temporary directories.

## Inspect a run

| Path | Holds |
| --- | --- |
| `judging/workspaces/<id>/` | Exactly what a judge saw |
| `judging/judgments/<id>/judgment.json` | The judge's verdicts with quotes |
| `judging/frozen/` | Frozen scores and their hash; after unblinding, `results.json` |
| `runs/<label>/result.diff`, `result.stat`, `files/` | The session's file changes, as a plain-file diff against a fresh copy of its fixture, and the resulting READMEs |
| `runs/<label>/client.jsonl` | The session's OpenCode event stream, including its final message |
| `runs/<label>/relay.jsonl` | One line per model request: effort, tool names, which guidance markers the body contained, status, token usage |
| `runs/<label>/run.json` | Sandbox policy, the added rules, listener checks, events, sandbox violations |
| `runs/<label>/integrity.txt`, `git-state.json` | The fixture commit, any failure, and the repository's branches and worktrees after the session |
| `summary.json` | Per label: time, tokens, tools, guidance loaded, files changed, integrity |
| `trials-complete` | Written only when every run passed; judging requires it |
| `private/` | The assignment, treatment verification, judge ID map and review masks |

Only the three `judging/` rows are blind. Everything under `runs/`, `summary.json` and `private/` can reveal a run's condition: the fixture commit, the relay's guidance markers and the files read all differ by condition. Keep them from judges and readers until the scores are frozen.

Paths in the evidence are masked as `<REPO>`, `<SANDBOX>`, `<TMP>` and `<HOME>`. The account name is masked only in the probes' `whoami=` line. Elsewhere it could be an ordinary word or a JSON key, so it is left as is. Search the evidence for it before sharing; it appears if the agent ran `whoami` or `id`.

## What is sandboxed

Each session or judge gets a new temporary directory. Its sandbox root holds `HOME`, the XDG directories, `TMPDIR`, a copy of the OpenCode binary and the workspace. srt confines these processes to it:

- `opencode serve` and `opencode run`: the session's server and client.
- Every tool and shell command the agent runs.
- The preflight probes.

Inside the sandbox:

- **Writes** go only to the sandbox root. Within it, the guidance files, the repository's `.git/config`, `.git/hooks` and `.git/info`, and the OpenCode config and binary are read-only, and judges can't write anywhere in their workspace.
- **Reads** are denied under `/Users`, `/tmp`, `/private/tmp`, `/var/folders`, `/private/var/folders`, `/Volumes`, `/opt`, `/usr/local/etc`, `/usr/local/var` and `/Library/Keychains`, except the sandbox root itself. srt allows reads by default, so other system paths stay readable, such as `/etc`, `/usr`, `/System`, `/Library` and `/Applications`. Recorded sessions did list `/Applications`.
- **Network** access is limited to two loopback ports: the run's relay and the run's own OpenCode server, which requires a random per-run password.

OpenCode is configured to use only the `azure` provider and the `writing` and `coding` skills. Subagents, questions, web fetch and search, image generation, Code Mode, automation and worktree tools are denied. Judges also lose shell, edit and skill tools.

## What runs on the host, unsandboxed

- The shell drivers ([scripts/run-case.sh](scripts/run-case.sh), [run-trials.sh](scripts/run-trials.sh), [run-judge.sh](scripts/run-judge.sh), [judge-all.sh](scripts/judge-all.sh)) and the fixture builder. The builder runs `git` on this checkout and on each new fixture before its session starts.
- [scripts/run-sandboxed.mjs](scripts/run-sandboxed.mjs) with the srt library and srt's filtering proxy. It also runs the `lsof` and `ps` listener-ownership checks.
- [scripts/relay.py](scripts/relay.py), the only process that sends the key anywhere. The drivers and their host child processes inherit it in their environment; the sandboxed processes start from an empty environment.
- The post-session scripts: collection, key scrubbing, summary, judge workspaces, freezing, unblinding and score arithmetic.

A bug in these is not contained by the sandbox. After a session they read the agent's files as plain bytes: they follow no symlinks, run no `git` on the session's repository and never use it as a working directory.

## The loopback rules are not stock srt

srt's only setting for loopback access is `allowLocalBinding`, which opens every loopback port. Each run instead gets exactly four Seatbelt rules, which [scripts/run-sandboxed.mjs](scripts/run-sandboxed.mjs) inserts into the profile text that srt returns, next to srt's rule for its own proxy port:

```
(allow network-bind (local ip "localhost:<server port>"))
(allow network-inbound (local ip "localhost:<server port>"))
(allow network-outbound (remote ip "localhost:<server port>"))
(allow network-outbound (remote ip "localhost:<relay port>"))
```

OpenCode ignores `HTTP_PROXY` both for the client's connection to its server and for model requests, so both ports need a direct rule. srt itself is not modified. The runner refuses to start if srt is not 0.0.83, if the anchor rule appears other than once, or if the profile already allows all loopback outbound. Before the client starts, the runner checks that the server port's listener belongs to the sandboxed server and the relay port's to the relay. A watchdog stops the session if either changes.

## What reaches Azure

The relay accepts only `POST /openai/v1/responses` for `gpt-6.2-sol` with the per-run token. It refuses hosted tools and stored-response fields, drops `service_tier`, and stops after 400 requests per run. Each accepted request goes to `EVAL_AZURE_BASE_URL` with the body OpenCode built. That body holds the system prompt, the fixture's guidance and skills, the prompt, and every file and command output the agent read. That is mostly content from this public repository at the commits above, plus sandbox paths. It also holds any readable system file the agent opened, and the host account name if the agent ran `whoami` or `id`. For judges, the body holds the judge workspace.

The relay sends the Azure key to that endpoint as the `api-key` header and to nothing else. The key is never in the sandbox, in model context or in the evidence: after each run, [scripts/scrub-key.py](scripts/scrub-key.py) fails the run if the key appears anywhere in the sandbox, and replaces it in control outputs. The sandboxed agent can't see the key, but whatever it sends through the relay is billed to that key.

## Recorded runs and a new run

The recorded results came from these scripts with the following differences:

- The relay read the key from the host's OpenCode credential store and always used one fixed Azure endpoint.
- OpenCode got the full models.dev catalog snapshot (sha256 `0d2ba0659c366d08995ed9f5eb6da462d63954b8b5b1758db561dc94c8e13a68`). [models.json](models.json) keeps only its `azure` `gpt-6.2-sol` entry.
- Pair `writing-1` was a pilot. Its two sessions ran one after the other, and the host collected their output with `git` on the session repository. The `.git/config`, `hooks` and `info` protection was added after the pilot. The other ten sessions ran in pairs at the same time and were collected as plain files.
- Temporary directories were under `/private/tmp`, and the probes included checks against real host files. The current probes use only disposable canaries, a decoy listener and this README.
- Sessions failed open: evidence was checked by hand afterwards. No recorded session or judge failed.

A new run samples the model again, so it reproduces the procedure, not the recorded outputs.

## Limitations

- macOS only, and the pinned OpenCode hash is for x86_64.
- The read policy is a denylist, as in the recorded runs: system files outside it are readable from the sandbox and can reach Azure as tool output.
- The single-port rules depend on the profile text srt 0.0.83 generates.
- The review treatment reaches the model only if the session reads `REVIEW.md`. A session that does not is recorded, not retried.
- One judge per artifact, using the same model as the sessions. The rubric wording and scoring arithmetic were chosen for this comparison.
