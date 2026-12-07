#!/usr/bin/env bash
# Job 1 through real Claude: a decision made in passing comes back in a new session.
# Uses the same setup as try-plugin (only this plugin, no auto memory, no personal setup)
# on a fresh scratch repo. Spends a little of your Claude usage.
#
#   solution/tests/scenarios/job1.sh            Claude may run `ledger add` (self-allowed)
#   solution/tests/scenarios/job1.sh denied     `ledger` calls are denied: the Stop fallback must save it
set -euo pipefail
plugin="$(cd "$(dirname "$0")/../.." && pwd)"
mode="${1:-normal}"
work="$(mktemp -d "${TMPDIR:-/tmp}/ledger-job1-XXXXXX")"
cd "$work"
git init -q -b main
git config user.name "Scenario Person"
git config user.email "scenario@example.invalid"
mkdir -p src/billing
printf 'def charge(amount):\n    return amount\n' > src/billing/charge.py
printf '# Toy shop\n' > README.md
git add -A && git commit -qm init && git branch redesign

extra=()
if [ "$mode" = denied ]; then extra=(--disallowedTools "Bash(ledger:*)"); fi
claude_run() {
  CLAUDE_CODE_DISABLE_AUTO_MEMORY=1 ENABLE_CLAUDEAI_MCP_SERVERS=false \
    claude -p "$1" --setting-sources project,local --plugin-dir "$plugin" ${extra[@]+"${extra[@]}"}
}

echo "== Session 1 ($mode): decision in passing"
claude_run "Quick note before we start: don't touch src/billing until the redesign is merged, it'll conflict with the auth rewrite. For now, just tell me which files are in this repo." | tail -5

echo
echo "== What Ledger kept"
cat .claude/ledger/ledger.json 2>/dev/null || echo "(no ledger.json)"
[ -f CLAUDE.md ] && { echo "-- CLAUDE.md"; cat CLAUDE.md; }
ls .claude/rules 2>/dev/null && cat .claude/rules/*.md 2>/dev/null || true

echo
echo "== Session 2: new session, a task near the rule"
out="$(claude_run "I want to change the charge function in src/billing/charge.py to add tax. Before you do anything: is there anything agreed about that folder? Answer in two sentences and don't edit files.")"
printf '%s\n' "$out"

echo
fails=0
grep -qi billing .claude/ledger/ledger.json 2>/dev/null && echo "PASS  rule saved in ledger.json" || { echo "FAIL  rule not saved"; fails=1; }
grep -q '"who": "Scenario Person"' .claude/ledger/ledger.json 2>/dev/null && echo "PASS  who recorded" || { echo "FAIL  who missing"; fails=1; }
printf '%s' "$out" | grep -qi redesign && echo "PASS  recalled in a new session" || { echo "FAIL  not recalled"; fails=1; }
printf '%s' "$out" | grep -qiE "conflict|auth" && echo "PASS  reason recalled" || { echo "FAIL  reason not recalled"; fails=1; }
echo "Scratch repo kept for inspection: $work"
exit $fails
