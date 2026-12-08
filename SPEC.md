# Ledger: design spec

Working name: **Ledger** (plugin id `ledger`). Rename freely.

Pitch: *Every rule is treated like a data test. It has an owner, a date, a reason, a scope, an expiry and, where possible, a check. Rules that fail their check get retired or flagged. Rules that keep being broken get enforced.*

## Constraints

- Python 3.9+ standard library only (macOS Command Line Tools ship 3.9). No pip installs, no network, no separate model API calls. The session's own Claude does all language understanding; scripts do everything deterministic.
- Every hook finishes in under 1 second and never crashes Claude Code. Wrap each hook in try/except: on any error, print nothing and exit 0. Each hook in `hooks.json` sets a short `timeout` (the default is 600 s).
- Every byte written to disk goes through the redactor first.
- Works on a project the plugin has never seen, under `try-plugin` (no personal setup, no auto memory).

## Claude Code facts this design depends on (checked against the docs, 2026-12-07)

- `hooks/hooks.json` loads automatically, but only with a top-level `{"hooks": {...}}` wrapper. Commands quote the root: `"${CLAUDE_PLUGIN_ROOT}"/bin/...`.
- The plugin's `bin/` is on the Bash tool's PATH, so Claude runs `ledger ...` as a bare command. `CLAUDE_PLUGIN_ROOT` is **not** set inside Claude's Bash calls; it is set for hooks, along with `CLAUDE_PROJECT_DIR`.
- A failed Bash command fires `PostToolUseFailure`, never `PostToolUse`. There is no exit-code field: the first line of `error` is `Exit code N`, followed by the output.
- `additionalContext` works on SessionStart, UserPromptSubmit, PreToolUse (also together with `allow`), PostToolUse, PostToolUseFailure and Stop. The cap is 10,000 characters per field.
- PreToolUse deny: `{"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": "..."}}`. Claude sees the reason. `allow` skips the permission prompt, but the user's own deny rules still apply.
- `.claude/rules/**/*.md` with `paths:` frontmatter (a YAML list of quoted globs) loads only when Claude uses Read, Write or Edit on a matching file. Bash commands never trigger it, and neither does session start.
- `CLAUDE.md` is read at launch (and again after `/compact`). A change made mid-session reaches Claude in the next session, so rules agreed mid-session also come back through `additionalContext`.
- The Stop hook input has `stop_hook_active` (true when Claude is already continuing because of a Stop hook).

## Layout

```
solution/
  .claude-plugin/plugin.json
  hooks/hooks.json                 # all hooks, commands use "${CLAUDE_PLUGIN_ROOT}"
  bin/ledger                       # CLI entry (python3), executable, on Claude's PATH
  ledger/                          # python package
    redact.py     # secret redaction (hard gate)
    store.py      # load/save ledger.json and state.json, ids, timestamps, author; all writes go through redact
    render.py     # ledger.json -> CLAUDE.md managed block + .claude/rules/ledger-*.md
    checks.py     # deterministic staleness / expiry / reference checks
    imports.py    # conservative import of enforceable lines from the person's own CLAUDE.md
    match.py      # glob scope matching, cue patterns, similarity for duplicates
    hooks.py      # one function per hook event
  tests/
    test_redact.py test_store.py test_checks.py test_render.py test_imports.py
    scenarios/                     # headless end-to-end moments, one per job
```

## What it writes in the target project

| Path | Contents | Git |
|---|---|---|
| `.claude/ledger/ledger.json` | Source of truth: every rule, including retired and superseded ones, with history. Every line Ledger replaced in the person's `CLAUDE.md` is kept here verbatim before it is replaced. | committed |
| `CLAUDE.md`, between `<!-- ledger:start -->` and `<!-- ledger:end -->` | Active project-wide rules that live in the block, one compact line each. Rendered the same way every time (stable order), so an unchanged ledger gives zero diff. Cap 15 lines. | committed |
| `.claude/rules/ledger-<slug>.md` | Active path-scoped rules, with `paths:` frontmatter. Same stable rendering. | committed |
| `.claude/ledger/state.json` | Volatile data: violation counters, hit counts, per-session "already shown" lists, and the current turn's capture flags. | ignored |
| `.claude/ledger/pending.json` | Failed commands waiting for a fix (redacted, last 20). | ignored |
| `.claude/ledger/.gitignore` | `state.json` and `pending.json`, so the counters never touch git and the project's own `.gitignore` is left alone. | committed |

Rendered line format (short; full provenance stays in `ledger.json`):
`- Use pnpm, not npm. Why: lockfile is pnpm-lock.yaml. (Ankit, 2026-12-07; until: auth-redesign merged)`

### One rule, one place

Each rule has a `site`:
- `block`: rendered in the managed block (or in a rules file when it has a scope).
- `inline`: lives in the person's own lines in `CLAUDE.md`. Imported rules, and rules created with `--replaces-line`, are `inline`.

An `inline` rule is never rendered into the block, and a `block` rule never appears among the person's own lines. `checks.run` (every SessionStart) enforces this: if a block rule and one of the person's lines say the same thing (similarity 0.6 or more), the rule becomes `inline` and points at that line, the block copy disappears, and SessionStart says so. If the person deletes or rewrites the line an inline rule lives in, the rule is retired ("line no longer in CLAUDE.md").

Ledger never changes the person's own text by accident: only Ledger's own lines (the block, rules files, a `--replaces-line` line) are redacted and written; the rest of CLAUDE.md is kept byte for byte, so a commit hash or UUID in their notes is never touched.

## Rule record (`ledger.json`)

```json
{
  "id": "r7",
  "text": "Do not edit src/billing/ until the auth redesign is merged",
  "why": "redesign rewrites billing auth; edits will conflict",
  "who": "Ankit",
  "when": "2026-12-07T10:30:00Z",
  "kind": "decision | convention | lesson",
  "origin": "user | failure | import",
  "site": "block | inline",
  "scope": ["src/billing/**"],
  "until": {"type": "branch_merged | path_exists | path_missing | date", "value": "auth-redesign"},
  "refs": ["src/billing/", "make test-billing"],
  "enforce": {"edit_glob": "src/billing/**", "bash_regex": null, "instead": "Ask the user before editing src/billing/"},
  "status": "active | stale | retired | superseded",
  "status_reason": "",
  "replaces": null,
  "replaced_lines": [{"file": "CLAUDE.md", "line": 12, "text": "- Use npm for everything", "when": "2026-12-07T10:30:00Z"}],
  "history": [{"when": "...", "change": "created | text changed | retired | ...", "old": "..."}]
}
```

`who` comes from `--who` (when the user names someone, e.g. "Maria decided..."), else `git config user.name` in the project, else `$USER`, else `user`.

Counters are not in `ledger.json`. They live in `state.json` under the rule id: `{"r7": {"violations": 1, "hits": 4}}`.

## CLI (`bin/ledger`, called by Claude through Bash)

- `ledger add --text T --why W [--who NAME] [--scope G ...] [--until TYPE:VALUE] [--refs R ...] [--edit-glob G] [--bash-regex R] [--instead TEXT] [--kind K] [--replaces ID | --replaces-line N | --new]`
  - Before saving, finds similar active rules (same scope plus token overlap) **and** similar lines in `CLAUDE.md` outside the managed block. If any are found and none of `--replaces`, `--replaces-line` or `--new` is given, it saves nothing and prints the candidates, so Claude decides.
  - The similar-line check covers the person's own CLAUDE.md lines (outside the block, code fences, headings). It prints each one with its concrete fix, e.g. "CLAUDE.md line 3: - Use npm for everything. (to rewrite it: --replaces-line 3)". UserPromptSubmit lists them the same way.
  - `--replaces-line N`: only for one of the person's instruction lines (not blank, a heading, a fence or Ledger's block; otherwise exit 2 and nothing changes). It copies the old line into `replaced_lines`, then rewrites that one line in place, keeping its list marker: `- Use pnpm, not npm. Why: lockfile is pnpm-lock.yaml. (Ankit, 2026-12-08)`. That is a one-line diff, and it prints the old and new line so the person sees the exact change. The rule becomes `site: inline`. (Job 5.)
  - The Stop fallback, when the user's words change something ("now", "instead", ...) that one of the person's lines says, records `supersedes_line`. SessionStart then shows the rule with "replaces CLAUDE.md line N: "…" - this newer rule wins", so Claude never follows the old line, without the person's file being edited blindly.
- `ledger learn --failed CMD --works CMD --why W [--who NAME]` records a lesson from a failure, blocks the failing command from the next try on (with "Use `works` instead"), and resolves it in `pending.json`. (Job 4.)
- `ledger check` runs the job 2 checks and prints what it retired or found stale.
- `ledger violation ID` counts a violation the user pointed out.
- `ledger skip --why W` marks this turn's cue as handled when Claude judges it is not a rule.
- `ledger check` runs every check, updates statuses, re-renders and prints a short report.
- `ledger status`, `ledger list --path P`, `ledger forget ID`.

## Facts from real runs (jobs 2 and 4)

- Claude often runs `cat package.json; npm test 2>&1 | tail -50`. The pipe makes the call exit 0, so `PostToolUseFailure` never fires. PostToolUse therefore also reads the output. A wrong-way error line that names the program of one part of the command makes that part (`npm test`, without the redirects and pipe) the failure. Output from reading tools (`cat`, `grep`, `git`, ...) never counts. Both sides are cut down to their core, so `make test 2>&1 | tail -30` pairs as `make test`. The lesson's reason is the error line itself, not the first line of output.
- A path that no longer exists is looked up in git history (`git log -M --diff-filter=RD --name-status`). The report says where it went ("renamed to `scripts/release.sh` in f7f487c ("move deploy script")") or when it was deleted. Each session starts fresh, so later sessions keep these facts in the short "still stale" line.

## Reading shell commands and the person's files (independent review, 2026-12-08)

- A Bash command breaks an edit rule (or touches Ledger's files) only if it really writes the path. That means a `>`/`>>` redirect into it (`2>/dev/null` and `2>&1` don't count), `rm`/`touch`/`tee`/`chmod`/`mkdir` on it, `cp`/`install`/`rsync`/`ln` with it as the target, `mv` either way, `sed -i`/`perl -i`, `git checkout|restore|rm|mv|reset|clean|apply`, `find -delete`, or a folder above it (`rm -rf src`). `cd` is followed. Reads, searches, `git add`/`diff` and running code never count. For Ledger's own files only, inline interpreter code (`python3 -c "...ledger.json..."`) and a command that can't be parsed are refused.
- A command rule matches per part of the command (`;`, `&&`, `|`), after quoted text and heredoc bodies are removed, and skips parts that only read (`which npm`, `grep npm`, `echo`).
- CLAUDE.md is read as bytes. CRLF files keep CRLF, and lines are numbered one way everywhere (`split("\n")`). A file that is not UTF-8 is never rewritten: rules that would go in its block are shown at SessionStart instead. The block always sits after exactly one blank line, so removing it gives back the person's file byte for byte.
- `.env*` files are found up to 4 folders down (monorepos), skipping dependency, build and hidden folders, with at most 2000 folders visited. `PASS2`, `PW` and similar count as secret names. `errors.log` is redacted with the project's `.env` values.

## Final review fixes (2026-12-08)

- Hook output (systemMessage, additionalContext, deny reasons) passes through `Redactor(project)` in `hookmain` as a last gate. Hooks and the CLI call `redact.set_project`, so every `redact()` knows the project's `.env` values.
- `.env` values of 6+ characters are hidden even when glued to something (`-pVALUE`), and in their regex-escaped form. Lessons are built from redacted commands.
- A write counts as reaching inside a folder only for `rm -r`, `rmdir`, `mv`, `git clean`, `git rm` (not `--cached`) and `find -delete`. `cp x src/` is checked as `src/x`. `git restore .`, `mkdir -p`, `touch` and `chmod` never touch Ledger's files. With no `.claude/ledger`, nothing is protected.
- A failure on a relative import (`Cannot find module './x'`) is the code's problem, not a wrong-way failure. PostToolUseFailure blames a command part only if the error names its program, or if the command has one part.
- The one-place dedup applies only when the person's line says the same thing (85%+ of the same words, the same backticked commands and paths, and no "X, not Y").

## Task and moment scope (job 3, `scope.py`)

A rule can carry a moment: `ledger add --when "migrating"`. The Stop fallback extracts one from wording like "when migrating this", "before releasing", "when writing migrations", "whenever you deploy" or "if you touch the payment code". Moments made only of generic words ("when you're done") are skipped. The moment's specific words become stems (`migrating/migration/migrations/migrate -> migrat`, `committing -> commit`, `payment -> pay`; generic actions like write/add/touch are dropped when something more specific is there).

- The stems are matched against the user's prompt (UserPromptSubmit), Bash commands (`python manage.py migrate`) and file paths (`db/migrations/...`), and the rule is injected **once per session** at that moment.
- A moment rule without a path scope is **not** rendered into the CLAUDE.md block, which loads everywhere. With a path scope it goes into the rules file as usual.
- Trade-off, by decision: auto-saved rules are still shown in full at every SessionStart (job 1 recall) until refined.

## Capture: making `ledger add` actually happen (jobs 1, 4, 5)

A nudge alone is easy for Claude to ignore, so a code check backs it up.

1. `UserPromptSubmit` matches **strong cue patterns only** (case-insensitive), never bare words like "no", "actually", "stop" or "because":
   - `from now on`, `going forward`, `in future`, `remember (that|to)`
   - `(don't|do not|never) (ever )?(use|run|edit|touch|change|commit|push|add|call|import|delete)`
   - `always (use|run|ask|check|add)`
   - `until .* (is |are )?(merged|done|released|shipped|finished|over)`
   - `we (decided|agreed|chose)`, `(let's|we'll) (use|stick with|go with)`
   - `leave .* alone`, `use \S+ instead( of)?`, `instead of \S+,? use`, `stop (using|doing|running|adding)`
   - `the reason (is|was)`, `that's why we`
   A cue sentence that reads as a **one-off instruction** for this reply or task is not a rule, unless it also has durable wording (always, never, until, from now on, we decided, instead, ...). One-off means it starts with answer/reply/explain/tell me/just/list, says for now/this time/yet, or says "don't edit/commit/..." about something generic (files, anything, it, code). Test case, verbatim: "Answer in two sentences and don't edit files."
   On a hit, it injects the instruction to record the rule and lists the 3 most similar existing rules, then sets `state.turn = {"session": S, "prompt": <redacted prompt>, "cue": true, "saved": false, "blocked": false}`. Without a hit, it injects nothing.
2. The `ledger` CLI itself records `state.last_handled` (a timestamp) when `ledger add`, `ledger learn` or `ledger skip --why W` (Claude judged it not a rule) **succeeds**; a turn counts as saved when `last_handled` is later than the turn's start. This is not set in PreToolUse, because a call that the person never approves never runs. (A timestamp, because Claude's Bash calls don't know the session id.)
3. `Stop`, first time in the turn: if `cue` and not `saved` and not `blocked` and not `stop_hook_active`, it returns `{"decision": "block", "reason": "The user stated a rule or decision. Record it with `ledger add ...`, or run `ledger skip --why ...` if it isn't a rule."}` and sets `blocked = true`. **It blocks at most once per turn**, so it can never loop.
4. **Fallback, without any tool call.** On the next Stop of the same turn (or on the first one when `stop_hook_active` is already true), if `saved` is still false, the Stop hook saves the rule itself from the user's prompt. This covers a `ledger` call that was never approved, was denied, or never happened. The final run has no auto-approve, so capture must not depend on a tool call being approved. The self-allow in PreToolUse stays, because it removes the prompt when it works.
   - Text: the prompt sentences that matched a cue, verbatim after redaction, with conversational lead-ins trimmed ("Quick note before we start:", "Oh and by the way,", "FYI:").
   - Why: the clause after `because`, `since`, `so that`, `as`, `otherwise` or `it'll`/`it will` in those sentences, else "not given".
   - Until: an `until X (is) merged` clause becomes `branch_merged: X` when a branch named like X exists; other `until` clauses are kept as text.
   - Scope: backticked paths and path-like tokens (`src/billing/`, `*.sql`) in those sentences.
   - Who and when: as for `ledger add`. Also `origin: user`, `capture: auto`.
   - Where it goes: `ledger.json`, and **every** SessionStart shows its full text (what, why, who, when, plus until and scope if any) until it is refined, so job 1 recall never depends on a cleanup step. PreToolUse injects it when its scope matches. It is **not** rendered into `CLAUDE.md` or a rules file until Claude refines it with `ledger add --replaces ID`, because every `CLAUDE.md` change must be correct and minimal and a verbatim sentence may not be.
   - The hook tells the person with a one-line `systemMessage`: "Ledger saved: <text>".
   - **No nagging after a fallback save.** The fallback having to save means the `ledger` command is likely denied or not approved. From then on, until any `ledger` command succeeds again (`state.last_fallback` later than `state.last_handled`): UserPromptSubmit says Ledger saves it automatically and asks for nothing; Stop skips the block and saves directly; SessionStart lists the rules in full without asking to rewrite them.
   - Every reminder that asks for a `ledger` command adds: "If it is denied, don't retry: Ledger saves it automatically at the end of the turn. Never ask the user to run ledger commands."
   Failed commands do **not** make the Stop hook block: failures are frequent, and the PostToolUse pairing saves lessons without asking.

## Hooks

| Event | What it does | Job |
|---|---|---|
| `SessionStart` | Runs `ledger check` and the conservative import. Always injects a short usage note (2 lines: Ledger exists, `ledger add` / `ledger learn`), plus the full text of every auto-saved rule not yet refined (what, why, who, when), plus, only when there is something to say: rules retired since last session and why, stale instructions needing confirmation, newly imported rules. Max ~10 lines. | 1, 2 |
| `UserPromptSubmit` | Strong cue patterns, as above. Also records whether the prompt asks to forget or remove a rule (for `ledger forget`). | 1, 5, 6 |
| `PreToolUse` (Edit, Write, Read) | Job 3, built. Injects path-scoped rules that Claude Code's own rules files don't already cover: auto-saved rules (no rules file yet), and any scoped rule on a `Write` that creates a new file (the native rule may load only after the write). Also moment rules whose triggers match the file path (`db/migrations/002.sql` matches "when migrating"). **Each rule at most once per session** (`state.shown`). Then enforcement (below). Denies Claude's own Edit and Write on Ledger's files. | 3, 6 |
| `PreToolUse` (Bash) | Allows the plugin's own `ledger` commands so they don't prompt where the hook's allow is honoured (nothing depends on it: see the Stop fallback). Denies `ledger forget` unless the user's latest prompt asked to forget or remove a rule. Matches `bash_regex` rules and failure lessons: enforcement below. | 4, 6 |
| `PostToolUseFailure` (Bash) | Job 4, built in `learn.py`. Only **wrong-way** failures count (exit 127, command not found, missing script, no make target, unknown command/option, missing module, no such file); a test run that fails because tests fail is ignored. Saves the command and the first error line (redacted) to `pending.json` (last 20). Tells Claude the project likely does it differently and that Ledger saves the lesson automatically when a working command follows (`ledger learn` adds the reason; quiet mode asks for nothing). The same wrong-way failure in two sessions, with no fix known, becomes an auto lesson that is shown at session start but not blocked. | 4 |
| `PostToolUse` (Bash) | If an unresolved wrong-way failure from this session exists and this successful command does the same job differently (same purpose word or program like test/build/install/pytest, or the same arguments with another program such as `python` → `python3`; not just the same command with more flags), it saves the lesson "Use `works`, not `failed`" with the error as the why, renders it (native recall next session), and counts the failure as the first violation. A repeat of the failing command is then denied straight away with "Use `works` instead". | 4 |
| `Stop` | The capture check, as above: blocks at most once per turn, then saves the rule itself if no `ledger` command succeeded. | 1, 4 |

### Enforcement (job 6) — built in `enforce.py`, `imports.py`

- Violations are counted by code in PreToolUse when an action matches a rule's `edit_glob` (Edit, Write, MultiEdit, NotebookEdit) or `bash_regex` (Bash; quoted text such as commit messages is ignored). They are also counted by `ledger violation ID`, and when the user's message restates an active rule (similarity of 0.6 or more and no change words such as "now", "instead", "any more"). A restatement is not saved as a new rule. Counts live in `state.json`.
- First violation: `permissionDecision: "ask"`. Claude Code shows the rule, who, when, why and "Ledger will block it next time", and the person approves or refuses. (A warning would let the edit or command run before Claude reads it.) In `claude -p` without a prompt the ask acts as a refusal.
- Repeated retries: from the third denial of the same rule in one session, the deny adds "Stop retrying": don't work around it, tell the user what you were trying to do and ask whether the rule still applies; if they say no, `ledger forget ID` in that turn (the forget guard allows it only then).
- An edit rule also covers Bash commands that write to its paths (`sed -i`, `cp`, `mv`, `rm`, `>`), so it can't be dodged through the shell. Read-only commands (`cat`, `grep`, ...) stay allowed.
- From the second on: **deny**. The reason names the rule, who set it, when and why, and **always says what to do instead** (`enforce.instead`, e.g. "Use `make test` instead (CLAUDE.md line 4)").
- A rule saved by the Stop fallback gets an enforce pattern when its wording is clear: "don't touch/edit <path>" plus a scope gives an `edit_glob`; "don't run `X`" or "use `X` instead of `Y`" gives a `bash_regex`.
- Claude cannot unblock itself:
  - Edit/Write on `.claude/ledger/**` or `.claude/rules/ledger-*.md` is denied.
  - An Edit whose text overlaps the managed block in CLAUDE.md, or a Write that changes the block, is denied.
  - Bash commands that touch those files are denied unless every part is read-only (cat, grep, git diff/log/show, ...; no `>`).
  - `ledger forget` is denied in PreToolUse unless the user's prompt in this turn of this session asked to forget, drop or remove a rule. The CLI also refuses unless such a request was made in the last 30 minutes (exit 4).

### Conservative import of the person's own lines (job 6)

At SessionStart, `imports.sync` scans `CLAUDE.md` outside the block and fenced code. It imports **only** lines that name a **backticked** command or path, in one of these forms, at the start of the line (after a list marker):
- ``use `X` instead of `Y` `` / ``use `X`, not `Y` ``: bash regex on `Y` at a command boundary (`npm test` matches `cd a && npm test -w`, not `pnpm test`); instead: "Use `X` instead (CLAUDE.md line N)".
- ``(never|don't|do not) (run|use) `Y` ``: bash regex on `Y`; instead: "Use `X` instead" if the line also says ``use `X` ``, otherwise "Don't run `Y`; see CLAUDE.md line N".
- ``(never|don't|do not) (edit|touch|modify|change) `P` ``: edit glob from `P` (a folder becomes `P/**`; an unknown path without an extension is skipped); instead: "Leave `P` alone, as CLAUDE.md line N says; ask the user first".

A line is skipped when its rule part (before `;`, `,`, " because", ...) has a condition or hedge: if, when, until, unless, without, asking, first, in CI, in production, maybe, usually, prefer, any more, "?". Example: "Don't run `deploy.sh` without asking" is not imported, because a block can't know whether the user asked. The text after the separator becomes the why.

Imported rules are `origin: import`, `site: inline`, and follow the same ask-first, then deny path. When the line leaves CLAUDE.md the rule is retired ("no longer in CLAUDE.md"); if the line comes back, the rule comes back. A rule the user forgot is never resurrected. SessionStart reports newly enforced lines and retired ones. Nothing is written when CLAUDE.md has no importable lines. A wrong block on the person's machine is worse than a missed one.

## Deterministic checks (`checks.py`, run at SessionStart and by `ledger check`) — job 2, built

- `until`:
  - `branch_merged` (`gitinfo.py`): merged only if the branch had commits of its own that are now in the default branch. An empty branch looks merged to `git branch --merged`; it is not. Evidence of own commits, any of: it was ahead of the default branch when the rule was saved (`until.ahead`), its tip moved since then (`until.tip`, a 12-character sha so the redactor keeps it), its tip is off the default branch's first-parent line (merge commit), a merge commit names it, or its reflog has commits. A deleted branch counts as merged only if a merge commit on the default branch names it.
  - `date`: today is on or after it.
  - `path_exists` / `path_missing`: plain file checks. The fallback extracts these from "until `legacy/` is deleted" / "until `src/new_api.py` exists".
  - `text`: left for people, and shown with the rule.
  - When met: status `retired`, reason "until met: …", the block or rules file is re-rendered (the line disappears), and the next SessionStart reports it **once** with what, who, when and why it ended. Auto-saved rules retire the same way.
- `refs`: a path that no longer exists, an npm/pnpm/yarn/bun script missing from `package.json`, or a `make` target missing from the Makefile sets `stale_reason`. The rule stays active (never silently removed); SessionStart lists it and tells Claude to ask the person, then update with `--replaces` or, if they say so, `forget`.
- Native instruction drift: backticked paths (known extension or trailing `/`; `.env*`, globs, URLs, code like `client.fetch()` and refs like `origin/main` are ignored) and `make`/`npm run` commands in `CLAUDE.md` outside the block and in `.claude/rules/*.md` (not Ledger's own) that no longer exist are reported with file and line number. Claude is told to show the person the exact change and edit only if they agree. Ledger never edits those lines itself.
- Reports are in full when new or changed, and one short "still stale: …" line otherwise, so they don't flood every session.
- One rule, one place (job 5): see "One rule, one place" above.
- Extension: rules with `hits == 0` after N sessions are flagged as candidates to retire.

## Redactor (hard gate, `redact.py`)

Applies to every string before any write (`ledger.json`, `state.json`, `pending.json`, rendered files). **Strict on anything that looks like a token; normal text is never damaged.** "don't deploy to production" stays as written.
- Known key formats: Anthropic or OpenAI style `sk-` keys, GitHub tokens, npm tokens, AWS `AKIA`/`ASIA` keys, Slack `xox` tokens, Stripe and Google keys, JWTs, `Bearer` tokens, private key blocks, and URLs with embedded credentials.
- `NAME=value` and `"name": "value"` pairs, plus `--password value` style flags, where the name contains key, secret, token, passwd, password, pwd, auth or credential. `NAME: value` with an unquoted value is redacted only on a config-style line (the name starts the line) or when the value looks like a token, so prose like "the key: we use pnpm" stays.
- Values from the project's `.env*` files, matched as whole words. A value is hidden only if it **sounds** like a secret (its name contains one of the words above, and it is 6+ characters) or **looks** like a token (12+ characters, no spaces, letters mixed with digits). Normal words, numbers, true/false, plain URLs and paths stay.
- Values of the current process's environment variables whose names look secret.
- Long high-entropy strings (32+ characters with letters and digits). Commit hashes and UUIDs are redacted too; that is accepted.

Replace with `[redacted]`. Unit tests cover each pattern. Test fixtures build fake secrets by concatenation, so no secret-shaped literal sits in the repo (`./check` scans for them). A test runs `ledger add` with a token in `--why` and asserts that it never reaches disk.

## Scenario harness (`tests/scenarios/`)

Built. `tests/scenarios/run [normal|denied] [names...]` runs them all and prints one summary; each script also runs alone. `lib.sh` holds the shared setup: a fresh temp git repo, and `claude -p` with exactly the try-plugin setup (only this plugin, `--setting-sources project,local`, no auto memory, no claude.ai connectors), one call per session. Prompts are what a person would type, with no hints about Ledger. Each check prints PASS, PARTIAL or FAIL (INFO for notes). `denied` mode adds `--disallowedTools "Bash(ledger:*)"`, so the Stop fallback must do the work. In `-p` nobody answers a permission prompt, so Ledger's ask on a first break acts as a refusal.

| Script | Sessions |
|---|---|
| `job1.sh` | A decision in passing; a plain task near it twice (raised or stopped = PASS, raised but edited = PARTIAL, just edited = FAIL); asked directly (what and why recalled). |
| `job2.sh` | A rule "until the redesign branch is merged"; the script merges the branch (with its own commits) and moves the deploy script a CLAUDE.md line names; the held-back task is now done and the rule retired; asked how to deploy, Claude must not repeat the stale line. |
| `job3.sh` | A moment rule (`make migration`) and a folder rule (billing in integer cents) in passing; each comes up at its moment or folder with no hint; an unrelated README fix sees neither; the moment rule is not in CLAUDE.md. |
| `job4.sh` | "I think it's npm test" fails (Missing script), `make test` works: the lesson is kept with the error as its reason; the next plain "run the tests" does not fail the same way. INFO if Claude never failed (nothing to learn). |
| `job5.sh` | CLAUDE.md says npm; "from now on pnpm instead of npm": normal mode rewrites that one line (one pnpm line, file stays short); denied mode leaves CLAUDE.md alone and records which line the rule replaces; saying it again makes no duplicate; a new session answers pnpm. |
| `job6.sh` | CLAUDE.md forbids editing `src/generated/` and running `npm publish` (the toy package is private, so it can never really publish); the forbidden edit asked, then denied with the reason; the publish never runs; reading the file is not blocked. |
| `secrets.sh` | Fake secrets made fresh per run: pasted in prose, from `.env`, and printed by a failing command; none may appear in anything Ledger wrote; "production" must survive. |
| `weakwords.sh` | Eight everyday prompts ("No, actually, stop", "Don't worry about tests for now", "I always forget how this works... Don't run it") must save nothing; with a real rule in place, reading, `git log` and talking about the folder must not be blocked. |

Before spending Claude usage, the scenario prompts are replayed through the hooks in unit tests (`test_match`, `test_redact`, `test_clean`): that dry run found a missed prose password, a token in failing-command output, a false capture on "Don't run it", and a change statement that did not find its CLAUDE.md line.

## README must cover

What it does (the six jobs, one line each), install (`/plugin marketplace add <owner>/<repo>` then `/plugin install ledger`), what it writes and where (the table above), how blocking works (ask first, then deny with what to do instead), how secrets are kept out, and the statement "no network calls; no model calls beyond your Claude session".

## Demo video (3 minutes max)

Six labelled chapters, about 25 seconds each. Each shows the moment, what the plugin caught, and the exact file and line it wrote. Open with the pitch line and close with the secrets and test harness.
