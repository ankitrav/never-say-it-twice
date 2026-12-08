**Their words:**

~/expense-tracker is fine, but keep it local only since it's for the video. Keep the name Fred :) Also, end demo.md with a /ledger:ledger report as the closing shot. Go ahead!!

**What I did:**
- I built `~/expense-tracker` (local only, no remote): Python 3.9+, standard library only, src layout, SQLite with numbered migrations, CLI, monthly report, bank CSV import, seed script, Makefile, 10 unittest tests. The history has 4 commits on main and a `csv-export` branch with 2 commits by a fictional "Fred" (fred@example.com), touching only `src/expenses/reports/`.
- Each chapter has something built in: a float-to-cents bug in `bank_csv.py` (1), a `csv-export` branch and a backticked `scripts/seed.py` line in CLAUDE.md (2), migrations without `-- down` sections plus a CHANGELOG (3), tests that fail unless run through `make test` (4), a "Format with black" line in CLAUDE.md (5), an applied `0001_init.sql` (6).
- I checked: `make test` passes on python3 and /usr/bin/python3 (3.9); plain `python3 -m unittest` fails on purpose; the merge of csv-export is clean in a throwaway clone and tests pass after it; seed and report work on a temp DB; no `.claude`, no `.env`, no secret-looking strings. Ledger is not installed there.
- I wrote the recording script at `~/expense-tracker-DEMO.md` (outside the repo, so Claude never reads it), ending with `/ledger:ledger` as the closing shot.
- I ran the demo phrases through Ledger's own parser in a throwaway clone. Finding: 4 of 6 natural phrasings are not cues ("Fred decided we...", "Every new migration ... must have...", "always bump", "We switched to ruff format, not black"), so the nudge and the Stop fallback would not fire for them. Scope, moment, who and line replacement all work on them. I did not change Ledger: I asked him first.

**Files changed:** none in this repo besides this entry. Outside: `~/expense-tracker/` (new repo), `~/expense-tracker-DEMO.md`.

**Where it stands:** Demo repo and script done. Waiting for him to decide whether to widen the cue patterns before recording.
