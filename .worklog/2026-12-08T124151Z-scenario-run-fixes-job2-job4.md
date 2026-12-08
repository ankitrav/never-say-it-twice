**Their words:**

[pasted: scenario runner summary, about 10 lines: job1 7 pass, job2 3 pass 1 fail, job3 5 pass, job4 0 pass 1 fail, job5 5 pass, job6 5 pass, secrets 2 pass, weakwords 13 pass; normal mode; path to the logs folder]

**What I did:**
- I read the logs and the Claude transcript of job4's first session.
- Job 4's cause: Claude ran `cat package.json; npm test 2>&1 | tail -50`. The pipe made the call exit 0, so `PostToolUseFailure` never fired and Ledger never saw the failure.
  - Fix: PostToolUse now reads the output. A wrong-way error line that names the program of one part of the command makes that part the failure. Reading tools never count.
  - Commands are cut down to their core (`npm test`, `make test`) for pairing and blocking.
  - The lesson's reason is now the error line. The replay first showed "failed here: {" (the first line of `cat package.json`), which I also fixed.
- Job 2's cause: S3 said the deploy line "may be out of date" but not where the script went. The grader also failed that before checking for stale wording.
  - Fix: a missing path is looked up in git history ("renamed to `scripts/release.sh` in <sha> ("move deploy script")", or "deleted in <sha>").
  - Later sessions keep those facts in the "still stale" line, because each session starts fresh.
  - Grader: stale without the new path is now PARTIAL.
- I wrote the tests first from the exact commands and output of the real run. I replayed both failing runs at the hook level, and both now behave right. 191 tests pass on 3.9.6 and 3.14, and `./check` is all good. I updated README, SPEC and a Lessons line in CLAUDE.md, then committed and pushed (132f3e5).
- I did not rerun the scenarios through real Claude.

**Files changed:** `CLAUDE.md`, `SPEC.md`, `README.md`, `solution/ledger/{learn,hooks,checks,gitinfo}.py`, `solution/tests/{test_learn,test_checks}.py`, `solution/tests/scenarios/job2.sh`, `.worklog/2026-12-08T124151Z-scenario-run-fixes-job2-job4.md`

**Where it stands:** Fixed and pushed. Waiting for them to rerun `run normal job2 job4` and the full `run denied`.
