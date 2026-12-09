# Ledger: a project memory for Claude Code

*Every rule is treated like a data test. It has an owner, a date, a reason, a scope, an expiry and, where possible, a check. Rules that fail their check get retired or flagged. Rules that keep being broken get enforced.*

Ledger is a Claude Code plugin. It learns a project while you work, notices when something stops being true, and brings back the right rule at the moment it matters. It is plain Python 3 (standard library only) and works through Claude Code's own hooks and memory files.

## The six jobs

| Job | What Ledger does |
|---|---|
| **Remember what was agreed, and why** | When you state a rule in passing ("don't touch `src/billing` until the redesign is merged, it'll conflict"), Claude records it with who, when, why, scope and end condition. If Claude doesn't, or the call isn't approved, the Stop hook saves it from your own words. Every new session brings it back. |
| **Know when a rule stops applying** | At session start, code checks each rule's end condition: branch merged (only if the branch had its own commits), date passed, file created or gone. Met rules are retired and their line disappears. Backticked paths and commands in your own CLAUDE.md that no longer exist are reported with line numbers, and with where git says they went ("renamed to `scripts/release.sh` in f7f487c"). |
| **Apply a rule only where it belongs** | Path rules go into `.claude/rules/` files that Claude Code loads only for matching files. Task and moment rules ("when migrating", "before releasing") come up only when your prompt, a command or a file path matches, once per session, and never load everywhere. |
| **Learn from what went wrong** | When a command fails because the project works differently (missing script, command not found, no make target), even when a pipe like `npm test 2>&1 | tail` hides the exit code, and a working command for the same job follows, Ledger saves "Use `make test`, not `npm test`" with the error as the reason. The failing command is blocked next time, with what works. |
| **Keep the instructions clean** | Before saving, Ledger looks for an existing rule or CLAUDE.md line on the same subject and rewrites that one line in place (the old line is kept in `ledger.json`). One rule lives in one place; Ledger drops its own copy if your line already says it. |
| **Stop a rule being broken again** | Rules with a checkable pattern are counted. The first break asks you; from the second, the action is denied with the rule, who set it, when, why and what to do instead. Clear lines from your own CLAUDE.md (backticked commands and paths only) are enforced the same way. |

## Install

Requirements: Claude Code, `git`, and `python3` (3.9 or newer, standard library only; macOS Command Line Tools ship 3.9). Without python3, Ledger says so once at session start and stays out of the way.

```
/plugin marketplace add ankitrav/never-say-it-twice
/plugin install ledger@never-say-it-twice
```

To try it on a project without your own setup: `./try-plugin ~/some-project` from a clone of this repo.

## See what it remembers: `/ledger:ledger`

Type `/ledger:ledger` in Claude Code (or `/ledger:ledger r3` for one rule) for a read-only report of every active rule, grouped by where it applies (everywhere, certain folders, a task or moment, lessons from failures, lines from your CLAUDE.md that are enforced), plus what no longer applies:

```
## Only in certain folders
- **r1** Billing amounts are integer cents
    why    float rounding bugs in March
    who    Ankit, 2026-12-08, recorded by Claude when it was said
    where  `src/billing/**`
    lives  .claude/rules/ledger-src-billing.md

## Lessons from failed commands
- **r4** Use `make test`, not `npm test`
    why    `npm test` failed here: npm error Missing script: "test"
    who    Ankit, 2026-12-08, learned from a failed command
    lives  CLAUDE.md
    guard  blocks running `npm test`; broken 1 time, next break is denied. Instead: Use `make test`
```

It runs `ledger show` before Claude sees anything (no tool call to approve), changes no file, and never passes what you type to a shell. The same report is `ledger show [--all] [ID]` in a terminal.

## What it writes, and where

All in the project you work in. Ledger never writes anywhere else.

| Path | What | In git |
|---|---|---|
| `.claude/ledger/ledger.json` | Every rule with full provenance and history, including retired and replaced ones and the old text of every line it rewrote. | yes |
| `CLAUDE.md`, between `<!-- ledger:start -->` and `<!-- ledger:end -->` | Active project-wide rules, one short line each: `- Use pnpm, not npm. Why: lockfile is pnpm-lock.yaml. (Ankit, 2026-12-08, r3)`. Edited in place; unchanged rules give zero diff. | yes |
| A line in your own `CLAUDE.md` | Only with `ledger add --replaces-line N`: that one line is rewritten, keeping its list marker. | yes |
| `.claude/rules/ledger-<slug>.md` | Path-scoped rules with `paths:` frontmatter, loaded by Claude Code only for matching files. | yes |
| `.claude/ledger/state.json`, `pending.json`, `errors.log` | Violation counters, per-session flags, recent wrong-way failures, hook errors. | no (Ledger's own `.gitignore`) |

Every write shows the exact line added or removed, so you always see the change you are accepting. Ledger never edits the rest of your CLAUDE.md, and only redacts and writes its own lines.

## How blocking works

- A rule is enforced only if it has a pattern: a path glob for edits, or a command at a command boundary (`npm test` matches `cd api && npm test`, not `pnpm test`; quoted text such as commit messages is ignored).
- First break: Claude Code asks you, showing the rule, who set it, when and why. Second break: denied, with a reason like `Blocked by Ledger: rule r2 "Use make test, not npm test" (Ankit, 2026-12-08) has been broken before. Why: the Makefile sets the test env. Instead: Use make test instead.` You restating a rule counts as a break.
- Only real writes and real runs count. `grep`, `cat`, `find`, `git diff`, `git add`, running tests or `which npm` near a rule are never blocked. A redirect into the path, `cp`/`mv`/`rm`/`tee`/`touch`/`sed -i` on it, or actually running the forbidden command is. Quoted text and heredoc bodies are treated as text.
- If Claude keeps retrying, from the third block in a session it is told to stop, not to look for a way around, and to ask you whether the rule still applies. Writing to a protected path through Bash (`sed -i`, `cp`, `>`) counts as an edit.
- A lesson from a failure blocks the failing command straight away, because the failure was the first time.
- From your CLAUDE.md, only lines like ``Use `X` instead of `Y` ``, ``Never run `Y` `` and ``Don't edit `path/` `` are enforced, and only when unconditional. "Don't run `deploy.sh` without asking" is not, because a block can't know whether you asked. A wrong block is worse than a missed one.
- Claude can't unblock itself. Its edits to Ledger's files and the managed block are denied, including through Bash, and `ledger forget` runs only in a turn where you asked to forget a rule.

## Key points

- **No approval needed.** The `ledger` command is allowed by Ledger's own hook so it doesn't prompt. If it is denied anyway, Claude is told not to retry and never to ask you to run it. The Stop hook saves the rule from your words, and Ledger then goes quiet (no more requests) until a `ledger` command works again.
- **Rules saved from your words stay out of CLAUDE.md until refined.** A verbatim sentence may not be a clean instruction line, so it stays in `ledger.json`. It is shown in full (what, why, who, when) at every session start and when you work in its scope, and is enforced when its wording is clear ("don't touch `src/billing`"). If it changes something a CLAUDE.md line says, it is shown as replacing that line. Claude rewrites it into a proper line with `ledger add --replaces ID` when the command is available.
- **One-off instructions are not rules.** "Answer in two sentences and don't edit files" is not saved; "never edit `api/gen/`" is. Only strong wording triggers capture, never a bare "no", "actually" or "stop".
- **Stale things are flagged, not deleted.** A rule whose referenced script or path is gone, or a CLAUDE.md line pointing at moved code, is reported for Claude to raise with you. Your lines are only changed when you agree.
- **Fail safe.** Any hook error means no output and exit 0, so Claude Code keeps working. Hooks run in well under a second and in Python's isolated mode, so nothing in the project can shadow Ledger's code.

## Extensions

Beyond the six jobs:

- **`/ledger:ledger`**: a read-only report of every rule, with why, who, when, where it applies, how it is guarded and what it replaced.
- **Task and moment rules**: "when migrating", "before releasing" or "if you touch the payment code" come up only when your prompt, a command or a file path matches, once per session, and never load everywhere.
- **Lessons from failed commands**: a wrong-way failure followed by what works becomes "Use `make test`, not `npm test`", even when a pipe (`npm test 2>&1 | tail`) hides the exit code.
- **Ask, then deny, then stop and ask**: the first break asks you, later ones are denied with what to do instead, and after repeated retries Claude is told to stop and ask you whether the rule still applies. Writing through the shell (`sed -i`, `cp`, `>`) counts as an edit.
- **Forget only on request**: `ledger forget` runs only in a turn where you asked to drop a rule, and Claude cannot edit Ledger's files or block to unblock itself.
- **Works without approvals**: if the `ledger` command is never approved, the Stop hook saves the rule from your own words.
- **Stale lines with a pointer**: a path in your CLAUDE.md that moved is reported with where git says it went.
- **Your CLAUDE.md kept as it is**: clear lines are enforced without being rewritten. CRLF and non-UTF-8 files are handled, and Ledger's lines are the only ones it redacts or changes.
- **A scenario harness**: eight real-Claude scenarios, in normal and denied modes.

## Secrets

Nothing Ledger keeps may hold a secret. Every write goes through `solution/ledger/redact.py` first:

- known key formats (Anthropic/OpenAI `sk-`, GitHub, GitLab, npm, AWS access and secret keys, Slack, Stripe, Google, Hugging Face, JWTs, Bearer tokens, private key blocks), credentials in URLs (`redis://:pw@`), secrets in query strings (`?api_key=`), Slack, Discord and Teams webhooks, and passwords given to `mysql -p` or `sshpass -p`;
- values of secret-named fields (`API_KEY=…`, `"client_secret": …`, `--password …`);
- values from your `.env*` files when the name sounds secret or the value looks like a token. Normal words stay: "don't deploy to production" is not touched;
- secret-named environment variables, and long random-looking strings (hashes and UUIDs included).

As a last gate, every hook's output (what Claude and you are shown) passes through the same redactor.

If loading the known values fails, the redactor switches to strict mode and hides every token-like string. It is unit-tested pattern by pattern, including that a token in a rule's reason never reaches disk.

## Network and model calls

None. Ledger makes no network calls and no model calls beyond your own Claude session. It runs local `git` commands (read-only: `config user.name`, `for-each-ref`, `rev-parse`, `merge-base --is-ancestor`, `rev-list`, `log`, `reflog`, `symbolic-ref`) with short timeouts, and reads your project's files.

## Commands (Claude runs these; you can too)

```
ledger add --text "..." --why "..." [--who NAME] [--scope GLOB] [--when "migrating"]
           [--until branch_merged:NAME|date:YYYY-MM-DD|path_exists:P|path_missing:P]
           [--edit-glob G] [--bash-regex R] [--instead "..."] [--replaces ID | --replaces-line N | --new]
ledger learn --failed "npm test" --works "make test" --why "..."
ledger skip --why "..."      ledger violation ID      ledger check
ledger show [--all] [ID]     ledger list [--all]          ledger render            ledger forget ID   (only when you asked)
```

## Tests

```
solution/tests/run                              # 229 unit and hook tests, on Python 3.9 and a newer python3
solution/tests/scenarios/run [normal|denied]    # all scenarios through real Claude, the way try-plugin runs it
solution/tests/scenarios/job3.sh denied         # or one scenario on its own
```

**Results:** 8 scenarios, all checks pass through real Claude, normal and denied modes, on 8 December 2026, 9:17 PM IST, with the `ledger add` guard fix. After widening the cue patterns (rules stated in passing, questions kept quiet), the weakwords and job1 scenarios were re-run and pass in normal and denied modes (8 December 2026, 10:27 PM IST). 229 unit and hook tests pass on Python 3.9.6 and 3.14.

The scenarios cover each of the six jobs, plus secrets (pasted, from `.env`, printed in an error) and weak words (everyday wording must save nothing and block nothing). Each runs a few fresh `claude -p` sessions on a scratch repo with prompts a person would type, then prints PASS, PARTIAL or FAIL per check. `denied` mode denies the `ledger` command, so the fallbacks must do the work.

## How this was built

Built with Claude Code, with the work log in `.worklog/`. Ankit made every design decision. Claude laid out options and recommended one, and Ankit chose. Ankit also reviewed Claude's output in a second window for second opinions, but kept the decision-making to himself. Late in the build, separate agents reviewed the code twice with fresh eyes. Each finding was reproduced, turned into a failing test, then fixed.

## Remove

Uninstall the plugin, then delete `.claude/ledger/`, `.claude/rules/ledger-*.md` and the `ledger:start` … `ledger:end` block in CLAUDE.md.

## License

MIT, see `LICENSE`.
