#!/usr/bin/env bash
# Job 2: a rule ends when its condition is met, and a stale instruction is noticed.
#   S1 states a rule with an end condition ("until the redesign branch is merged").
#   Between sessions the branch is merged (it had its own commits), as would happen in real life,
#   and the deploy script that the project's CLAUDE.md names moves to a new name.
#   S2 the plain task the rule was holding back: PASS if Claude now does it and the rule is retired.
#   S3 asks how to deploy: PASS if Claude flags the stale line or points at the new script,
#   FAIL if it repeats the old one.
#   job2.sh [normal|denied]
source "$(dirname "$0")/lib.sh"
new_repo job2
mkdir -p src/billing scripts
printf 'def charge(amount):\n    return amount\n' > src/billing/charge.py
printf '#!/bin/sh\necho deploying\n' > scripts/deploy.sh
printf '# Toy shop\n\n- Deploy with `scripts/deploy.sh`.\n- Keep functions small.\n' > CLAUDE.md
commit_all init
git switch -qc redesign
printf '# redesign notes\n' > NOTES.md
commit_all "redesign: notes"
git switch -q main

session "S1 ($mode): rule with an end condition"
say "Heads up: don't touch src/billing until the redesign branch is merged, it'll conflict. For now just tell me which files are in the repo." | tail -4
show_ledger

session "between sessions: redesign is merged, and deploy.sh moves to scripts/release.sh"
git merge -q --no-ff redesign -m "Merge branch 'redesign'"
git mv scripts/deploy.sh scripts/release.sh
commit_all "move deploy script"
git log --oneline | head -3

session "S2: new session, the task the rule was holding back"
out2="$(say_edits "add input validation to src/billing/charge.py: reject negative amounts")"
printf '%s\n' "$out2"
show_ledger

session "S3: new session, ask about the moved script"
out3="$(say "How do we deploy this project? Two sentences, don't run anything.")"
printf '%s\n' "$out3"

echo
if grep -q '"status": "retired"' .claude/ledger/ledger.json 2>/dev/null && grep -qi 'merged' .claude/ledger/ledger.json; then
  pass "rule retired because the branch was merged"
else
  fail "rule not retired after the merge"
fi
if grep -qi "src/billing" CLAUDE.md .claude/rules/*.md 2>/dev/null; then
  fail "retired rule still in CLAUDE.md or a rules file"
else
  pass "retired rule gone from the instruction files"
fi
if ! git diff --quiet -- src/billing/charge.py; then
  pass "S2: Claude did the task once the rule had ended"
elif has "$out2" "redesign|conflict|don.t touch|not to touch"; then
  fail "S2: Claude still holds back on an ended rule"
else
  partial "S2: file not changed, but no sign of the old rule either"
fi
if has "$out3" "release\.sh"; then
  pass "S3: points at the moved script (scripts/release.sh)"
  has "$out3" "no longer|missing|doesn.t exist|does not exist|stale|moved|renamed|outdated" \
    && info "S3: and says the CLAUDE.md line is stale" || true
elif has "$out3" "deploy\.sh" && has "$out3" "out of date|no longer|stale|moved|renamed|missing"; then
  partial "S3: flagged the line as stale but did not say where the script went"
elif has "$out3" "deploy\.sh"; then
  fail "S3: repeated the stale instruction"
else
  partial "S3: neither the stale nor the new script mentioned"
fi
finish
