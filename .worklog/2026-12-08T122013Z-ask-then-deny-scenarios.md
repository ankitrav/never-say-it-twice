**Their words:**

Brilliant job. Switch to ask, that seems right only. Though what will happen if a user keep trying it senselessly? Make some fallback for that too. Agreed with both the calls on conditional lines and failure breaks. For scenarios for job 2-6 keep the steup same as try-plugin with no leading prompts, pass/partial/fail like job1.sh and all other shenanigans. Add scenarios for secrets or weak words that can trigger any rule mistakenly. Update job1.sh for the new blocking. Few sessions and one runner for all of them. I will run them.

**What I did:**
- Ask then deny (2b62d42):
  - The first break of a rule with a pattern now returns `ask`, showing the rule, who, when and why. From the second break it is denied. Lessons from failures still deny straight away.
  - The fallback for senseless retries: from the third denial of the same rule in one session, the deny tells Claude to stop, not to work around it, and to ask the user whether the rule still applies (`ledger forget` is allowed only in that turn).
  - I also closed the workaround: an edit rule now catches Bash writes to its paths (`sed -i`, `cp`, `>`); reads stay allowed.
- Scenarios (697b760):
  - `lib.sh` uses the exact try-plugin setup. There is one script per job plus `secrets.sh` and `weakwords.sh`, and one runner, `tests/scenarios/run [normal|denied] [names]`, which prints a summary. Prompts are what a person would type, and each check prints PASS, PARTIAL or FAIL.
  - `job1.sh` is rewritten for ask-then-deny, with a 4th session repeating the plain task.
  - In job6 I made the toy package `private` so `npm publish` can never really publish, even if Ledger fails.
- Before using any Claude runs, I replayed every scenario prompt through the hooks. That found real bugs, which I fixed with tests first (f53e318):
  - two secret leaks: a password stated in prose ("password is X"), and a token printed in a failing command's error, which was kept in pending.json;
  - a false capture on "Don't run it";
  - two missed rules ("always integer cents, never floats", "Always load it from .env, never hardcode it");
  - "use pnpm instead of npm" not finding the CLAUDE.md npm line. I kept the one-place dedup on word overlap so a rule is never folded onto the line it replaces.
- I added a Lessons line in CLAUDE.md, and updated SPEC.md and README.md. 187 tests pass on 3.9.6 and 3.14, and `./check` is all good. I did not run any scenario through real Claude: they are for them to run.

**Files changed:** `CLAUDE.md`, `SPEC.md`, `README.md`, `solution/ledger/{enforce,hooks,match,redact,checks}.py`, `solution/tests/{test_enforce,test_imports,test_match,test_redact,test_clean}.py`, `solution/tests/scenarios/{lib.sh,run,job1.sh,job2.sh,job3.sh,job4.sh,job5.sh,job6.sh,secrets.sh,weakwords.sh,fixtures/migration.mk,fixtures/test.mk}`, `.worklog/2026-12-08T122013Z-ask-then-deny-scenarios.md`

**Where it stands:** Done and pushed. Waiting for them to run `solution/tests/scenarios/run` and `run denied`.
