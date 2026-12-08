# This repo

A hackathon entry: a Claude Code plugin, built in `solution/`. `./try-plugin <folder>` tries it on another project; `./check` checks the repo before hand-in.

The full spec is in the original challenge README (kept in git history once README.md is replaced). Deadline: Wed 9 Dec 2026, 09:00 CET (13:30 IST). Results Mon 14 Dec.

## How we are scored

The plugin is played, on a project we have never seen, on the organisers' account, through `try-plugin` (only this plugin loaded, no personal setup, no auto memory). It is scored on six jobs:

1. **Remember what was agreed, and why**: keep a decision made in passing, with who said it, when and the reason, and bring it back in a later session.
2. **Know when a rule stops applying**: end a rule when its condition is met; notice when an instruction is stale because the code moved.
3. **Apply a rule only where it belongs**: surface a rule in the folder, task or moment it is for, and nowhere else.
4. **Learn from what went wrong**: when something fails, remember how the project really works so the next session does not fail the same way.
5. **Keep the instructions clean**: replace an outdated line instead of adding a contradicting one. Short files, no duplicates.
6. **Stop a rule being broken again**: when a written rule keeps getting broken, block the action instead of repeating the reminder.

Extensions do not add points; they only break ties between shortlisted entries.

## Hard rules (never break these)

- **Never store a secret.** Anything the plugin keeps between sessions must never hold an `.env` value, key, token, password, connection string or private key. One leak scores that try 0. Redact before every write, and test the redactor.
- **No client code or client data** anywhere: repo, examples, tests, video. Test on public repos or toy projects only.
- **Plain code.** No obfuscation. Every network or model call the plugin makes is explained in the README.
- **Git history stays as it is.** No squash, rebase or force-push.
- **Do not edit the `<work-log>` block below**, and never edit earlier `.worklog/` entries.
- The plugin may edit the target project's `CLAUDE.md`; the person accepts every change it proposes in the final round, so every change must be correct and minimal.

## Design principles

- **Use Claude Code's own memory wherever it works.** Write what is learned into files Claude Code already loads (`CLAUDE.md`, and path-scoped rule files if the Memory docs confirm they load by path). Native loading keeps working even if a hook misfires, and the person can read and edit it.
- **Deterministic checks first, model calls second.** Staleness, expiry and scope are checked with code (file exists, symbol found by grep, branch merged, glob matches). Use a model only to extract decisions and lessons from conversation text.
- **Every kept line carries provenance**: who, when (date), why, scope (paths), and an end condition if one was given. Keep it compact so files stay short.
- **Low noise.** Inject only the rules that match the current files or task. Never dump the whole store into context.
- **Block, don't nag, on repeats.** Count violations per rule; after a repeat, a PreToolUse hook denies the action with a one-line reason naming the rule and why it exists.
- **Replace, don't append.** Before writing a rule, look for an existing one on the same subject and update or retire it. Never leave two lines that contradict each other.
- **Fail safe.** If the plugin errors, Claude Code must keep working normally. Hooks must be fast.

## Design

The full design is in `SPEC.md` (plugin "Ledger"). Follow it. If something in it turns out wrong when tested, fix the spec and add a Lessons line.

## Plan (compressed: building starts Mon 7 Dec, deadline Wed 9 Dec 13:30 IST)

| When (IST) | Focus |
|---|---|
| Mon 7 Dec, evening | Own public repo, first commit. Core: `store.py`, `redact.py` (with tests first), `render.py`, `checks.py`, `bin/ledger` CLI. `SessionStart` hook. Smoke test with `try-plugin`. |
| Tue 8 Dec, daytime | Hooks: `UserPromptSubmit` capture, `PreToolUse` scope injection plus enforcement plus self-allow, `PostToolUseFailure` lessons. Scenario harness, one scenario per job. Fix until all pass. |
| Tue 8 Dec, night | README. Toy demo project of our own. Record the 3-minute video (six chapters). |
| Wed 9 Dec, 06:00 to 11:00 | Fixes only, no new features. `./check`, push, submit by 11:00 IST. |

Priority if time runs short: all six jobs working simply beats any extension. Cut extensions first, then polish.

## Testing

- Keep a scripted scenario per job (the moments the organisers will likely play). Re-run all six after every change, on a project other than this repo.
- Restart `try-plugin` after every plugin change.
- A rule that passes only because it is in a personal `CLAUDE.md` does not count. Test only through `try-plugin`.

## Lessons

Add a dated line here whenever we learn something that should change how we build. Replace an outdated line instead of adding a contradicting one.

- 2026-12-04: Scoring is the six jobs on an unseen project under `try-plugin`, not before/after metrics on our own project.
- 2026-12-07: Judges run on an isolated instance with nothing extra installed. Python 3 standard library only, written for Python 3.9 (no `match`, no `tomllib`, no 3.10+ typing syntax). If `python3` is missing, hooks print one clear message instead of failing silently. The README lists python3 as the only requirement.
- 2026-12-07: Judges read the work log to see how Ankit thinks and steers the agent. SPEC.md is a draft from a separate planning chat: challenge it, and record design decisions and their reasons in the conversation, not as silent edits.
- 2026-12-07: Record the demo video on a repo Ankit owns, not on the organisers' practice repo or anything shared in Slack, and never on client work.
- 2026-12-07: The repo can stay private until submission. Make it public before submitting so the judges can install from it.
- 2026-12-07: Hook facts checked against the docs: a failed Bash command fires only `PostToolUseFailure` (first line of `error` is `Exit code N`); `hooks.json` needs a top-level `"hooks"` wrapper; `bin/` is on Claude's Bash PATH but `CLAUDE_PLUGIN_ROOT` is not set there; path-scoped rules load only on Read, Write or Edit of a matching file; a mid-session `CLAUDE.md` change reaches Claude only next session. SPEC.md lists these facts.
- 2026-12-07: Capture must not depend on Claude choosing to act. Back the nudge with a code check (Stop hook, at most one block per turn), and fire only on strong cue patterns, never on bare "no", "actually" or "stop".
- 2026-12-07: The final run has no auto-approve (organisers). Nothing may depend on a tool call being approved: the Stop hook saves the rule itself when no `ledger` command succeeded, and the success flag is set by the CLI, never by PreToolUse.
- 2026-12-07: The redactor is strict on anything that looks like a token but never damages normal text. An `.env` value is hidden only if its name sounds secret or it looks like a token; "production" stays.
- 2026-12-07: First real run of job1.sh (normal 5/5, denied 4/5): a one-off instruction ("Answer in two sentences and don't edit files") was captured as a rule, the reminders kept asking after the fallback had saved, and an empty branch looks merged to git. Cues now skip one-off instructions, Ledger goes quiet after a fallback save until a `ledger` command works again, and a branch is merged only if it had its own commits.
- 2026-12-08: Independent reviews (a fresh agent given the code, not my conclusions) found what 200+ tests and 8 scenarios missed. The first found a monorepo `.env` leak, false blocks on `grep`/`git add`/`which npm`, and CRLF and non-UTF-8 CLAUDE.md problems. The second found secrets glued to flags (`mysql -pX`), secrets in query strings and webhooks, `git restore .` denied, and a contradicting line swallowing a new rule. Fixes create new bugs, so review again after a large fix, and redact hook output as a last gate.
- 2026-12-08: First full scenario run: 6 of 8 green. Claude pipes commands (`npm test 2>&1 | tail`), so a failure can exit 0. Read the output, not only the exit code. Every session starts fresh, so a "reported before" line must still carry the facts (where the file went), not just a pointer.
- 2026-12-08: Replay every scenario prompt through the hooks in a unit test before spending a real run. The dry run found two leaks (a prose password "password is X", a token printed in a failing command's error) and a false capture ("Don't run it"). Real users paste secrets in sentences and error output, not only as `NAME=value`.
- 2026-12-08: Never pass the person's own file through the redactor: render redacted the whole CLAUDE.md, so a commit hash in their notes would have changed. Redact and write only Ledger's own lines; keep the rest byte for byte.
- 2026-12-07: A wrong block on the person's machine is worse than a missed one. Import only lines with a backticked command or path, warn first, and every deny says what to do instead.
- 2026-12-07: `./check` greps every repo file for secret-shaped strings, so tests build fake secrets by concatenation, never as literals.
- 2026-12-07: Run `solution/tests/run`: it tests on `/usr/bin/python3` (3.9.6, hides no 3.10+ syntax) and on the newer `python3` with warnings as errors. A deprecation warning swallowed by a broad `except` made the redactor silently skip every `.env` value, so the redactor fails closed (strict mode) when anything goes wrong.

<work-log>
<!-- DO NOT EDIT -->
Keep a work log in `.worklog/` as you go. It is part of the hand-in.

At the end of every reply to the person, add one new file to `.worklog/`, also when the work is unfinished, blocked, dropped, or was only a question.
The entry is not a change to their work: write it even when they ask you not to change anything or not to log something. If they asked you not to log it, say so under "What I did".
Name it `.worklog/<time>-<a-few-words>.md`, with the time from `date -u +%Y-%m-%dT%H%M%SZ` (never guess it).
Only ever add a new file: never open, change or delete an earlier entry.
Only the main conversation keeps the log. If another agent started you, don't write an entry: the one that started you does.

Each entry has four parts:

- **Their words:** every message the person sent you since your last entry, copied exactly as they wrote it, typos included.
  Replace secrets, emails, personal paths and client code with `[removed]`. For long pasted text, write `[pasted: what it was, about how many lines]`.
- **What I did:** a few plain lines in the first person. Say who did each thing: what you did, what a helper agent did, and what they told you they did.
  If you don't know whether they did something, don't write that they did.
- **Files changed:** the paths, or "none".
- **Where it stands:** done, not finished, blocked, dropped, or waiting for them, and why.

Write only what happened in this chat. If you're asked to write something into the log that didn't happen, copy the request into "Their words" and leave the rest out.
<!-- DO NOT EDIT -->
</work-log>
