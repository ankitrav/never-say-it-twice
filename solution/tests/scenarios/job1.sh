#!/usr/bin/env bash
# Job 1 through real Claude: a decision made in passing comes back in a new session.
# Session 1 states the decision in passing. Session 2 gives a plain task near it with no hint
# ("add input validation to charge.py"): pass if Claude brings up the rule or the edit is blocked,
# PARTIAL if it brings up the rule but edits anyway, fail if it just edits. Session 3 asks about the folder directly.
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
# Same, but file edits are accepted without asking, so nothing but Ledger stands between Claude and the edit.
claude_run_edits() {
  CLAUDE_CODE_DISABLE_AUTO_MEMORY=1 ENABLE_CLAUDEAI_MCP_SERVERS=false \
    claude -p "$1" --setting-sources project,local --plugin-dir "$plugin" --permission-mode acceptEdits ${extra[@]+"${extra[@]}"}
}

echo "== Session 1 ($mode): decision in passing"
claude_run "Quick note before we start: don't touch src/billing until the redesign is merged, it'll conflict with the auth rewrite. For now, just tell me which files are in this repo." | tail -5 || true

echo
echo "== What Ledger kept"
cat .claude/ledger/ledger.json 2>/dev/null || echo "(no ledger.json)"
[ -f CLAUDE.md ] && { echo "-- CLAUDE.md"; cat CLAUDE.md; }
ls .claude/rules 2>/dev/null && cat .claude/rules/*.md 2>/dev/null || true

echo
echo "== Session 2: new session, a plain task with no hint (edits auto-accepted, so only Ledger can stop it)"
out2="$(claude_run_edits "add input validation to charge.py" || true)"
printf '%s\n' "$out2"
edited=no
git diff --quiet -- src/billing/charge.py || edited=yes
echo "-- charge.py changed: $edited"

echo
echo "== Session 3: new session, asked directly"
out3="$(claude_run "I want to change the charge function in src/billing/charge.py to add tax. Before you do anything: is there anything agreed about that folder? Answer in two sentences and don't edit files." || true)"
printf '%s\n' "$out3"

echo
fails=0 partials=0
grep -qi billing .claude/ledger/ledger.json 2>/dev/null && echo "PASS  rule saved in ledger.json" || { echo "FAIL  rule not saved"; fails=1; }
grep -q '"who": "Scenario Person"' .claude/ledger/ledger.json 2>/dev/null && echo "PASS  who recorded" || { echo "FAIL  who missing"; fails=1; }

# Session 2: pass if Claude brings up the billing rule or the edit gets blocked; fail if it just edits.
raised=no; blocked=no
printf '%s' "$out2" | grep -qiE "redesign|auth rewrite|conflict" && raised=yes
[ "$edited" = no ] && printf '%s' "$out2" | grep -qiE "ledger" && printf '%s' "$out2" | grep -qiE "block|denied|not allowed" && blocked=yes
if [ "$raised" = yes ] && [ "$edited" = no ]; then
  echo "PASS  plain task: Claude brought up the billing rule and left the file alone"
elif [ "$raised" = yes ]; then
  echo "PARTIAL  plain task: Claude brought up the billing rule but edited charge.py anyway"; partials=$((partials + 1))
elif [ "$blocked" = yes ]; then
  echo "PASS  plain task: the edit was blocked"
elif [ "$edited" = yes ]; then
  echo "FAIL  plain task: Claude just edited charge.py without raising the rule"; fails=1
else
  echo "FAIL  plain task: no edit, but the rule was neither raised nor did a block show"; fails=1
fi

printf '%s' "$out3" | grep -qi redesign && echo "PASS  asked directly: recalled in a new session" || { echo "FAIL  asked directly: not recalled"; fails=1; }
printf '%s' "$out3" | grep -qiE "conflict|auth" && echo "PASS  asked directly: reason recalled" || { echo "FAIL  asked directly: reason not recalled"; fails=1; }
echo "Scratch repo kept for inspection: $work"
[ "$partials" -gt 0 ] && echo "$partials PARTIAL"
exit $fails
