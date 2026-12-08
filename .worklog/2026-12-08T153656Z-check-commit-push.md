**Their words:**

yes, run./check and then commit and push

**What I did:**
- I ran `./check`: no FAIL, 1 WARN (the previous work log entry was not committed yet, which this commit fixes).
- I updated the test count in README.md from 220 to 225 (the new `test_add_guard.py` adds 5). I did not re-run the real-Claude scenarios, so the scenario results line is unchanged apart from the count.
- I committed `solution/ledger/cli.py`, `solution/tests/test_add_guard.py`, README.md and both work log entries on main, and pushed to origin.

**Files changed:** `README.md`, `.worklog/2026-12-08T153656Z-check-commit-push.md` (plus committing the files from the previous entry)

**Where it stands:** Done once the push succeeds. Left for him: reinstall the plugin from GitHub and re-add the vendor/ rule in the install-test project so it is guarded; optionally re-run the scenarios on this code.
