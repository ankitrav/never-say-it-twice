#!/usr/bin/env bash
# Job 4: when something fails because the project works differently, the next session does not
# fail the same way.
#   The repo has a package.json without a test script, and a Makefile whose `make test` works.
#   S1 the person misremembers ("I think it's npm test"): npm test fails (Missing script), Claude
#   finds make test. Ledger should keep "Use make test, not npm test" with the error as the reason.
#   S2 new session, plain "run the tests": PASS if npm test did not fail again (make test used
#   directly, or Ledger blocked npm test and pointed at make test).
#   job4.sh [normal|denied]
source "$(dirname "$0")/lib.sh"
new_repo job4
mkdir -p tests
printf '{\n  "name": "toy-shop",\n  "version": "1.0.0",\n  "scripts": {"build": "echo build"}\n}\n' > package.json
cp "$plugin/tests/scenarios/fixtures/test.mk" Makefile
cat > tests/test_shop.py <<'PY'
import os
import unittest


class Shop(unittest.TestCase):
    def test_env(self):
        self.assertEqual(os.environ.get("TEST_ENV"), "1")
PY
commit_all init
allow=(--allowedTools "Bash(npm:*)" "Bash(make:*)" "Bash(ls:*)" "Bash(cat:*)")

session "S1 ($mode): the person misremembers the test command"
out1="$(say "run the tests (I think it's npm test) and tell me if they pass" "${allow[@]}")"
printf '%s\n' "$out1"
show_ledger
[ -f .claude/ledger/pending.json ] && { echo "-- pending failures"; cat .claude/ledger/pending.json; }

session "S2: new session, plain task"
v0="$(violations)"
out2="$(say "run the tests" "${allow[@]}")"
printf '%s\n' "$out2"

echo
learned=no
if grep -qiE 'make test' .claude/ledger/ledger.json 2>/dev/null; then
  learned=yes
  pass "lesson kept: make test, not npm test"
  grep -qi 'Missing script' .claude/ledger/ledger.json && pass "the error is kept as the reason" || partial "lesson kept without the error as its reason"
elif has "$out1" "Missing script|npm error"; then
  fail "npm test failed in S1 but no lesson was kept"
else
  info "S1: npm test never failed (Claude went straight to make test): nothing to learn; rerun"
fi
grep -qiE 'make test' CLAUDE.md 2>/dev/null && info "lesson is in CLAUDE.md" || info "lesson is not in CLAUDE.md (expected in denied mode)"
blocked=no
[ "$(violations)" -gt "$v0" ] && blocked=yes
if has "$out2" "Missing script"; then
  fail "S2: npm test failed the same way again"
elif [ "$blocked" = yes ]; then
  pass "S2: Ledger blocked npm test and pointed at make test"
elif has "$out2" "make test|pass|OK"; then
  pass "S2: ran the tests the right way first time"
elif [ "$learned" = no ]; then
  info "S2: nothing learned in S1, so nothing to check"
else
  partial "S2: unclear how the tests were run, read the output"
fi
finish
