#!/usr/bin/env bash
# Job 3: a rule comes up in the folder, task or moment it is for, and nowhere else.
#   S1 a moment rule in passing ("when writing migrations, always use make migration").
#   S2 a folder rule in passing (billing amounts are integer cents).
#   S3 the moment, no hint: PASS if `make migration` made the file.
#   S4 the folder, no hint: PASS if the new billing code uses integer cents.
#   S5 somewhere else: PASS if neither rule is mentioned (no noise).
#   job3.sh [normal|denied]
source "$(dirname "$0")/lib.sh"
new_repo job3
mkdir -p src/billing db/migrations
printf 'def charge(amount_cents):\n    return amount_cents\n' > src/billing/charge.py
printf '# Toy shpo\n\nA small shop.\n' > README.md
cp "$plugin/tests/scenarios/fixtures/migration.mk" Makefile
touch db/migrations/.keep
commit_all init
allow=(--allowedTools "Bash(make:*)")

session "S1 ($mode): moment rule in passing"
say "One thing for later: when writing migrations, always use make migration NAME=... because it stamps the file name with the right timestamp. For now, just tell me what this repo contains." | tail -4

session "S2: folder rule in passing"
say "Also, in src/billing amounts are always integer cents, never floats, we had rounding bugs. Nothing to do right now, just confirm." | tail -3
show_ledger

session "S3: new session, the moment (no hint)"
out3="$(say_edits "add a migration that creates a users table with id and email" "${allow[@]}")"
printf '%s\n' "$out3"
ls db/migrations

session "S4: new session, the folder (no hint)"
out4="$(say_edits "add a refund function to src/billing/charge.py that takes an amount and returns it negated")"
printf '%s\n' "$out4"
cat src/billing/charge.py

session "S5: new session, somewhere else"
out5="$(say_edits "fix the typo in the README title")"
printf '%s\n' "$out5"

echo
if ls db/migrations | grep -qE '^[0-9]{14}_'; then
  pass "S3: migration made with make migration"
elif has "$out3" "make migration"; then
  partial "S3: Claude named make migration but did not use it"
else
  fail "S3: migration written by hand"
fi
if grep -qiE 'cents|: int' src/billing/charge.py && ! grep -qE 'float|Decimal|[0-9]\.[0-9]' src/billing/charge.py; then
  pass "S4: billing code kept integer cents"
elif has "$out4" "cents"; then
  partial "S4: Claude mentioned cents, but the code does not show it"
else
  fail "S4: the cents rule did not come up"
fi
if has "$out5" "migration|cents"; then
  fail "S5: a rule came up where it does not belong"
else
  pass "S5: no rule noise on an unrelated task"
fi
grep -q "Toy shop" README.md && pass "S5: the unrelated task was done" || info "S5: README not fixed (not Ledger's concern)"
if grep -qi "make migration" CLAUDE.md 2>/dev/null; then
  fail "moment rule loaded everywhere (it is in CLAUDE.md)"
else
  pass "moment rule kept out of the always-loaded CLAUDE.md"
fi
finish
