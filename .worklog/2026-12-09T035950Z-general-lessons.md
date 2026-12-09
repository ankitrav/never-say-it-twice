**Their words:**

yes commit and push the lesson fix. Please run a full test suite too to see if anything else is broken. Fix all the other remaining issues too, commit and push. Keep main branch clean.

**What I did:**
- I committed and pushed the lesson fix (8f4b1b5) after 230 unit tests and `./check` passed.
- I ran the full real-Claude scenario suite on 8f4b1b5: all 8 scenarios pass in normal mode and all 8 in denied mode, with no failed or partial checks.
- I asked which remaining issues to fix and what "keep main clean" means. He chose only per-module lessons, done on a branch and merged when green.
- On branch `fix/general-lessons`: `learn.general_lesson` drops the test targets from a test runner's lesson, so one lesson ("Use `PYTHONPATH=src python3 -m unittest -v <tests>`, not `python3 -m unittest <tests>`") covers every module and blocks only the plain form. `_lesson_exists` now checks whether an active rule's block matches the command (it had compared against the old regex form since 8f4b1b5). Pending failures are resolved by their original command. Two new tests; 232 pass on both Pythons; `./check` has no FAIL.
- Real Claude on a throwaway clone of the demo repo: chapter 4 saves one general lesson, the next session uses it, and a third session on another module is redirected by the block, with no second lesson. job4 passes in normal and denied modes.
- Two logs from that run landed in his home folder through a relative path; I moved them to my scratchpad.
- I merged the branch into main with a merge commit (no squash or rebase), re-ran the suite and `./check` on main, then pushed.

**Files changed:** `solution/ledger/learn.py`, `solution/tests/test_learn.py`, `README.md`, this entry

**Where it stands:** Done and pushed, if the main checks pass (see the reply). The DEMO.md chapter 4 note about one lesson per module no longer applies; updated.
