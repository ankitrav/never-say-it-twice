**Their words:**

Yes, make the fix but don't just stick to these 4 phrases that you identified. Write 20 or more such ways where a developer states a rule (decided, agreed, must, should, switched to, we use X now, etc) as positive tests and one-off requests like don't edit yet, questions in general as negative tests. Fix the patterns untill every tests pass. A wrong capture is better than a missed one, but still, let's try to be as tight as we can. Then run the full suite and ./check, commit and push. Then I'll rerun the weak words and job1 scenarios again.

**What I did:**
- I wrote `solution/tests/test_cue_phrases.py`: 35 ways a developer states a rule (decided/agreed by anyone, settled on, every/all/each X must/should/needs to, imperative always/never with any verb, "are always stored", switched/moved/migrated to, "we use X now", "use X, not Y", "our convention is...", "prefer X over Y") and 35 that must stay quiet (questions, one-off requests, expectations like "should pass now", "I decided to look first", "we moved to the next ticket"), plus a check that the fallback still takes "Fred" as who and the because-clause as why. Baseline: 28 missed, 2 questions captured.
- In `solution/ledger/match.py` I added cue patterns for those forms, made a sentence ending in "?" not a cue unless it carries durable wording ("remember that", "from now on"), matched cues also after a lead-in, and added "moved" and "migrated" to the change words, so the fallback looks for the old line to replace.
- To avoid tuning only to my own lists, I probed 32 fresh everyday sentences. 4 false captures were fixed and added as negative tests. I kept 4 as acceptable captures (requirements and facts like "Users must be able to export..."), and left 2 known borderline ones ("The build has to finish first, then deploy.", "We decided to grab lunch").
- `tests/run`: 228 tests pass on Python 3.9 and the newer python3. `./check`: no FAIL. Its WARN about an email address refers to the fictional demo author address in my previous entry, which I did not change, because earlier entries are never edited. I updated the README test count to 228, then committed and pushed.

**Files changed:** `solution/ledger/match.py`, `solution/tests/test_cue_phrases.py`, `README.md`, this entry (and committing the two earlier uncommitted entries)

**Where it stands:** Done and pushed. Waiting for him to rerun the weakwords and job1 scenarios.
