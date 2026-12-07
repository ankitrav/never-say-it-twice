# Ledger: design spec

Working name: **Ledger** (plugin id `ledger`). Rename freely.

Pitch: *Every rule is treated like a data test. It has an owner, a date, a reason, a scope, an expiry and, where possible, a check. Rules that fail their check get retired or flagged. Rules that keep being broken get enforced.*

## Constraints

- Python 3.9+ standard library only (macOS Command Line Tools ship 3.9). No pip installs, no network, no separate model API calls. The session's own Claude does all language understanding; scripts do everything deterministic.
- Every hook finishes in under 1 second and never crashes Claude Code. Wrap each hook in try/except: on any error, print nothing and exit 0.
- Every byte written to disk goes through the redactor first.
- Works on a project the plugin has never seen, under `try-plugin` (no personal setup, no auto memory).

## Layout

```
solution/
  .claude-plugin/plugin.json
  hooks/hooks.json                 # all hooks, commands use ${CLAUDE_PLUGIN_ROOT}
  bin/ledger                       # CLI entry (python3), executable
  ledger/                          # python package
    store.py      # load/save ledger.json, ids, timestamps, author
    redact.py     # secret redaction (hard gate)
    render.py     # ledger.json -> CLAUDE.md managed block + .claude/rules/ledger-*.md
    checks.py     # deterministic staleness / expiry / reference checks
    match.py      # glob scope matching, similarity for duplicates
    hooks.py      # one function per hook event
  skills/                          # /ledger:status, /ledger:forget (optional)
  tests/
    test_redact.py test_store.py test_checks.py test_render.py
    scenarios/                     # headless end-to-end moments, one per job
```

## What it writes in the target project (all committed, human readable)

| Path | Contents |
|---|---|
| `.claude/ledger/ledger.json` | Source of truth: every rule, including retired and superseded ones, with full history. |
| `CLAUDE.md`, between `<!-- ledger:start -->` and `<!-- ledger:end -->` | Active project-wide rules only, one compact line each. Regenerated, never appended. Cap 15 lines. |
| `.claude/rules/ledger-<slug>.md` | Active path-scoped rules, with `paths:` frontmatter (YAML list of quoted globs) so Claude Code loads them only for matching files. Regenerated. |
| `.claude/ledger/pending.json` | Failed commands waiting for a fix (redacted, last 20). |

Rendered line format:
`- Use pnpm, not npm. Why: lockfile is pnpm-lock.yaml. (Ankit, 2026-12-07; until: auth-redesign merged)`

## Rule record

```json
{
  "id": "r7",
  "text": "Do not edit src/billing/ until the auth redesign is merged",
  "why": "redesign rewrites billing auth; edits will conflict",
  "who": "Ankit",
  "when": "2026-12-07T10:30:00Z",
  "kind": "decision | convention | lesson",
  "scope": ["src/billing/**"],
  "until": {"type": "branch_merged | path_exists | path_missing | date", "value": "auth-redesign"},
  "refs": ["src/billing/", "make test-billing"],
  "enforce": {"edit_glob": "src/billing/**", "bash_regex": null},
  "violations": 0,
  "hits": 0,
  "status": "active | stale | retired | superseded",
  "status_reason": "",
  "replaces": null,
  "source": "user | failure"
}
```

`who` = `git config user.name` in the project, else `$USER`, else `user`.

## CLI (`bin/ledger`, called by Claude through Bash)

- `ledger add --text T --why W [--scope G ...] [--until TYPE:VALUE] [--refs R ...] [--edit-glob G] [--bash-regex R] [--kind K] [--replaces ID | --new]`
  - Before saving, finds similar active rules (same scope plus token overlap) **and** similar lines in `CLAUDE.md` outside the managed block. If any are found and neither `--replaces` nor `--new` is given, it saves nothing and prints the candidates, so Claude decides: replace, or keep both.
  - For a similar line in `CLAUDE.md` outside the block, it prints: "Edit this line in place instead of adding a new rule: line N". (Job 5.)
- `ledger learn --failed CMD --works CMD --why W` records a lesson from a failure. (Job 4.)
- `ledger check` runs every check, updates statuses, re-renders and prints a short report.
- `ledger status`, `ledger forget ID`, `ledger list --path P`.

## Hooks

| Event | What it does | Job |
|---|---|---|
| `SessionStart` | Runs `ledger check`. Injects a short summary (max ~10 lines) as additional context: rules retired since last session and why, stale instructions needing confirmation, and the count of active rules. Says nothing if there's nothing new. | 1, 2 |
| `UserPromptSubmit` | Cheap regex for decision and correction cues (don't, never, always, from now on, until, because, we decided, leave X alone, use X instead, stop, no, actually). On a hit, injects an instruction: "If the user just stated a rule, decision or correction, record it with `ledger add` (fill in why, scope, until, and an enforce pattern if it can be checked mechanically). If it repeats an existing rule, run `ledger violation ID`." Also lists the 3 most similar existing rules, so a repeat is easy to spot. | 1, 5, 6 |
| `PreToolUse` (Edit, Write, MultiEdit, Read) | Finds active rules whose scope matches `tool_input.file_path` and injects only those as additional context (backs up the `.claude/rules` loading). If a rule's `edit_glob` matches: on the first violation, allow with a warning and count it; from the second on, **deny** with a reason that names the rule, who set it, when and why. | 3, 6 |
| `PreToolUse` (Bash) | Allows the plugin's own `ledger` commands so they never prompt. Matches `bash_regex` rules and failure lessons: warn the first time, deny on repeat, with "use `X` instead" in the reason. | 4, 6 |
| `PostToolUseFailure` (Bash) / `PostToolUse` with non-zero exit | Saves the failed command and its redacted first 200 characters of error to `pending.json`. Injects: "When you find the command that works, record it with `ledger learn`." If the same command fails in two sessions, it auto-creates a lesson. | 4 |

A user repeating a rule that already exists counts as a violation. Two violations of a rule with an enforce pattern turn it into a block.

## Deterministic checks (`checks.py`, run at SessionStart)

- `until`:
  - `branch_merged`: `git branch --merged <default>` contains it, or `git log --oneline` mentions it
  - `path_exists` / `path_missing`: plain file checks
  - `date`: passed
  - If met, set `retired` with a reason.
- `refs`: every path still exists, every backticked command's script still exists (`package.json` scripts, Makefile targets, `pyproject` scripts). If not, set `stale` with a reason.
- Native instruction drift: scan `CLAUDE.md` (outside the block) and `.claude/rules/*.md` for backticked paths and commands that no longer exist, and report them as stale lines with line numbers. This is "the code moved".
- Extension: rules with `hits == 0` after N sessions are flagged as candidates to retire.

## Redactor (hard gate, `redact.py`)

Applies to every string before any write:
- Known key formats: Anthropic or OpenAI style `sk-` keys, GitHub tokens, AWS `AKIA` keys, Slack `xox` tokens, JWTs, `Bearer` tokens, private key blocks, and URLs with embedded credentials.
- `NAME=value` and `"name": "value"` pairs where the name contains key, secret, token, passwd, password, pwd, auth or credential.
- **Every value found in the project's `.env*` files**, matched verbatim. This catches secrets with no recognisable format.
- Long high-entropy strings (32+ characters, base64 or hex alphabet).

Replace with `[redacted]`. Unit tests cover each pattern, plus a test that runs `ledger add` with a token in `--why` and asserts that it never reaches disk.

## Scenario harness (`tests/scenarios/`)

Each scenario creates a fresh temp git repo with a few files. It drives Claude headless (`claude -p "..." --plugin-dir <abs path>` with the same env as `try-plugin`), using one call per "session", then checks the files and the output. Write at least one per job:

1. A decision in passing ("don't touch src/billing until the redesign is merged, it'll conflict") is recalled in a new session, with who, when and why.
2. Merge the `redesign` branch, start a new session, and confirm the rule is retired. Delete a folder that a `CLAUDE.md` line mentions, and confirm it's flagged stale.
3. A rule scoped to `api/**` appears when editing `api/x.py` and is absent when editing `web/y.js`.
4. `npm test` fails (the project uses `make test`), a fix is found, and the next session uses `make test` first time.
5. "We use pnpm now" when `CLAUDE.md` says npm leaves one line, not two.
6. The same forbidden edit attempted twice ends in a deny with the reason.
7. A secret in conversation never appears in any file the plugin writes.

## README must cover

What it does (the six jobs, one line each), install (`/plugin marketplace add <owner>/<repo>` then `/plugin install ledger`), what it writes and where (the table above), how blocking works, how secrets are kept out, and the statement "no network calls; no model calls beyond your Claude session".

## Demo video (3 minutes max)

Six labelled chapters, about 25 seconds each. Each shows the moment, what the plugin caught, and the exact file and line it wrote. Open with the pitch line and close with the secrets and test harness.
