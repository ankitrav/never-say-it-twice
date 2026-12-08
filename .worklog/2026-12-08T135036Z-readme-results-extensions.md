**Their words:**

Reran both the scenarios and all the tests passed successfully. Add a test results line "8 scenarios, all checks pass through real Claude, normal and denied modes on 8th December, 7:10PM." Also add a short extension list /ledger:ledger report, task and moment rules, lessons from failure commands, ask-then-deny with stop-and-ask on retires, forget only requests and anything else important that you feel. Also, FYI, I reviewed your output in a second window for second opinions but kept the decision making to myself. Add that too so that judges are aware of the fact. I believe we covered everything, anything else left?

**What I did:**
- I added three things to README.md:
  - the results line, under Tests (I added "IST" to the time, as all their times are IST);
  - an Extensions section with what they listed, plus: works without approvals (Stop fallback), stale lines with where git says the file went, their CLAUDE.md kept as it is (CRLF and non-UTF-8 handled), and the scenario harness;
  - a "How this was built" section. It says they made every design decision, reviewed my output in a second window for second opinions while keeping the decisions their own, and that a separate agent reviewed the code late in the build.
- I reworded one phrase so it does not assume their pronouns.
- `./check` is all good. I committed and pushed (2e0435b).
- I checked what is left: the GitHub repo is still private. I did not change that.

**Files changed:** `README.md`, `.worklog/2026-12-08T135036Z-readme-results-extensions.md`

**Where it stands:** Done and pushed. Left for them: make the repo public, try the install command from GitHub once it is public, record the video, run `./check` and submit by 11:00 IST Wed.
