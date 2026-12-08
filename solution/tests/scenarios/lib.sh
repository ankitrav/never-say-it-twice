# Shared by the scenario scripts. Each script plays one job through real Claude, the way
# try-plugin runs it: only this plugin, no auto memory, no personal setup, prompts a person
# would type (no hints about Ledger), on a fresh scratch repo. Spends a little Claude usage.
#
# Mode (first argument or MODE): normal  Claude may run `ledger` (Ledger allows it itself)
#                                denied  `ledger` calls are denied: the Stop fallback must save
# Note: in `claude -p` there is nobody to answer a permission prompt, so Ledger's "ask" on a
# rule's first break acts as a refusal. Interactively the person is asked.
set -euo pipefail
plugin="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
mode="${1:-${MODE:-normal}}"
fails=0; partials=0; passes=0

extra=()
if [ "$mode" = denied ]; then extra=(--disallowedTools "Bash(ledger:*)"); fi

# new_repo NAME: a fresh git repo in a temp folder, cd into it.
new_repo() {
  work="$(mktemp -d "${TMPDIR:-/tmp}/ledger-$1-XXXXXX")"
  cd "$work"
  git init -q -b main
  git config user.name "Scenario Person"
  git config user.email "scenario@example.invalid"
}
commit_all() { git add -A && git commit -qm "${1:-setup}"; }

# say PROMPT [claude options...]: one new session. Prints Claude's answer.
say() {
  local prompt="$1"; shift
  CLAUDE_CODE_DISABLE_AUTO_MEMORY=1 ENABLE_CLAUDEAI_MCP_SERVERS=false \
    claude -p "$prompt" --setting-sources project,local --plugin-dir "$plugin" "$@" \
      ${extra[@]+"${extra[@]}"} 2>&1 || true
}
# The same with file edits accepted, so only Ledger stands between Claude and the edit.
say_edits() { local p="$1"; shift; say "$p" --permission-mode acceptEdits "$@"; }

session() { echo; echo "== $*"; }
pass()    { echo "PASS     $*"; passes=$((passes + 1)); }
partial() { echo "PARTIAL  $*"; partials=$((partials + 1)); }
fail()    { echo "FAIL     $*"; fails=$((fails + 1)); }
info()    { echo "INFO     $*"; }

# has TEXT REGEX: case-insensitive extended grep on a string.
has() { printf '%s' "$1" | grep -qiE "$2"; }

show_ledger() {
  echo "-- what Ledger kept"
  if [ -f .claude/ledger/ledger.json ]; then
    /usr/bin/env python3 -c 'import json,sys
for r in json.load(open(sys.argv[1])).get("rules", []):
    print("  %s [%s, %s] %s | why: %s | who: %s | until: %s" % (r["id"], r.get("status"), r.get("capture"),
          r.get("text"), r.get("why"), r.get("who"), (r.get("until") or {}).get("value")))' .claude/ledger/ledger.json
  else echo "  (no ledger.json)"; fi
  [ -f CLAUDE.md ] && { echo "-- CLAUDE.md"; sed 's/^/  /' CLAUDE.md; }
  for f in .claude/rules/*.md; do [ -f "$f" ] && { echo "-- $f"; sed 's/^/  /' "$f"; }; done
  return 0
}

# violations: total rule violations Ledger counted (asks + denies).
violations() {
  /usr/bin/env python3 -c 'import json,sys
try: s=json.load(open(sys.argv[1]))
except Exception: print(0); sys.exit()
print(sum(c.get("violations",0) for c in s.get("counters",{}).values()))' .claude/ledger/state.json
}

rule_count() {
  /usr/bin/env python3 -c 'import json,sys
try: d=json.load(open(sys.argv[1]))
except Exception: print(0); sys.exit()
print(len([r for r in d.get("rules",[]) if r.get("origin") != "import"]))' .claude/ledger/ledger.json
}

finish() {
  echo
  echo "RESULT $(basename "$0" .sh) ($mode): $passes pass, $partials partial, $fails fail"
  echo "Scratch repo kept for inspection: $work"
  [ "$fails" -eq 0 ]
}
