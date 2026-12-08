"""Job 4: learn from what went wrong, with code.

Only "wrong way" failures count: command not found, missing script, no make target,
unknown command or option, missing module. A test run that fails because tests fail
is not a lesson about how the project works.

- A wrong-way failure is kept in pending.json (redacted, last 20, gitignored).
- If a later command in the same session succeeds for the same purpose (`npm test`
  failed, `make test` worked), the lesson is saved and rendered right away: "Use
  `make test`, not `npm test`". The failure counts as the first violation, so a
  repeat of the failing command is denied straight away with what works instead.
- The same wrong-way failure in two sessions, with no known fix, is saved as an
  auto lesson: shown at session start, not blocked.
"""
import re
import shlex

from . import enforce, imports, render, store

WRONG_WAY = re.compile(
    r"^Exit code 127\b|command not found|Missing script|No rule to make target|"
    r"unknown (?:command|option|script|subcommand)|unrecognized (?:arguments?|option)|"
    r"is not a [\w-]+ command|no such (?:command|subcommand)|ENOENT|Cannot find module|"
    r"ModuleNotFoundError: No module named|not recognized as an internal|"
    r"Could not find (?:a )?(?:task|script|command)|invalid choice|No such file or directory",
    re.I | re.M)
PURPOSE = {"test", "build", "lint", "install", "start", "dev", "format", "fmt", "typecheck", "check",
           "migrate", "serve", "deploy", "seed", "bundle", "compile", "run"}
PROGRAM_PURPOSE = {"pytest": "test", "jest": "test", "vitest": "test", "mocha": "test", "rspec": "test",
                   "tsc": "typecheck", "mypy": "typecheck", "eslint": "lint", "ruff": "lint",
                   "flake8": "lint", "prettier": "format", "black": "format"}
MAX_PENDING = 20


def wrong_way(error):
    return bool(error) and bool(WRONG_WAY.search(error))


def first_error_line(error):
    lines = [l.strip() for l in (error or "").splitlines() if l.strip()]
    lines = [l for l in lines if not l.startswith("Exit code")]
    return (lines[0] if lines else (error or "").strip())[:160]


def _tokens(cmd):
    try:
        return [t.lower() for t in shlex.split(cmd)]
    except ValueError:
        return cmd.lower().split()


def _purposes(tokens):
    out = set()
    for i, t in enumerate(tokens):
        base = t.rsplit("/", 1)[-1]
        if base in PROGRAM_PURPOSE:
            out.add(PROGRAM_PURPOSE[base])
        elif base in PURPOSE and base != "run":
            out.add(base)
        elif i > 0 and tokens[i - 1] == "run" and not base.startswith("-"):
            out.add(base.split(":")[0])
    return out


def same_purpose(failed, works):
    """Does `works` do the same job `failed` tried to do, in a different way?"""
    a, b = _tokens(failed), _tokens(works)
    if not a or not b or works.strip().startswith(failed.strip()):
        return False
    if len(a) > 1 and a[1:] == b[1:] and a[0] != b[0]:
        return True  # python -> python3, npm install -> pnpm install
    pa, pb = _purposes(a), _purposes(b)
    return bool(pa & pb)


def load_pending(project):
    p = store._read_json(project, "pending.json", [])
    return p if isinstance(p, list) else []


def save_pending(project, pending):
    store._ensure_dir(project)
    store._write_json(project, "pending.json", pending[-MAX_PENDING:])


def _lesson_exists(project, failed):
    rx = imports.command_regex(failed)
    for r in store.active_rules(project):
        e = r.get("enforce") or {}
        if e.get("bash_regex") == rx or (r.get("kind") == "lesson" and failed in r.get("text", "")):
            return True
    return False


def note_failure(project, session, command, error):
    """Record a wrong-way failure. Returns an auto lesson if this is the second session
    it failed in, else None."""
    with store.locked(project):
        pending = load_pending(project)
        err = first_error_line(error)
        other = [p for p in pending if p.get("command") == command and p.get("session") != session
                 and not p.get("resolved")]
        pending.append({"command": command, "error": err, "session": session, "when": store.now_iso()})
        save_pending(project, pending)
    if other and not _lesson_exists(project, command):
        return store.add_rule(project, {
            "text": "`%s` fails in this project" % command,
            "why": "it failed in two sessions: %s" % err,
            "kind": "lesson", "origin": "failure", "capture": "auto", "refs": [],
        })
    return None


def _resolve(project, failed):
    with store.locked(project):
        pending = load_pending(project)
        for p in pending:
            if p.get("command") == failed:
                p["resolved"] = True
        save_pending(project, pending)


def save_lesson(project, failed, works, why, capture="paired", who=None):
    """A lesson that blocks the failing command from the next try on."""
    rule = store.add_rule(project, {
        "text": "Use `%s`, not `%s`" % (works, failed),
        "why": why,
        "who": who,
        "kind": "lesson", "origin": "failure", "capture": capture,
        "refs": [works],
        "enforce": {"edit_glob": None, "bash_regex": imports.command_regex(failed),
                    "instead": "Use `%s` instead" % works},
    })
    enforce.count_violation(project, rule["id"])  # the failure itself was the first time
    _resolve(project, failed)
    render.render(project)
    return rule


def pair_success(project, session, command):
    """If this successful command fixes a pending failure from this session, save the lesson."""
    pending = load_pending(project)
    for p in reversed(pending):
        if p.get("session") != session or p.get("resolved"):
            continue
        failed = p.get("command", "")
        if same_purpose(failed, command) and not _lesson_exists(project, failed):
            why = "`%s` failed here: %s" % (failed, p.get("error", ""))
            return save_lesson(project, failed, command, why)
    return None
