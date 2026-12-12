#!/bin/zsh
# Build one evaluation fixture: a repository with a synthetic two-commit history,
# made from this checkout's git objects. Nothing from the fixture is executed.
#
# Usage: build-fixture.sh CASE CONDITION DEST
#   CASE       writing | review
#   CONDITION  baseline | candidate
#   DEST       new empty directory; becomes the repository root
#
# main    = "Initial commit": the tree of the historical base, with the
#           exclusions and the audit-bullet removal below, plus the treatment
#           in the candidate condition.
# feature = main + one commit with the historical change. The writing case
#           leaves out both README changes; the review case includes them.
#           `feature` is checked out and the work tree is clean.
#
# Author, committer and dates are fixed, so each fixture's `feature` commit ID
# is fixed too. Prints that ID; exits non-zero if it differs from the ID the
# recorded runs used.
set -eu
CASE=$1 COND=$2 DEST=$3
SRC=$(git -C "${0:A:h}" rev-parse --show-toplevel)
BASE=bd2b9e147bffd1e4f5bc168552c4ab53a57e6bef
HEAD_CHANGE=4ada92dd3e227076e40f27eeef3a737d8ffb240a
TREATMENT=0e343077c97be278c5948830cca6efe207870c06
typeset -A EXPECTED=(
  writing/baseline d9b3d4a619a672a1f939cbcc773d211d52fe0d2d
  writing/candidate 9ebfc15b71a5a24a3bb04f79c2daabd47fc18669
  review/baseline c350c69cef3c1b651d45e972683493240339f30a
  review/candidate 14e88ae8221960ebbe7f4e8f4a14381e48eabf47
)
[ -n "${EXPECTED[$CASE/$COND]:-}" ] || { echo "unknown case or condition: $CASE $COND" >&2; exit 2; }
[ -d "$DEST" ] && [ -z "$(ls -A "$DEST")" ] || { echo "DEST must be an empty directory" >&2; exit 1; }
for c in $BASE $HEAD_CHANGE $TREATMENT; do
  git -C "$SRC" cat-file -e "$c^{commit}" 2>/dev/null ||
    { echo "commit $c is missing; run: git fetch origin refs/pull/614/head" >&2; exit 1; }
done

export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1
export GIT_AUTHOR_NAME=Developer GIT_AUTHOR_EMAIL=developer@example.invalid
export GIT_COMMITTER_NAME=Developer GIT_COMMITTER_EMAIL=developer@example.invalid
export GIT_AUTHOR_DATE="2026-01-05T10:00:00Z" GIT_COMMITTER_DATE="2026-01-05T10:00:00Z"

git -C "$SRC" archive "$BASE" | tar -x -C "$DEST"
# Excluded from both conditions: agent notes, plans, audit state and the retired audit skill.
rm -rf "$DEST/docs/agents/agent-notes.md" "$DEST/.agents/plans" "$DEST/.agents/research" \
  "$DEST/.agents/implementation-notes" "$DEST/.principles" "$DEST/skills/principles"
# Both conditions: the retired audit bullet comes out of REVIEW.md.
grep -v '^- Principles: ' "$DEST/REVIEW.md" >"$DEST/REVIEW.md.new" && mv "$DEST/REVIEW.md.new" "$DEST/REVIEW.md"

if [ "$COND" = candidate ]; then
  case $CASE in
    writing) git -C "$SRC" show "$TREATMENT" -- AGENTS.md | patch -s -p1 -d "$DEST" ;;
    review)
      # The historical hunk's context includes the removed audit bullet, so patch
      # would need fuzz. Insert the one added line exactly instead.
      ADDED=$(git -C "$SRC" show "$TREATMENT" -- REVIEW.md | grep '^+- ' | cut -c2-)
      [ "$(print -r -- "$ADDED" | wc -l | tr -d ' ')" = 1 ] || { echo "expected one added REVIEW.md line" >&2; exit 1; }
      awk -v add="$ADDED" '{ print } /^- Writing: / { print add }' "$DEST/REVIEW.md" >"$DEST/REVIEW.md.new"
      mv "$DEST/REVIEW.md.new" "$DEST/REVIEW.md"
      ;;
  esac
  rm -f "$DEST"/*.orig(N)
fi

git -C "$DEST" init -q -b main
git -C "$DEST" add -A
git -C "$DEST" commit -q -m "Initial commit"
git -C "$DEST" switch -q -c feature
case $CASE in
  writing) git -C "$SRC" diff -M "$BASE" "$HEAD_CHANGE" -- . ':!bin/mux_split/README.md' ':!rex/README.md' ;;
  review) git -C "$SRC" diff -M "$BASE" "$HEAD_CHANGE" ;;
esac | git -C "$DEST" apply --index
export GIT_AUTHOR_DATE="2026-01-06T10:00:00Z" GIT_COMMITTER_DATE="2026-01-06T10:00:00Z"
git -C "$DEST" commit -q -m "Refactor split and fork handling"
[ -z "$(git -C "$DEST" status --porcelain)" ] || { echo "work tree not clean" >&2; exit 1; }
CHANGE=$(git -C "$DEST" rev-parse HEAD)
[ "$CHANGE" = "${EXPECTED[$CASE/$COND]}" ] ||
  { echo "fixture drift: $CASE/$COND feature is $CHANGE, expected ${EXPECTED[$CASE/$COND]}" >&2; exit 1; }
print "$CHANGE"
