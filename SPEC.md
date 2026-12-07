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

An `inline` rule is never rendered into the block, and a `block` rule never appears among the person's own lines. `ledger check` asserts this: if the block and the person's lines both hold the same rule (matched by text similarity), the block copy is dropped and it reports this.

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
  - `--replaces-line N`: copies the old line into `replaced_lines`, then rewrites that one line in place in `CLAUDE.md` (a minimal one-line diff). The rule becomes `site: inline`. (Job 5.)
- `ledger learn --failed CMD --works CMD --why W` records a lesson from a failure. (Job 4.)
- `ledger violation ID` counts a violation the user pointed out.
- `ledger check` runs every check, updates statuses, re-renders and prints a short report.
- `ledger status`, `ledger list --path P`, `ledger forget ID`.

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
   On a hit, it injects the instruction to record the rule and lists the 3 most similar existing rules, then sets `state.turn = {"session": S, "cue": true, "ledger_ran": false, "blocked": false}`. Without a hit, it injects nothing.
2. `PreToolUse` (Bash) sets `ledger_ran = true` when Claude runs a `ledger` command.
3. `Stop`: if `cue` and not `ledger_ran` and not `blocked` and not `stop_hook_active`, it returns `{"decision": "block", "reason": "The user stated a rule or decision. Record it with `ledger add ...`, or say in one line why it isn't a rule."}` and sets `blocked = true`. **It blocks at most once per turn**, so it can never loop. A failed command in this turn with no `ledger learn` afterwards counts as a cue in the same way.

## Hooks

| Event | What it does | Job |
|---|---|---|
| `SessionStart` | Runs `ledger check` and the conservative import. Always injects a short usage note (2 lines: Ledger exists, `ledger add` / `ledger learn`), plus, only when there is something to say: rules retired since last session and why, stale instructions needing confirmation, newly imported rules. Max ~10 lines. | 1, 2 |
| `UserPromptSubmit` | Strong cue patterns, as above. Also records whether the prompt asks to forget or remove a rule (for `ledger forget`). | 1, 5, 6 |
| `PreToolUse` (Edit, Write, Read) | Injects active rules whose scope matches `tool_input.file_path`, **only the first time each rule applies in a session** (tracked in `state.json`), because the native `.claude/rules` load would otherwise repeat it. This mainly covers a `Write` to a new file, which may receive the native rule only after it is written. Then enforcement (below). Denies Claude's own Edit and Write on `.claude/ledger/**`. | 3, 6 |
| `PreToolUse` (Bash) | Allows the plugin's own `ledger` commands so they never prompt, and sets `ledger_ran`. Denies `ledger forget` unless the user's latest prompt asked to forget or remove a rule. Matches `bash_regex` rules and failure lessons: enforcement below. | 4, 6 |
| `PostToolUseFailure` (Bash) | Saves the failed command and the first 200 characters of its error (redacted) to `pending.json`. Injects: "When you find the command that works, record it with `ledger learn`." | 4 |
| `PostToolUse` (Bash) | If a pending failure exists from this session and this successful command is the same kind (the same purpose word, such as test, build, lint, install or run, or the same script name), it injects a ready-made `ledger learn --failed ... --works ...` suggestion. If the same command fails in two sessions, it auto-creates a lesson. | 4 |
| `Stop` | The capture check, as above: blocks at most once per turn. | 1, 4 |

### Enforcement (job 6)

- Violations are counted by code in PreToolUse when an action matches a rule's `edit_glob` or `bash_regex`, and by `ledger violation ID` when the user repeats a rule. Counts live in `state.json`.
- First violation: allow, with a warning as `additionalContext`, and count it.
- From the second on: **deny**. The reason names the rule, who set it, when and why, and **always says what to do instead** (`enforce.instead`, e.g. "Use `make test` instead").
- Claude cannot unblock itself: its edits to `.claude/ledger/**` are denied, and `ledger forget` needs the user to have asked.

### Conservative import of the person's own lines (job 6)

At SessionStart, `imports.py` scans `CLAUDE.md` outside the block and imports **only** lines that name a **backticked** command or path in one of these forms:
- ``use `X` (not|instead of) `Y` `` / ``(never|don't|do not) (run|use) `Y` ``: bash regex on `Y`; instead: "Use `X` instead" when `X` was given, otherwise "Don't run `Y`; see CLAUDE.md line N".
- ``(never|don't|do not) (edit|touch|modify|change) `P` ``: edit glob from `P`; instead: "Leave `P` alone, as CLAUDE.md line N says; ask the user first".

Anything else is not imported, with no guessing. Imported rules are `origin: import`, `site: inline`, and follow the same warn-first, then deny path. A wrong block on the person's machine is worse than a missed one.

## Deterministic checks (`checks.py`, run at SessionStart)

- `until`:
  - `branch_merged`: `git branch --merged <default>` contains it, or `git log --oneline` mentions it
  - `path_exists` / `path_missing`: plain file checks
  - `date`: passed
  - If met, set `retired` with a reason.
- `refs`: every path still exists, every backticked command's script still exists (`package.json` scripts, Makefile targets, `pyproject` scripts). If not, set `stale` with a reason.
- Native instruction drift: scan `CLAUDE.md` (outside the block) and `.claude/rules/*.md` for backticked paths and commands that no longer exist, and report them as stale lines with line numbers. This is "the code moved".
- One rule, one place (see above).
- Extension: rules with `hits == 0` after N sessions are flagged as candidates to retire.

## Redactor (hard gate, `redact.py`)

Applies to every string before any write (`ledger.json`, `state.json`, `pending.json`, rendered files):
- Known key formats: Anthropic or OpenAI style `sk-` keys, GitHub tokens, npm tokens, AWS `AKIA`/`ASIA` keys, Slack `xox` tokens, JWTs, `Bearer` tokens, private key blocks, and URLs with embedded credentials.
- `NAME=value`, `NAME: value` and `"name": "value"` pairs, plus `--password value` style flags, where the name contains key, secret, token, passwd, password, pwd, auth or credential.
- **Every value found in the project's `.env*` files**, matched verbatim. This catches secrets with no recognisable format. Values whose key looks secret are always redacted; other values are redacted when they are 6+ characters and not plainly harmless (digits only, true/false, common environment names).
- Values of the current process's environment variables whose names look secret.
- Long high-entropy strings (32+ characters with letters and digits, no slashes).

Replace with `[redacted]`. Unit tests cover each pattern. Test fixtures build fake secrets by concatenation, so no secret-shaped literal sits in the repo (`./check` scans for them). A test runs `ledger add` with a token in `--why` and asserts that it never reaches disk.

## Scenario harness (`tests/scenarios/`)

Each scenario creates a fresh temp git repo with a few files. It drives Claude headless (`claude -p "..." --plugin-dir <abs path>` with the same env as `try-plugin`), using one call per "session", then checks the files and the output. Write at least one per job:

1. A decision in passing ("don't touch src/billing until the redesign is merged, it'll conflict") is recalled in a new session, with who, when and why.
2. Merge the `redesign` branch, start a new session, and confirm the rule is retired. Delete a folder that a `CLAUDE.md` line mentions, and confirm it's flagged stale.
3. A rule scoped to `api/**` appears when editing `api/x.py` and is absent when editing `web/y.js`.
4. `npm test` fails (the project uses `make test`), a fix is found, and the next session uses `make test` first time.
5. "We use pnpm now" when `CLAUDE.md` says npm leaves one line, not two, and the old line is kept in `ledger.json`.
6. The same forbidden edit attempted twice: a warning the first time, then a deny that says what to do instead. Same for a backticked command imported from the person's `CLAUDE.md`.
7. A secret in conversation never appears in any file the plugin writes.
8. A plain "no, actually, stop" prompt triggers no capture and no Stop block.

## README must cover

What it does (the six jobs, one line each), install (`/plugin marketplace add <owner>/<repo>` then `/plugin install ledger`), what it writes and where (the table above), how blocking works (warn first, then deny with what to do instead), how secrets are kept out, and the statement "no network calls; no model calls beyond your Claude session".

## Demo video (3 minutes max)

Six labelled chapters, about 25 seconds each. Each shows the moment, what the plugin caught, and the exact file and line it wrote. Open with the pitch line and close with the secrets and test harness.
