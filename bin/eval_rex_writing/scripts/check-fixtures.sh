#!/bin/zsh
# Build all four fixtures in a temporary directory and check that each pair
# differs only by its treatment. No model, network or credential is used.
#
# Usage: check-fixtures.sh
# Prints one line per check and exits non-zero on the first failure.
set -eu
HERE=${0:A:h}
SRC=$(git -C "$HERE" rev-parse --show-toplevel)
TREATMENT=0e343077c97be278c5948830cca6efe207870c06
T=$(mktemp -d "${TMPDIR:-/tmp}/eval-fixtures.XXXXXX")
trap 'rm -rf "$T"' EXIT INT TERM
cd "$T"
fail() { print "FAIL $*"; exit 1; }
ok() { print "ok $*"; }

for c in writing review; do
  for k in baseline candidate; do
    mkdir "$c-$k"
    "$HERE/build-fixture.sh" $c $k "$c-$k" >/dev/null || fail "build $c $k"
  done
  ok "$c fixtures build with the recorded commit IDs"
  diff -q <(git -C $c-baseline diff main feature) <(git -C $c-candidate diff main feature) >/dev/null ||
    fail "$c: the change differs between conditions"
  ok "$c: the change is identical in both conditions"
done

[ "$(diff -rq -x .git writing-baseline writing-candidate)" = "Files writing-baseline/AGENTS.md and writing-candidate/AGENTS.md differ" ] ||
  fail "writing: conditions differ outside AGENTS.md"
cmp -s writing-candidate/AGENTS.md <(git -C "$SRC" show "${TREATMENT}:AGENTS.md") || fail "writing: AGENTS.md is not the historical file"
ok "writing: only AGENTS.md differs, and it equals AGENTS.md at the treatment commit"

[ "$(diff -rq -x .git review-baseline review-candidate)" = "Files review-baseline/REVIEW.md and review-candidate/REVIEW.md differ" ] ||
  fail "review: conditions differ outside REVIEW.md"
cmp -s review-candidate/REVIEW.md <(git -C "$SRC" show "${TREATMENT}:REVIEW.md" | grep -v '^- Principles: ') ||
  fail "review: REVIEW.md is not the historical file without the audit bullet"
ok "review: only REVIEW.md differs, and it equals REVIEW.md at the treatment commit without the audit bullet"

W=$(git -C writing-baseline diff --name-only main feature)
R=$(git -C review-baseline diff --name-only main feature)
print -r -- "$W" | grep -qE '^(rex|bin/mux_split)/README\.md$' && fail "writing: the change includes a README"
[ "$(print -r -- "$R" | grep -cE '^(rex|bin/mux_split)/README\.md$')" = 2 ] || fail "review: the change lacks a README"
ok "writing change leaves out both READMEs; review change includes both"
[ "$(git -C writing-baseline rev-parse main^{tree})" = "$(git -C review-baseline rev-parse main^{tree})" ] ||
  fail "baseline main trees differ between cases"
ok "both cases start from the same baseline tree"
