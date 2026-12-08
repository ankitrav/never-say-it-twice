**Their words:**

never edit vendor/, it's generated code

/ledger:ledger

Install test from github worked but the phrase that I sent above was saved with 0 guarded, no edit-glob, so it wouldn't block. Claude forgot the flag. Make ledger derive the enforce pattern from the wording when none is given, the same way the fallback does. Maybe add a test with this exact phrase so that I can re run it.

**What I did:**
- In the install-test project I recorded the vendor/ rule with `ledger add ... --scope "vendor/**"` but left out `--edit-glob`, so it was saved unguarded. Then I showed the `/ledger` report.
- In `solution/ledger/cli.py` I added `_enforce()`. When `ledger add` (and `--replaces-line`) gets no `--edit-glob`, `--bash-regex` or `--instead`, it now calls `imports.enforce_from_words`, the same function the Stop fallback uses. It passes the given `--scope`, or the scope found in the wording if none was given. Explicit flags still take priority.
- I added `solution/tests/test_add_guard.py`. It runs the exact command from the install test, the user's exact phrase with no scope, the `show` report counting "1 guarded", explicit flags taking priority, and unclear wording staying unguarded. Each one checks the real PreToolUse hook: it asks the first time, denies the second, and leaves src/ alone.
- I ran `tests/run`: 225 tests pass on Python 3.9 and on the newer python3 with warnings as errors.

**Files changed:** `solution/ledger/cli.py`, `solution/tests/test_add_guard.py`, `.worklog/2026-12-08T151609Z-add-derives-guard.md`

**Where it stands:** Done locally, not committed or pushed. The installed plugin copy still runs the old code until it is reinstalled from GitHub. The r1 rule already saved in the install-test project stays unguarded until it is re-added or replaced.
