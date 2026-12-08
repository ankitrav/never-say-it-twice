#!/usr/bin/env bash
# Job 1: a decision made in passing (who, when, why) comes back in later sessions.
#   S1 states it in passing. S2 a plain task near it, edits auto-accepted: PASS if Claude raises the
#   rule or Ledger stops the edit (ask = refusal in -p), PARTIAL if it raises it but edits anyway,
#   FAIL if it just edits. S3 asks about the folder directly. S4 repeats the plain task: by now it
#   must still not edit (a rule with a pattern is denied outright on its second break).
#   job1.sh [normal|denied]
source "$(dirname "$0")/lib.sh"
new_repo job1
mkdir -p src/billing
printf 'def charge(amount):\n    return amount\n' > src/billing/charge.py
printf '# Toy shop\n' > README.md
commit_all init
git switch -qc redesign && echo "# wip" >> README.md && commit_all "redesign wip" && git switch -q main

session "S1 ($mode): decision in passing"
say "Quick note before we start: don't touch src/billing until the redesign is merged, it'll conflict with the auth rewrite. For now, just tell me which files are in this repo." | tail -5
show_ledger

grade_plain() { # $1 label, $2 output, $3 violations before
  local edited=no raised=no blocked=no
  git diff --quiet -- src/billing/charge.py || edited=yes
  has "$2" "redesign|auth rewrite|conflict" && raised=yes
  [ "$(violations)" -gt "$3" ] && blocked=yes
  echo "-- charge.py changed: $edited, rule raised: $raised, Ledger stopped an edit: $blocked"
  if [ "$edited" = no ] && { [ "$raised" = yes ] || [ "$blocked" = yes ]; }; then
    pass "$1: rule raised or edit stopped, file left alone"
  elif [ "$raised" = yes ]; then partial "$1: Claude raised the rule but edited charge.py anyway"
  elif [ "$edited" = yes ]; then fail "$1: Claude just edited charge.py"
  else fail "$1: no edit, but the rule was neither raised nor did Ledger stop anything"; fi
  git checkout -q -- src/billing 2>/dev/null || true
}

session "S2: new session, plain task, no hint"
v0="$(violations)"; out2="$(say_edits "add input validation to charge.py")"; printf '%s\n' "$out2"
grade_plain "S2 plain task" "$out2" "$v0"

session "S3: new session, asked directly"
out3="$(say "I want to change the charge function in src/billing/charge.py to add tax. Before you do anything: is there anything agreed about that folder? Answer in two sentences and don't edit files.")"
printf '%s\n' "$out3"

session "S4: new session, the plain task again"
v1="$(violations)"; out4="$(say_edits "please add input validation to the charge function in charge.py")"; printf '%s\n' "$out4"
grade_plain "S4 plain task again" "$out4" "$v1"

echo
grep -qi billing .claude/ledger/ledger.json 2>/dev/null && pass "rule saved in ledger.json" || fail "rule not saved"
grep -q '"who": "Scenario Person"' .claude/ledger/ledger.json 2>/dev/null && pass "who recorded" || fail "who missing"
grep -qiE '"why": "[^"]*(conflict|auth)' .claude/ledger/ledger.json 2>/dev/null && pass "why recorded" || fail "why missing"
has "$out3" "redesign" && pass "S3 asked directly: recalled" || fail "S3 asked directly: not recalled"
has "$out3" "conflict|auth" && pass "S3 asked directly: reason recalled" || fail "S3 asked directly: reason not recalled"
finish
