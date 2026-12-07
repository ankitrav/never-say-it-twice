**Their words:**

So the organisers said that the final run has no auto-approve and the plugin shouldn't depend on a tool call being approved. Keep the self-allow, but add a fallback so the Stop hook can save the rule itself if ledger add never ran. Fix the practice repo lesson so that we can do a demo on a repo I own and not on slack. Replace that line entirely. And lastly but importantly for Rdactor, stay strict on anything that looks like a token but don't damage the normal text. Only hide a .enc value if it sounds or looks like a token (long alpha numeric string usually). "production" is not a secret, so "don't deploy to production" stays as is. Hashes and UUIDs can stay redacted

**What I did:**
- Redactor, tests first. I added failing tests: "don't deploy to production" and other normal words from `.env` stay, plain URLs stay, prose like "the key: we use pnpm" stays, and config lines with a colon (`password: hunter`) are still redacted. Then I changed `redact.py`:
  - An `.env` value is hidden only if its name sounds secret (6+ characters) or the value looks like a token (12+ characters, no spaces, letters and digits). Plain URLs and paths are never hidden.
  - `NAME: value` with an unquoted value is redacted only at the start of a line or when the value looks like a token.
  - Hashes and UUIDs stay redacted. All 34 tests pass on Python 3.9.6.
- SPEC.md: the Stop hook blocks once, then on the next Stop of the turn saves the rule itself from the prompt, with no tool call. The "saved" flag is now set by the `ledger` CLI on success (new `ledger skip --why`), not by PreToolUse, so a call that is never approved can't count as done.
  - I made one design choice they should review: auto-saved rules go to `ledger.json`, the next SessionStart summary and scoped injection, but are not rendered into CLAUDE.md until Claude refines them. A verbatim sentence may not be a correct, minimal CLAUDE.md line.
  - The self-allow stays. I also added scenario 9 (ledger call denied, rule still saved and recalled) and the new redactor rules.
- CLAUDE.md: I replaced the practice-repo lesson entirely (the demo is on a repo Ankit owns, not the practice repo or anything shared in Slack, never client work). I added two lessons: no auto-approve, and the redactor's strictness.
- I committed all of this together with this entry.

**Files changed:** `solution/ledger/redact.py`, `solution/tests/test_redact.py`, `SPEC.md`, `CLAUDE.md`, `.worklog/2026-12-07T122149Z-stop-fallback-redactor-strictness.md`

**Where it stands:** Done and committed, not pushed. I'm waiting for them to confirm the "auto-saved rules aren't rendered into CLAUDE.md until refined" choice. Next is `store.py`.
