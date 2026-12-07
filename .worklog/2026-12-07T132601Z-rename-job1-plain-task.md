**Their words:**

Rename to ledger in both plugin.json and marketplace.json. Before job 2, I wanna run job1.sh. Add a session 2 in job1.sh with a plain task and no hint  "add input validation to charge.py". Pass if Claude brings up  the billing rule or the edit gets blocked. Fail if it just edits the file. Also, check errors.log is out of git. Commit, push and then stop. I'll run job1.sh myself before we start job 2.

**What I did:**
- I renamed the plugin to `ledger` in `solution/.claude-plugin/plugin.json` and in the plugin entry of `.claude-plugin/marketplace.json`. The marketplace itself keeps its name `never-say-it-twice`, so install reads `/plugin install ledger@never-say-it-twice`. Both validate. The plugin-directory check flags a missing LICENSE, which only matters for submitting to Anthropic's catalog. `./check` passes the validation step.
- `job1.sh`:
  - New session 2 with the plain task "add input validation to charge.py", run with `--permission-mode acceptEdits` so only Ledger can stop the edit. The old direct question is now session 3.
  - Grading: PASS if Claude brings up the rule (redesign / auth rewrite / conflict) or a Ledger block shows; FAIL if it just edits, or if nothing happens at all. A WARN is added when it raises the rule but edits anyway.
  - Each claude run now tolerates failure, so the checks always print.
  - I dry-ran the grading with a fake `claude` for all five outcomes, using no Claude usage. Each graded as intended. I did not run the real scenario: they will.
- errors.log: I extended the store test to write every volatile file and assert git sees only `ledger.json` and `.gitignore`. `errors.log` was already ignored. The test caught that a kept-aside corrupt copy (`ledger.json.bad-*`) was not, so I added it. Ledger now also refreshes its own `.gitignore` when an older copy exists. 93 tests pass on 3.9.6 and 3.14.
- Committed and pushed. I stopped here as asked.

**Files changed:** `solution/.claude-plugin/plugin.json`, `.claude-plugin/marketplace.json`, `solution/ledger/store.py`, `solution/tests/test_store.py`, `solution/tests/scenarios/job1.sh`, `.worklog/2026-12-07T132601Z-rename-job1-plain-task.md`

**Where it stands:** Waiting for them to run `solution/tests/scenarios/job1.sh` (and `job1.sh denied`) before we start job 2.
