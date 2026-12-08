**Their words:**

Yo, all the scenarios and denied ones passed successfully this time! Amazing. Let's freeze the features here and add a /ledger command (read only) to show active rules and what why when (all other related info) for the user to make it more appealing. I think we made something useful that I will definitely use in my projects, so won't mind little help with the slash commands. Plus it will help the judges too. Add a test, commit and push. Find and fix any bug that we might have missed after adding all this.

**What I did:**
- I started two helper agents in parallel.
  - The docs helper told me that plugin skills are preferred now, that the name is `/ledger:ledger` (bare `/ledger` only as an unverified fallback), and how `!` injection and `allowed-tools` work.
  - The review helper read the code fresh, edited nothing, and reported 5 bugs it had reproduced.
- The /ledger command (29d736a):
  - I wrote `ledger show [--all] [ID]` (`report.py`). It lists rules grouped by where they apply, each with why, who, when, until, scope or moment, where it lives, its guard with breaks so far and what happens next, replaced lines and history. It reads the files directly and changes nothing.
  - I wrote `skills/ledger/SKILL.md`. It runs `ledger show` through `!` injection, is user-only, and never passes what the user types to a shell.
  - I tested it through real Claude in a scratch repo: `/ledger:ledger` and `/ledger:ledger r2` print the report, and ledger.json and state.json are byte for byte unchanged. Bare `/ledger` did not resolve, so the README names `/ledger:ledger`.
  - I added 7 tests.
- I checked each review finding myself, wrote a failing test from it, then fixed it (7c77bee):
  - a monorepo `apps/web/.env` value leaking into ledger.json and state.json;
  - `PASS2` and `PW` not seen as secret names;
  - errors.log not redacted with the project's `.env` values;
  - false asks and denies on `git add .claude/ledger/ledger.json`, `grep`, `find`, `which npm`, pytest, quoted text and heredoc bodies. While fixing this I found that `rm -rf src` was not caught, and now it is;
  - CRLF CLAUDE.md files rewritten with LF;
  - `--replaces-line` hitting the wrong line after a form feed;
  - a non-UTF-8 CLAUDE.md silently turning Ledger off;
  - removing the block changing the person's trailing blank lines.
- I also fixed a stale message I came across: SessionStart still said "a warning the first time" after the switch to ask.
- I replayed every review reproduction through the hooks; all are closed, and real writes and commands are still caught. The hooks take about 50 ms. 210 tests pass on 3.9.6 and 3.14, and `./check` is all good. I updated README, SPEC and a Lessons line in CLAUDE.md, then committed and pushed.
- I did not rerun the real-Claude scenarios after these fixes.

**Files changed:** `CLAUDE.md`, `SPEC.md`, `README.md`, `solution/ledger/{report,cli,enforce,hooks,imports,match,redact,render,store}.py`, `solution/skills/ledger/SKILL.md`, `solution/tests/{test_report,test_files,test_enforce,test_redact,test_store}.py`, `.worklog/2026-12-08T131116Z-ledger-command-and-review-fixes.md`

**Where it stands:** Done and pushed. The features are frozen. Before hand-in, they should rerun `solution/tests/scenarios/run` and `run denied` once more, because the shell-reading change touches job 6.
