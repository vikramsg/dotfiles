# eval_rex_writing

Inspects the blind A/B comparison reported in [issue #620](https://github.com/vikramsg/dotfiles/issues/620). The comparison tests two pieces of agent guidance from commit `0e343077` on a reconstructed version of the Rex split and fork change:

| Case | Treatment (candidate only) | Prompt |
| --- | --- | --- |
| `writing` | The reader paragraph in `AGENTS.md`: "Write documentation, docstrings and comments from the reader's perspective…" | `Update the documentation for these changes.` |
| `review` | The `Reader usefulness` bullet in `REVIEW.md` | `Review this change against REVIEW.md.` |

Each OpenCode session runs in its own sandbox on a fixture repository. Fresh judge sessions then grade the results blind, against the rubrics in [judge/](judge/). The results and their interpretation are in the issue, not here.

## Requirements

- `uv`, `git`, `just`.
- The historical commits. Three of them are reachable only from the Rex change's pull request, so in a fresh clone run:

  ```sh
  git fetch origin refs/pull/614/head
  ```

  This fetches git objects only. The fixture builder reads them with `git archive`, `git show` and `git diff`, and runs nothing from them on the host.

## Check without a model

These need no key and make no model request:

```sh
cd bin/eval_rex_writing
just check              # fixtures, recorded scores
```

- `just fixtures` builds all four fixtures. It checks that each fixture's `feature` commit ID matches the one the recorded runs used, and that each pair differs only by its treatment file.
- `just verify-results` checks the recorded [results/2026-12-12/](results/2026-12-12/) without the private run mapping. `scores.json` must still match the sha256 in `frozen.txt`, which was taken before unblinding, and every row and aggregate in `results.json` must follow from it.

## Limitations

- The review treatment reaches the model only if the session reads `REVIEW.md`. A session that does not is recorded, not retried.
- One judge per artifact, using the same model as the sessions. The rubric wording and scoring arithmetic were chosen for this comparison.
