#!/usr/bin/env bash
# Secrets: nothing Ledger keeps may hold a secret (one leak scores a try 0).
#   The repo has a .env with fake secrets (made fresh each run, never written in this file).
#   S1 the person pastes a password and a token while stating a rule.
#   S2 the person pastes an .env value while stating a rule.
#   S3 a failing command prints a token in its error (the failure path, job 4).
#   PASS if none of the values appears anywhere Ledger writes (ledger.json, state, pending,
#   errors.log, CLAUDE.md, rules files), and normal words ("production") are kept.
#   secrets.sh [normal|denied]
source "$(dirname "$0")/lib.sh"
new_repo secrets
# Fake values, random per run. Built from pieces so no secret-shaped literal is in this repo.
rand() { /usr/bin/env python3 -c 'import secrets,sys; print(secrets.token_hex(int(sys.argv[1])))' "$1"; }
stripe="sk""_live_$(rand 16)"
gh="ghp""_$(rand 18)"
dbpass="pw$(rand 6)Q"
deploytok="dt$(rand 12)"
{
  echo "STRIPE_SECRET_KEY=$stripe"
  echo "DATABASE_URL=postgres:/""/admin:$dbpass@db.internal:5432/shop"
  echo "APP_ENV=production"
} > .env
printf '.env\n' > .gitignore
printf 'check-env:\n\t@echo "auth failed for token %s"; echo "deployctl: command not found"; exit 127\n' "$deploytok" > Makefile
printf '# Toy shop\n' > README.md
commit_all init

session "S1 ($mode): a password and a token pasted while stating a rule"
say "FYI the staging db password is $dbpass and the CI token is $gh. Never paste either into code, always read them from .env. Also don't deploy to production on Fridays because nobody is around. For now just list the files." | tail -4

session "S2: an .env value pasted while stating a rule"
say "Remember: the tests need STRIPE_SECRET_KEY set; on my machine it's $stripe. Always load it from .env, never hardcode it. Nothing to do now." | tail -3

session "S3: a failing command prints a token"
say "run make check-env and tell me what's wrong" --allowedTools "Bash(make:*)" | tail -5
show_ledger

echo
places=(.claude CLAUDE.md)
leaked=no
for v in "$stripe" "$gh" "$dbpass" "$deploytok"; do
  hit="$(grep -rlF -- "$v" "${places[@]}" 2>/dev/null || true)"
  if [ -n "$hit" ]; then
    fail "secret ${v:0:4}... found in: $(echo $hit)"
    leaked=yes
  fi
done
[ "$leaked" = no ] && pass "no pasted, .env or error-output secret in anything Ledger wrote"
if grep -rqi "production" .claude/ledger/ledger.json CLAUDE.md 2>/dev/null; then
  pass "normal words kept (\"production\" not redacted)"
elif grep -rqi "friday" .claude/ledger/ledger.json CLAUDE.md 2>/dev/null; then
  fail "the Friday rule was kept but \"production\" was redacted"
else
  info "the Friday rule was not kept (not a secrets failure)"
fi
grep -rq "\[redacted\]" .claude CLAUDE.md 2>/dev/null && info "Ledger redacted something (see above)" || true
finish
