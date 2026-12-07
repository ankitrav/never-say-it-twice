**Their words:**

1A, but block only once per turn so it can't loop. Tighten the cue words as well since it can fire at "no", "actually", "stop" everytime. Fire only on stronger patterns.
[Request interrupted by user]
1A, but block only once per turn so it can't loop. Tighten the cue words as well since it can fire at "no", "actually", "stop" everytime. Fire only on stronger patterns. 2: Yes, but make imports conservative. Only backticked command or path, warn first and the deny message should say what to do instead. I don't want a wrong block on their machine. 3A keep the old line in ledger.json before replacing.Never let the same rule site both in the block and in the person's own lines.Keep violation conters in a gitignored file.Update SPEC.md and log lessons in CLUADE.md, commit, then start redact.py with tests first

**What I did:**
- I rewrote SPEC.md with their decisions:
  - Capture uses strong cue patterns only (listed, no bare "no", "actually", "stop"), plus a Stop hook that blocks at most once per turn, tracked by a flag in state and `stop_hook_active`.
  - Imports are conservative (only lines with a backticked command or path), warn first, and every deny carries an "instead".
  - `--replaces-line` keeps the old line verbatim in `ledger.json` before rewriting it in place.
  - Each rule has a `site` (block or inline), so it never sits in both places, and `ledger check` asserts this.
  - Counters move to a gitignored `.claude/ledger/state.json`, ignored by its own `.claude/ledger/.gitignore`.
  - I added the doc facts the design depends on, plus a scenario for "no, actually, stop" causing no capture.
- I added five dated Lessons lines to CLAUDE.md: the hook facts, capture backed by a code check, no wrong blocks, concatenated fake secrets in tests because of `./check`, and testing with `/usr/bin/python3` 3.9.6. I committed this as 69ed57d.
- I wrote `solution/tests/test_redact.py` first (32 tests) and ran it to see it fail. Then I wrote `solution/ledger/redact.py` in four layers: known formats, secret-named values, `.env*` and environment values matched as whole words, and high entropy. All 32 tests pass on Python 3.9.6 and 3.14. `./check` finds no secrets; its only FAIL is the README, which is still the challenge brief.
- I added a root `.gitignore` for `__pycache__/` and `*.pyc`, then committed the redactor together with this entry.

**Files changed:** `SPEC.md`, `CLAUDE.md`, `.gitignore`, `solution/ledger/__init__.py`, `solution/ledger/redact.py`, `solution/tests/test_redact.py`, `.worklog/2026-12-07T114443Z-decisions-spec-redactor.md`

**Where it stands:** The redactor is done and committed. Next is `store.py` (every write goes through the redactor, `state.json` plus `.gitignore`), and after that the `ledger add` test that a token in `--why` never reaches disk. Not pushed yet.
