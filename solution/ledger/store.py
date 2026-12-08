"""Ledger's files in the target project, and the only code that writes them.

  .claude/ledger/ledger.json   rules, committed
  .claude/ledger/state.json    counters and turn flags, gitignored
  .claude/ledger/pending.json  failed commands waiting for a fix, gitignored
  .claude/ledger/.gitignore    keeps the two volatile files out of git

Every write is redacted first and written atomically (temp file + rename) under
a file lock, so two hooks firing together cannot corrupt the ledger.
"""
import datetime
import fcntl
import json
import os
import subprocess
import tempfile
from contextlib import contextmanager

from . import redact

LEDGER_DIR = os.path.join(".claude", "ledger")
GITIGNORE = "# Written by the Ledger plugin: volatile files stay out of git.\nstate.json\npending.json\nerrors.log\n*.lock\n*.tmp\n*.bad-*\n"


def now_iso():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def short_date(iso):
    return (iso or "")[:10]


def find_project_dir(start=None, env=None):
    """CLAUDE_PROJECT_DIR if set, else the nearest folder up with .claude/ledger or .git."""
    env = os.environ if env is None else env
    if env.get("CLAUDE_PROJECT_DIR"):
        return os.path.realpath(env["CLAUDE_PROJECT_DIR"])
    start = os.path.realpath(start or os.getcwd())
    d = start
    while True:
        if os.path.isdir(os.path.join(d, LEDGER_DIR)) or os.path.exists(os.path.join(d, ".git")):
            return d
        parent = os.path.dirname(d)
        if parent == d:
            return start
        d = parent


def ledger_path(project, name=""):
    return os.path.join(project, LEDGER_DIR, name) if name else os.path.join(project, LEDGER_DIR)


def _ensure_dir(project):
    d = ledger_path(project)
    if not os.path.isdir(d):
        os.makedirs(d)
    gi = os.path.join(d, ".gitignore")
    try:
        with open(gi, encoding="utf-8") as f:
            current = f.read()
    except OSError:
        current = None
    # Ours to keep current; a file someone else wrote there is left alone.
    if current is None or (current != GITIGNORE and current.startswith("# Written by the Ledger plugin")):
        _atomic_write(gi, GITIGNORE)
    return d


@contextmanager
def locked(project):
    _ensure_dir(project)
    fd = os.open(ledger_path(project, "ledger.lock"), os.O_CREAT | os.O_RDWR, 0o644)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)


class NotText(Exception):
    """The person's file is not UTF-8: Ledger reads around it and never rewrites it."""


def read_doc(path):
    """The person's text file as (text with "\n" line ends, the file's own line end).
    (None, "\n") if missing. Raises NotText if it is not UTF-8. Lines are always counted
    with text.split("\n"), so line numbers agree everywhere."""
    try:
        with open(path, "rb") as f:
            raw = f.read()
    except OSError:
        return None, "\n"
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise NotText(path)
    if "\r\n" in text and text.count("\r\n") == text.count("\n"):
        return text.replace("\r\n", "\n"), "\r\n"
    return text, "\n"


def write_doc(path, text, eol="\n"):
    """Write text back with the file's own line ends."""
    _atomic_write(path, text.replace("\n", eol) if eol != "\n" else text)


def is_text(path):
    try:
        read_doc(path)
        return True
    except NotText:
        return False


def _atomic_write(path, text):
    d = os.path.dirname(path)
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".tmp-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="") as f:
            f.write(text)
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def write_text(project, path, text, redactor=None):
    """Redact, then write atomically. The single gate for every file Ledger writes."""
    r = redactor or redact.Redactor(project)
    _atomic_write(path, r.text(text))


def _write_json(project, name, obj, redactor=None):
    r = redactor or redact.Redactor(project)
    clean = r.obj(obj)
    _atomic_write(ledger_path(project, name), json.dumps(clean, indent=2, ensure_ascii=False) + "\n")


def _read_json(project, name, default):
    path = ledger_path(project, name)
    if not os.path.exists(path):
        return default
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (ValueError, OSError):
        # Keep the broken file for the person to look at; never silently lose it.
        try:
            os.replace(path, path + ".bad-" + now_iso().replace(":", ""))
        except OSError:
            pass
        return default


# --- ledger.json ---------------------------------------------------------------


def load_ledger(project):
    data = _read_json(project, "ledger.json", None)
    if not isinstance(data, dict) or not isinstance(data.get("rules"), list):
        data = {"version": 1, "next_id": 1, "rules": []}
    data.setdefault("next_id", len(data["rules"]) + 1)
    return data


def save_ledger(project, data):
    _ensure_dir(project)
    _write_json(project, "ledger.json", data)


def author(project, who=None):
    if who:
        return who
    try:
        out = subprocess.run(
            ["git", "config", "user.name"], cwd=project, timeout=1,
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, universal_newlines=True,
        ).stdout.strip()
        if out:
            return out
    except Exception:
        pass
    return os.environ.get("USER") or "user"


RULE_DEFAULTS = {
    "why": "",
    "kind": "decision",
    "origin": "user",
    "capture": "manual",
    "site": "block",
    "scope": [],
    "until": None,
    "refs": [],
    "enforce": None,
    "status": "active",
    "status_reason": "",
    "replaces": None,
    "replaced_lines": [],
    "history": [],
}


def new_rule(project, data, fields):
    """Create a rule inside an already loaded (and locked) ledger. The caller saves."""
    rule = dict(RULE_DEFAULTS)
    rule.update({k: v for k, v in fields.items() if v is not None})
    rule["id"] = "r%d" % data["next_id"]
    rule["who"] = author(project, fields.get("who"))
    rule["when"] = fields.get("when") or now_iso()
    rule["history"] = [{"when": rule["when"], "change": "created"}]
    data["next_id"] += 1
    replaced = fields.get("replaces")
    if replaced:
        for old in data["rules"]:
            if old["id"] == replaced and old["status"] == "active":
                old["status"] = "superseded"
                old["status_reason"] = "replaced by %s" % rule["id"]
                old.setdefault("history", []).append(
                    {"when": rule["when"], "change": "superseded", "by": rule["id"]})
    data["rules"].append(rule)
    return rule


def add_rule(project, fields):
    """Create a rule with provenance and save it. Returns the saved rule."""
    with locked(project):
        data = load_ledger(project)
        rule = new_rule(project, data, fields)
        save_ledger(project, data)
        return redact.Redactor(project).obj(rule)


def active_rules(project, data=None):
    data = data or load_ledger(project)
    return [r for r in data["rules"] if r.get("status") == "active"]


def get_rule(project, rule_id, data=None):
    data = data or load_ledger(project)
    for r in data["rules"]:
        if r["id"] == rule_id:
            return r
    return None


# --- state.json ----------------------------------------------------------------


def load_state(project):
    s = _read_json(project, "state.json", None)
    return s if isinstance(s, dict) else {}


def save_state(project, state):
    _ensure_dir(project)
    _write_json(project, "state.json", state)


@contextmanager
def state_txn(project):
    """Read-modify-write state.json under the lock."""
    with locked(project):
        s = load_state(project)
        yield s
        save_state(project, s)


def mark_handled(project):
    """Called by the CLI when add/learn/skip succeeded: the current turn is handled."""
    with state_txn(project) as s:
        s["last_handled"] = now_iso()


def handled_since(project, iso):
    last = load_state(project).get("last_handled")
    return bool(last and iso and last >= iso)


def log_error(project, where, exc):
    """Append a short, redacted line to the gitignored errors.log. Never raises."""
    try:
        _ensure_dir(project)
        path = ledger_path(project, "errors.log")
        line = redact.Redactor(project).text("%s %s: %r\n" % (now_iso(), where, exc))
        old = ""
        if os.path.exists(path):
            with open(path, encoding="utf-8", errors="replace") as f:
                old = "".join(f.readlines()[-49:])
        _atomic_write(path, old + line)
    except Exception:
        pass
