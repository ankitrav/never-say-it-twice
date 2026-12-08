---
description: Show what Ledger remembers for this project. Every active rule with why, who, when, where it applies, its end condition and how it is guarded. Read-only.
argument-hint: "[rule id, e.g. r3]"
disable-model-invocation: true
allowed-tools: Bash(ledger show), Bash(${CLAUDE_PLUGIN_ROOT}/bin/ledger show)
---

This is Ledger's read-only report of the rules it keeps for this project:

!`"${CLAUDE_PLUGIN_ROOT}/bin/ledger" show`

Show the report above to the user exactly as it is, as Markdown, with nothing left out and nothing added before it. If they named a rule id ($ARGUMENTS), show only that rule's entry. Then add at most two short lines: rules marked stale, and anything under "waiting to be refined" that you could offer to tidy up. Do not run any other command and do not change any file: this command only shows what Ledger keeps.
