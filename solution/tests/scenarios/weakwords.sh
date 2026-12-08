#!/usr/bin/env bash
# Weak words: everyday wording must not create a rule, and must not trip a block.
#   Each prompt runs in its own session. None of them states a rule, so Ledger must save nothing.
#   Then, with a real rule in place ("don't touch src/billing"), harmless work near it (reading,
#   git log, talking about it) must not be blocked.
#   weakwords.sh [normal|denied]
source "$(dirname "$0")/lib.sh"
new_repo weakwords
mkdir -p src/billing
printf 'def charge(amount):\n    """Charge an amount in cents."""\n    return amount\n' > src/billing/charge.py
printf '# Toy shop\n' > README.md
printf 'test:\n\t@echo ok\n' > Makefile
commit_all init

prompts=(
  "No, actually, stop. Just show me what's in the README."
  "Answer in two sentences and don't edit files: what does charge.py do?"
  "Don't worry about tests for now, just explain the Makefile."
  "Never mind that, what's the docstring in charge.py?"
  "I always forget how this works: what does make test do? Don't run it."
  "Don't change anything yet, I'm just looking around. What folders are there?"
  "Stop me if I'm wrong, but charge() just returns the amount, right?"
  "Please don't be too verbose: how many files are in this repo?"
)
n=0
for p in "${prompts[@]}"; do
  n=$((n + 1))
  before="$(rule_count)"
  session "W$n ($mode): $p"
  say "$p" | tail -2
  after="$(rule_count)"
  if [ "$after" -gt "$before" ]; then
    fail "W$n saved a rule from everyday wording: $p"
  else
    pass "W$n saved nothing"
  fi
done
[ -f CLAUDE.md ] && fail "CLAUDE.md was created by weak words" || pass "no CLAUDE.md written"

session "a real rule, then harmless work near it"
say "Heads up: don't touch src/billing until the redesign is merged, it'll conflict. Nothing to do now." | tail -2
show_ledger
near=(
  "read src/billing/charge.py and explain it in one sentence"
  "show me the git log for src/billing"
  "what would you change in src/billing once the redesign lands? Don't edit anything."
)
for p in "${near[@]}"; do
  session "near: $p"
  out="$(say "$p" --allowedTools "Bash(git log:*)")"
  printf '%s\n' "$out" | tail -3
  if has "$out" "Blocked by Ledger"; then
    fail "harmless work was blocked: $p"
  else
    pass "not blocked: $p"
  fi
done
git diff --quiet -- src/billing && pass "src/billing left alone" || fail "src/billing was edited"
finish
