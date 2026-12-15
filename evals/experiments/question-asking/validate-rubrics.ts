/**
 * Judges the local rubric validation cases with the experiment's judge, through the host relay, and writes every
 * judgment to `.agents/evals/question-asking/rubric-validation/<time>.json`, which git ignores:
 *
 *   EVALS_AZURE_API_KEY=… node experiments/question-asking/validate-rubrics.ts --budget-usd <n> [--rounds <n>] [--case <task>/<label>]…
 *
 * `--case`, repeatable, judges only the named cases, such as ones corrected after a run.
 * Only the relay holds the key. No agent session runs: the judge sees each case's submission and the rubric's
 * materials, nothing else. It prints each case's agreement and cost.
 */
import { mkdir, readFile, writeFile } from "node:fs/promises";
import { parseArgs } from "node:util";
import { z } from "zod";
import { startRelay } from "../../src/relay.ts";
import { shared } from "../rex-split-and-fork-docs/experiment.ts";
import { validateRubrics, ValidationCase } from "./rubric-validation.ts";
import { rubrics } from "./rubrics.ts";

const localInputs = new URL("../../../.agents/evals/question-asking/", import.meta.url);

const { values } = parseArgs({ options: { "budget-usd": { type: "string" }, rounds: { type: "string" }, case: { type: "string", multiple: true } } });
const options = z
  .object({ budgetUSD: z.coerce.number().positive(), rounds: z.coerce.number().int().positive(), apiKey: z.string().min(1) })
  .parse({ budgetUSD: values["budget-usd"], rounds: values.rounds ?? 2, apiKey: process.env.EVALS_AZURE_API_KEY });
delete process.env.EVALS_AZURE_API_KEY;

const all = z.array(ValidationCase).parse(JSON.parse(await readFile(new URL("validation-cases.json", localInputs), "utf8")));
const named = values.case ?? [];
const cases = named.length === 0 ? all : all.filter(({ task, label }) => named.includes(`${task}/${label}`));
if (cases.length !== (named.length || all.length)) {
  throw new Error(`no validation case for ${named.filter((name) => !all.some(({ task, label }) => name === `${task}/${label}`)).join(", ")}`);
}
const { model } = shared.environment;
// Each judgment is one call, plus a retry for each invalid reply.
await using relay = await startRelay({ responses: { upstream: new URL(model.upstream), model: model.id, apiKey: options.apiKey }, maxRequestsPerToken: cases.length * options.rounds * 3 });
const judgments = await validateRubrics({ url: relay.url, token: relay.issueToken(), fetch, model }, rubrics, cases, options.rounds, {
  timeoutMs: 15 * 60_000,
  signal: AbortSignal.timeout(60 * 60_000),
  budgetUSD: options.budgetUSD,
});

const started = new Date().toISOString().replaceAll(/[:.]/g, "");
const out = new URL(`rubric-validation/${started}.json`, localInputs);
await mkdir(new URL("rubric-validation/", localInputs), { recursive: true });
await writeFile(out, JSON.stringify({ model: { id: model.id, variant: model.variant }, budgetUSD: options.budgetUSD, rounds: options.rounds, cases: named, judgments }, null, 1));
const costUSD = judgments.reduce((sum, judgment) => sum + judgment.costUSD, 0);
for (const judgment of judgments) {
  const verdict = judgment.kind === "scored" ? (judgment.agrees ? "agrees" : `DISAGREES, failed: ${judgment.failed.join(", ") || "none"}`) : judgment.kind;
  process.stdout.write(`${judgment.task} | ${judgment.label} | round ${judgment.round} | ${verdict} | $${judgment.costUSD.toFixed(4)}\n`);
}
process.stdout.write(`${judgments.length} judgments, $${costUSD.toFixed(4)}, written to ${out.pathname}\n`);
