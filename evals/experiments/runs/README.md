# Recorded runs

Every recorded run, by experiment. The records stay in each experiment's own `runs/<run-id>/` directory; [the experiments README](../README.md) says how a run is recorded.

| Experiment | What it tests | Runs |
| --- | --- | --- |
| [`rex-split-and-fork-docs`](../rex-split-and-fork-docs/experiment.ts) | Whether a handwritten reader-first guidance sentence helps an agent write, or review, the Rex split and fork README | [`2026-12-12T170544Z`](../rex-split-and-fork-docs/runs/2026-12-12T170544Z/REPORT.md) |
| [`rex-review-context-search`](../rex-review-context-search/experiment.ts) | Whether Ax's GEPA search finds a `REVIEW.md` change that makes the historical Rex README review pass | [`2026-12-12T181702Z`](../rex-review-context-search/runs/2026-12-12T181702Z/REPORT.md), recorded with an earlier runner, before the definition took its current shape |
| [`rex-review-incorrect-test-expectation`](../rex-review-incorrect-test-expectation/experiment.ts) | Whether Ax's GEPA search over `REVIEW.md` and `docs/anti-patterns.md` makes a reviewer flag a passing test that expects faulty behaviour; its [`control.ts`](../rex-review-incorrect-test-expectation/control.ts) runs the selected change on the corrected commit to count false accusations | [`2026-12-12T200054Z`](../rex-review-incorrect-test-expectation/runs/2026-12-12T200054Z/REPORT.md), whose report also covers the control run [`2026-12-12T202223Z`](../rex-review-incorrect-test-expectation/runs/2026-12-12T202223Z/results.json) |
| [`handoff-brief-scope`](../handoff-brief-scope/experiment.ts) | Does a one-sentence reminder keep a coordinator from adding unnecessary work to a handoff brief? | [`2026-12-12T211155Z`](../handoff-brief-scope/runs/2026-12-12T211155Z/REPORT.md) |
