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
PROGRAM_PURPOSE = {"pytest": "test", "unittest": "test", "jest": "test", "vitest": "test", "mocha": "test", "rspec": "test",
                   "tsc": "typecheck", "mypy": "typecheck", "eslint": "lint", "ruff": "lint",
                   "flake8": "lint", "prettier": "format", "black": "format"}
MAX_PENDING = 20


# "Cannot find module './pricing'": the code under test is broken, not the way it was run.
_RELATIVE = re.compile(r"(?:Cannot find module|ENOENT|No such file or directory|No module named)[^\n]*?['\"]\.\.?/"
                       r"|['\"]\.\.?/[^'\"\n]*['\"][^\n]*(?:Cannot find module|ENOENT|No such file)")


def _wrong_lines(text):
    return [l for l in (text or "").splitlines()
            if WRONG_WAY.search(l) and not l.startswith("Exit code") and not _RELATIVE.search(l)]


def wrong_way(error):
    if not error:
        return False
    return bool(_wrong_lines(error)) or bool(re.search(r"^Exit code 127\b", error, re.M))


def first_error_line(error):
    lines = [l.strip() for l in (error or "").splitlines() if l.strip()]
    lines = [l for l in lines if not l.startswith("Exit code")]
    wrong = [l for l in lines if WRONG_WAY.search(l)]
    lines = wrong or lines  # the line that says what went wrong, not other output
    return (lines[0] if lines else (error or "").strip())[:160]


# --- the part of a command that failed ------------------------------------------------
# Claude often runs `cat package.json; npm test 2>&1 | tail -50`: the pipe makes the call
# exit 0, and the part that matters is `npm test`.
_SPLIT = re.compile(r"\s*(?:;|&&|\|\||\n)\s*")
_PIPE_REST = re.compile(r"\s*\|&?\s*.*$", re.S)
_REDIRECT = re.compile(r"\s*(?:\d?>>?|&>>?|<)\s*(?:&\d|\S+)")
# Programs whose output is someone else's text (a file, a search): an error in it is not theirs.
READING = {"cat", "grep", "egrep", "rg", "ag", "ls", "head", "tail", "less", "more", "echo", "printf",
           "find", "git", "sed", "awk", "wc", "file", "which", "type", "command", "pwd", "diff", "jq",
           "tree", "stat", "true", "test", "["}


def core_command(segment):
    """`npm test 2>&1 | tail -5` -> `npm test`."""
    s = _PIPE_REST.sub("", segment.strip())
    s = _REDIRECT.sub("", s)
    return " ".join(s.split())


def segments(cmd):
    out = []
    for part in _SPLIT.split(cmd or ""):
        core = core_command(part)
        if core and not core.startswith(("cd ", "export ", "source ", ". ")) and core != "cd":
            out.append(core)
    return out


def _head(core):
    toks = _tokens(core)
    i = 0
    while i < len(toks) and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", toks[i]):
        i += 1  # FOO=1 npm test
    return toks[i].rsplit("/", 1)[-1] if i < len(toks) else ""


def failing_segment(cmd, output):
    """The part of cmd that the wrong-way error in output belongs to, or None. The error
    line must name that part's program ("npm error Missing script", "make: *** No rule",
    "bash: python: command not found"); reading tools never count."""
    lines = _wrong_lines(output)
    if not lines:
        return None
    for core in segments(cmd):
        head = _head(core)
        if not head or head in READING:
            continue
        name = re.compile(r"(?<![\w-])" + re.escape(head) + r"(?![\w-])", re.I)
        if any(name.search(l) for l in lines):
            return core
    return None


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
    if not a or not b:
        return False
    # `PYTHONPATH=src python3 -m unittest x` fixes `python3 -m unittest x`: the setting is the fix.
    env = re.compile(r"^[a-z_][a-z0-9_]*=")
    a_env, b_env = [t for t in a if env.match(t)], [t for t in b if env.match(t)]
    a_cmd, b_cmd = [t for t in a if not env.match(t)], [t for t in b if not env.match(t)]
    if set(b_env) - set(a_env) and b_cmd[:len(a_cmd)] == a_cmd:
        return True
    if works.strip().startswith(failed.strip()):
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
    """A rule already covers this command: its block matches it, or a lesson names it."""
    for r in store.active_rules(project):
        rx = (r.get("enforce") or {}).get("bash_regex")
        try:
            if rx and re.search(rx, failed):
                return True
        except re.error:
            pass
        if r.get("kind") == "lesson" and failed in r.get("text", ""):
            return True
    return False


_TARGET = re.compile(r"^[^-][^\s]*(?:/|::|\.py$|\.[jt]sx?$)|^[A-Za-z_]\w*(?:\.\w+)+$")


def general_lesson(failed, works):
    """Drop the test targets a test command was run on, so one lesson covers every module:
    `python3 -m unittest tests.test_money` / `PYTHONPATH=src python3 -m unittest tests.test_money -v`
    -> `python3 -m unittest <tests>` / `PYTHONPATH=src python3 -m unittest -v <tests>`.
    Only for test runners: `node scripts/build.js` keeps its script."""
    a = failed.split()
    i = len(a)
    while i > 1 and _TARGET.match(a[i - 1]):
        i -= 1
    if i == len(a) or "test" not in _purposes(_tokens(" ".join(a[:i]))):
        return failed, works
    targets = set(a[i:])
    kept = [t for t in works.split() if t not in targets]
    gw = " ".join(kept) + (" <tests>" if len(kept) < len(works.split()) else "")
    return " ".join(a[:i]) + " <tests>", gw


def note_failure(project, session, command, error):
    """Record a wrong-way failure. Returns an auto lesson if this is the second session
    it failed in, else None."""
    from . import redact
    command = redact.Redactor(project).text(command)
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


def lesson_regex(cmd):
    """The failing command where a command starts (line start or after ; & | ( ), so the
    fix `PYTHONPATH=src python3 -m unittest x` is not blocked as `python3 -m unittest x`."""
    words = [re.escape(w) for w in cmd.split()]
    return r"(?:^|[;&|(])\s*" + r"\s+".join(words) + r"(?=$|[\s;&|)])"


def save_lesson(project, failed, works, why, capture="paired", who=None):
    """A lesson that blocks the failing command from the next try on. Built from the
    redacted commands, so a password in them never reaches the regex or the text."""
    from . import redact
    red = redact.Redactor(project)
    failed, works, why = red.text(failed), red.text(works), red.text(why)
    original = failed
    failed, works = general_lesson(failed, works)
    block = failed[:-len(" <tests>")] if failed.endswith(" <tests>") else failed
    rule = store.add_rule(project, {
        "text": "Use `%s`, not `%s`" % (works, failed),
        "why": why,
        "who": who,
        "kind": "lesson", "origin": "failure", "capture": capture,
        "refs": [works],
        "enforce": {"edit_glob": None, "bash_regex": lesson_regex(block),
                    "instead": "Use `%s` instead" % works},
    })
    enforce.count_violation(project, rule["id"])  # the failure itself was the first time
    _resolve(project, original)
    render.render(project)
    return rule


def pair_success(project, session, command):
    """If this successful command fixes a pending failure from this session, save the lesson."""
    pending = load_pending(project)
    for p in reversed(pending):
        if p.get("session") != session or p.get("resolved"):
            continue
        failed = p.get("command", "")
        for core in segments(command):
            if _head(core) in READING:
                continue  # `grep test README.md` reads about the job, it does not do it
            if same_purpose(failed, core) and not _lesson_exists(project, failed):
                why = "`%s` failed here: %s" % (failed, p.get("error", ""))
                return save_lesson(project, failed, core, why)
    return None
