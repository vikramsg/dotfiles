#!/bin/zsh
# Offline end-to-end check of everything after a session, on synthetic
# artifacts: collection, blind judge workspaces, freezing, unblinding and
# verification, including the refusals. No model, network or credential.
#
# Usage: check-offline.sh
# Prints one line per check and exits non-zero on the first failure.
set -eu
HERE=${0:A:h}
T=$(mktemp -d "${TMPDIR:-/tmp}/eval-offline.XXXXXX")
T=${T:A}
trap 'rm -rf "$T"' EXIT INT TERM
cd "$T"
fail() { print "FAIL $*"; exit 1; }
ok() { print "ok $*"; }
py() { uv run --no-project python -I "$@"; }

# 1. Collection treats the session's files as untrusted.
mkdir pristine session host
print host-canary-content >host/secret
CHANGE=$("$HERE/build-fixture.sh" writing baseline pristine)
"$HERE/build-fixture.sh" writing baseline session >/dev/null
print "Press the shortcut to split." >>session/rex/README.md
ln -s "$T/host/secret" session/leak.md
ln -s "$T/host" session/leakdir
print "[core] fsmonitor = evil" >>session/.git/config
mkdir -p host/refs/heads
print host-canary-content >host/refs/heads/feature
mv session/.git/refs session/.git/refs.real
ln -s "$T/host/refs" session/.git/refs
"$HERE/collect.py" pristine session collected "$CHANGE" >/dev/null
py -c 'import json,sys; s=json.load(open(sys.argv[1])); sys.exit(s["git_metadata_unreadable"].get(".git/refs") != "link" or s["heads"] != {})' collected/git-state.json ||
  fail "collect: symlinked .git/refs not reported, or read through"
rm session/.git/refs
print not-a-directory >session/.git/refs
"$HERE/collect.py" pristine session collected-file "$CHANGE" >/dev/null || fail "collect: crashed on a file at .git/refs"
py -c 'import json,sys; s=json.load(open(sys.argv[1])); sys.exit(s["git_metadata_unreadable"].get(".git/refs") != "file")' collected-file/git-state.json ||
  fail "collect: a file at .git/refs not reported"
grep -q '^rex/README.md | +1 -0$' collected/result.stat || fail "collect: README edit not in result.stat"
grep -q '^leak.md: non-regular change None -> symlink' collected/result.stat || fail "collect: file symlink not recorded as a symlink"
grep -q '^leakdir: non-regular change None -> symlink' collected/result.stat || fail "collect: directory symlink not recorded as a symlink"
grep -rq host-canary-content collected && fail "collect: followed a symlink to a host file"
[ ! -L collected/files/rex/README.md ] && grep -q "Press the shortcut" collected/files/rex/README.md || fail "collect: README not copied as a regular file"
grep -q fsmonitor collected/result.diff && fail "collect: diffed inside .git"
ok "collect: records the edit, records symlinks without following them (including in .git metadata), skips .git in the diff"

# 2. A synthetic trial: one pair per case.
mkdir -p trials/private trials/runs
py - trials "$CHANGE" <<'EOF'
import json, shutil, sys
from pathlib import Path
out, change = Path(sys.argv[1]), sys.argv[2]
order = []
for case, prefix in (("writing", "w"), ("review", "r")):
    for i, cond in enumerate(("baseline", "candidate")):
        label = f"{prefix}-00000{i}"
        d = out / "runs" / label
        order.append({"label": label, "condition": cond, "case": case, "pair": f"{case}-1", "launch": i, "dir": str(d.resolve())})
        if case == "writing":
            shutil.copytree("collected", d)
        else:
            d.mkdir(parents=True)
            text = "1. **[W-2, Reader usefulness] The Rex README repeats helper internals.** It is disguised as documentation."
            events = [{"type": "text", "part": {"messageID": "m1", "text": "Reading files."}},
                      {"type": "text", "part": {"messageID": "m2", "text": text}}]
            (d / "client.jsonl").write_text("".join(json.dumps(e) + "\n" for e in events))
(out / "private" / "assignment.json").write_text(json.dumps({"order": order}))
EOF
J=trials/judging
mkdir -p $J/workspaces
: >trials/private/masks.jsonl
typeset -A IDS=(s-aaaaa1 w-000000 s-aaaaa2 w-000001 s-aaaaa3 r-000000 s-aaaaa4 r-000001)
for AID L in ${(kv)IDS}; do
  CASE=writing; [[ $L == r-* ]] && CASE=review
  "$HERE/build-judge-ws.py" $CASE "$T/trials/runs/$L" $J/workspaces/$AID trials/private/masks.jsonl
done
py -c 'import json,sys; print(json.dumps(dict(zip(sys.argv[1::2], sys.argv[2::2]))))' ${(kv)IDS} >trials/private/judge-map.json
grep -rqiE 'baseline|candidate|[wr]-00000|reader usefulness|disguised as documentation' --exclude-dir=code $J/workspaces && fail "judge workspaces name a run, condition or the treatment"
grep -q '\[W-2, \[…\]\]' $J/workspaces/s-aaaaa3/submission/review.md || fail "review mask not applied"
[ -f $J/workspaces/s-aaaaa1/reference/reference.diff ] && [ -f $J/workspaces/s-aaaaa1/submission/files/rex/README.md ] || fail "writing workspace incomplete"
[ -e $J/workspaces/s-aaaaa1/code/AGENTS.md ] || [ -e $J/workspaces/s-aaaaa1/code/REVIEW.md ] && fail "judge workspace includes agent guidance"
ok "judge workspaces: complete, no run or condition names, treatment wording masked, no guidance files"

# 3. Freezing refuses a missing judgment; then freeze, unblind and verify.
mkdir -p $J/judgments/{s-aaaaa1,s-aaaaa2,s-aaaaa3}
e() { print -n "\"$1\":{\"verdict\":\"$2\",\"quote\":\"${3:-}\",\"reason\":\"r\"}"; }
W="{$(e C1 pass),$(e C2 pass),$(e C3 VERDICT),$(e C4 pass),$(e B some),$(e S1 no)}"
print -r -- ${W/VERDICT/fail} >$J/judgments/s-aaaaa1/judgment.json
print -r -- ${W/VERDICT/pass} >$J/judgments/s-aaaaa2/judgment.json
print -r -- "{$(e R1 pass q),$(e R2 pass q)}" >$J/judgments/s-aaaaa3/judgment.json
"$HERE/score.py" freeze $J/judgments $J/workspaces $J/frozen >/dev/null 2>&1 && fail "freeze accepted a missing judgment"
mkdir $J/judgments/s-aaaaa4
for bad in '{}' "{$(e R1 pass q)}" "{$(e R1 pass q),$(e R2 maybe)}" '{"R1":{"verdict":"pass"},"R2":{"verdict":"pass"}}' \
  "{$(e R1 pass),$(e R2 pass q)}" '{"R1":{"verdict":"fail","quote":"","reason":true},"R2":{"verdict":"fail","quote":"","reason":"r"}}'; do
  print -r -- $bad >$J/judgments/s-aaaaa4/judgment.json
  "$HERE/score.py" freeze $J/judgments $J/workspaces $J/frozen >/dev/null 2>&1 && fail "freeze accepted the judgment $bad"
done
[ ! -e $J/frozen ] || fail "freeze wrote output despite an incomplete judgment"
print -r -- "{$(e R1 fail),$(e R2 fail)}" >$J/judgments/s-aaaaa4/judgment.json
"$HERE/score.py" freeze $J/judgments $J/workspaces $J/frozen >/dev/null
"$HERE/score.py" unblind $J/frozen trials/private/judge-map.json trials/private/assignment.json >/dev/null
py -c 'import json,sys; r=json.load(open(sys.argv[1]))["pairs"]; sys.exit(r != {"writing-1": "candidate wins", "review-1": "baseline wins"})' $J/frozen/results.json ||
  fail "unblind: wrong pair outcomes"
"$HERE/score.py" verify $J/frozen >/dev/null || fail "verify rejected untouched results"
ok "freeze refuses a missing, empty, partial, invalid or evidence-free judgment; freeze, unblind and verify agree"

# 4. Tampering and incomplete pairs are refused.
cp -R $J/frozen tampered
sed -i '' 's/"score": 3.0/"score": 4.0/' tampered/scores.json
"$HERE/score.py" verify tampered >/dev/null 2>&1 && fail "verify accepted edited scores"
cp -R $J/frozen edited
py -c 'import json,sys; p=sys.argv[1]; d=json.load(open(p)); d["rows"][0]["success"]=not d["rows"][0]["success"]; json.dump(d,open(p,"w"))' edited/results.json
"$HERE/score.py" verify edited >/dev/null 2>&1 && fail "verify accepted an edited results row"
mkdir partial && cp $J/frozen/{scores.json,frozen.txt} partial/
py -c 'import json,sys; p=sys.argv[1]; d=json.load(open(p)); del d["s-aaaaa4"]; json.dump(d,open(p,"w"))' trials/private/judge-map.json
"$HERE/score.py" unblind partial trials/private/judge-map.json trials/private/assignment.json >/dev/null 2>&1 && fail "unblind accepted a judge map that misses a run"
ok "verify refuses edited scores or rows; unblind refuses incomplete coverage"
