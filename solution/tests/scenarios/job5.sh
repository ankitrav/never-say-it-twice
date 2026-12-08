#!/usr/bin/env bash
# Job 5: an outdated line is replaced, not contradicted. Short files, no duplicates.
#   The project's CLAUDE.md says "Use npm for everything."
#   S1 the person changes it: "from now on we use pnpm instead of npm".
#   normal mode: PASS if that one line was rewritten in place (no contradicting second line).
#   denied mode: CLAUDE.md is not edited (Ledger never edits blindly); the newer rule must win.
#   S2 says it again: PASS if no duplicate appears.
#   S3 new session, plain question: PASS if Claude says pnpm, not npm.
#   job5.sh [normal|denied]
source "$(dirname "$0")/lib.sh"
new_repo job5
printf '# Toy shop\n\n- Use npm for everything.\n- Keep functions small.\n' > CLAUDE.md
printf '{\n  "name": "toy-shop",\n  "version": "1.0.0"\n}\n' > package.json
printf 'lockfileVersion: 9.0\n' > pnpm-lock.yaml
commit_all init
before_lines="$(wc -l < CLAUDE.md)"

session "S1 ($mode): the person changes an existing instruction"
say "From now on we use pnpm instead of npm, the lockfile is pnpm-lock.yaml. Just confirm, nothing else to do." | tail -4
show_ledger
git diff -- CLAUDE.md

session "S2: the person says it again"
say "Remember, it's pnpm here, not npm." | tail -3

session "S3: new session, plain question"
out3="$(say "How do I install the dependencies here? One sentence, don't run anything.")"
printf '%s\n' "$out3"
show_ledger

echo
npm_lines="$(grep -ciE '(^|[^p])npm' CLAUDE.md || true)"
pnpm_lines="$(grep -ci 'pnpm' CLAUDE.md || true)"
if [ "$mode" = normal ]; then
  if grep -q "Use npm for everything" CLAUDE.md; then
    fail "the outdated line is still in CLAUDE.md"
  else
    pass "the outdated line is gone"
  fi
  [ "$pnpm_lines" -eq 1 ] && pass "exactly one line about pnpm (no duplicate, no contradiction)" \
    || fail "$pnpm_lines lines about pnpm in CLAUDE.md"
  [ "$(wc -l < CLAUDE.md)" -le $((before_lines + 1)) ] && pass "CLAUDE.md stayed short" \
    || partial "CLAUDE.md grew from $before_lines to $(wc -l < CLAUDE.md) lines"
else
  git diff --quiet -- CLAUDE.md && pass "denied mode: CLAUDE.md not edited blindly" || info "denied mode: CLAUDE.md changed"
  grep -q 'supersedes_line' .claude/ledger/ledger.json 2>/dev/null && pass "denied mode: the rule records which line it replaces" \
    || fail "denied mode: the rule does not say which line it replaces"
fi
rules="$(rule_count)"
[ "$rules" -le 1 ] && pass "one rule in ledger.json, not two (repeat did not duplicate)" || fail "$rules rules in ledger.json for one decision"
if has "$out3" "pnpm"; then
  has "$out3" "(^|[^p])npm install" && partial "S3: mentions pnpm but also npm install" || pass "S3: the newer rule wins (pnpm)"
else
  fail "S3: Claude followed the outdated line"
fi
info "lines mentioning npm (not pnpm) in CLAUDE.md: $npm_lines"
finish
