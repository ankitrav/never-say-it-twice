"""Job 6: block a rule that keeps being broken, and stop Claude unblocking itself.

- A rule with an enforce pattern (edit_glob and/or bash_regex) is checked on every
  matching tool call. First violation: allowed, with a warning. From the second:
  denied, with a reason that names the rule, who set it, when, why, and what to do
  instead. Counters live in the gitignored state.json.
- Ledger's own files (.claude/ledger/**, .claude/rules/ledger-*.md, the managed
  block in CLAUDE.md) cannot be edited by Claude, through Edit/Write or Bash.
- `ledger forget` runs only in a turn where the user asked to forget a rule.
"""
import os
import re
import shlex

from . import render, store

LEDGER_PATH_RE = re.compile(r"(?:^|[\s'\"=(/])\.claude/(?:ledger(?:/|\b)|rules/ledger-)")
READ_ONLY = {"cat", "less", "more", "head", "tail", "grep", "egrep", "rg", "ls", "jq", "wc",
             "diff", "file", "stat", "bat", "sort", "uniq", "cut"}
READ_ONLY_GIT = {"diff", "log", "show", "status", "blame"}
FORGET_ASKED = re.compile(
    r"\b(?:forget|drop|remove|delete|retire|scrap|get rid of|undo|discard)\b.{0,40}?"
    r"\b(?:rule|rules|that|it|this|decision|instruction|r\d+)\b"
    r"|\b(?:no longer applies|doesn't apply any ?more|does not apply any ?more|not needed any ?more|"
    r"we don't need (?:that|this) rule)\b", re.IGNORECASE)


# --- glob matching ------------------------------------------------------------------


def _glob_re(pattern):
    out, i = "", 0
    while i < len(pattern):
        c = pattern[i]
        if pattern.startswith("**/", i):
            out += "(?:.*/)?"
            i += 3
        elif pattern.startswith("**", i):
            out += ".*"
            i += 2
        elif c == "*":
            out += "[^/]*"
            i += 1
        elif c == "?":
            out += "[^/]"
            i += 1
        else:
            out += re.escape(c)
            i += 1
    return re.compile("^" + out + "$")


def globmatch(path, pattern):
    return bool(_glob_re(pattern.lstrip("./") if pattern.startswith("./") else pattern).match(path))


def rel_path(project, file_path):
    """file_path relative to the project with forward slashes, or None if outside it."""
    if not file_path:
        return None
    full = os.path.realpath(file_path if os.path.isabs(file_path) else os.path.join(project, file_path))
    root = os.path.realpath(project)
    if full != root and not full.startswith(root + os.sep):
        return None
    return os.path.relpath(full, root).replace(os.sep, "/")


# --- rule enforcement -----------------------------------------------------------------


def _globs(enforce):
    g = (enforce or {}).get("edit_glob")
    if not g:
        return []
    return g if isinstance(g, list) else [g]


def matching_rules(project, tool_name, tool_input, rules):
    """Active rules whose enforce pattern this tool call breaks."""
    hits = []
    for r in rules:
        e = r.get("enforce") or {}
        if r.get("status") != "active" or not e:
            continue
        if tool_name == "Bash":
            rx = e.get("bash_regex")
            cmd = (tool_input or {}).get("command", "")
            if rx and cmd:
                try:
                    if re.search(rx, cmd):
                        hits.append(r)
                        continue
                except re.error:
                    pass
            if _globs(e) and cmd and bash_writes_to(project, cmd, _globs(e)):
                hits.append(r)
        elif tool_name in ("Edit", "Write", "MultiEdit", "NotebookEdit"):
            rel = rel_path(project, (tool_input or {}).get("file_path") or (tool_input or {}).get("notebook_path"))
            if rel and any(globmatch(rel, g) for g in _globs(e)):
                hits.append(r)
    return hits


def bash_writes_to(project, cmd, globs):
    """A Bash command that is not read-only and names a path an edit rule protects
    (sed -i, cp, mv, rm, > ...), so an edit rule can't be dodged through the shell."""
    if _read_only(cmd):
        return False
    for seg in _segments(cmd) or []:
        for tok in seg[1:]:
            if tok.startswith("-") or "/" not in tok and "." not in tok:
                continue
            rel = rel_path(project, tok)
            if not rel:
                continue
            for g in globs:
                if globmatch(rel, g) or g.startswith(rel.rstrip("/") + "/"):
                    return True
    return False


def count_violation(project, rule_id):
    """Add one violation; returns the new count."""
    with store.state_txn(project) as s:
        c = s.setdefault("counters", {}).setdefault(rule_id, {"violations": 0})
        c["violations"] = c.get("violations", 0) + 1
        c["last"] = store.now_iso()
        return c["violations"]


def violations(project, rule_id, state=None):
    state = state if state is not None else store.load_state(project)
    return state.get("counters", {}).get(rule_id, {}).get("violations", 0)


def _provenance(rule):
    return "%s, %s" % (rule.get("who", "user"), store.short_date(rule.get("when")))


def deny_reason(rule):
    parts = ['Blocked by Ledger: rule %s "%s" (%s) has been broken before.' % (
        rule["id"], rule.get("text", "").rstrip("."), _provenance(rule))]
    if rule.get("why"):
        parts.append("Why: %s." % rule["why"].rstrip("."))
    instead = (rule.get("enforce") or {}).get("instead")
    parts.append("Instead: %s." % (instead.rstrip(".") if instead else
                                   "follow the rule, or ask the user whether it still applies"))
    return " ".join(parts)


def count_session_deny(project, session, rule_id):
    """Denials of this rule in this session; returns the new count."""
    with store.state_txn(project) as s:
        d = s.setdefault("denies", {})
        cur = d.setdefault(session, {})
        cur[rule_id] = cur.get(rule_id, 0) + 1
        for old in list(d)[:-20]:
            del d[old]
        return cur[rule_id]


def stop_retrying(rule):
    return (" Stop retrying: this has been blocked several times now. Don't look for a way around it. "
            "Tell the user what you were trying to do and ask whether rule %s still applies; if they say "
            "it no longer does, run `ledger forget %s --why \"<their words>\"` in that turn." % (rule["id"], rule["id"]))


def ask_reason(rule):
    return warning(rule).replace("Ledger will block it next time.",
                                 "Allow it once? Ledger will block it next time.")


def warning(rule):
    instead = (rule.get("enforce") or {}).get("instead")
    msg = 'Ledger: this breaks rule %s "%s" (%s).' % (rule["id"], rule.get("text", "").rstrip("."), _provenance(rule))
    if rule.get("why"):
        msg += " Why: %s." % rule["why"].rstrip(".")
    if instead:
        msg += " Instead: %s." % instead.rstrip(".")
    return msg + " Ledger will block it next time."


# --- self-protection --------------------------------------------------------------------


def _segments(cmd):
    try:
        lex = shlex.shlex(cmd, posix=True, punctuation_chars=True)
        lex.whitespace_split = True
        tokens = list(lex)
    except ValueError:
        return None
    segs, cur = [], []
    for t in tokens:
        if t in (";", "&&", "||", "|", "&", "|&"):
            if cur:
                segs.append(cur)
            cur = []
        else:
            cur.append(t)
    if cur:
        segs.append(cur)
    return segs


def _read_only(cmd):
    if ">" in cmd:
        return False
    segs = _segments(cmd)
    if not segs:
        return False
    for seg in segs:
        head = os.path.basename(seg[0])
        if head == "git":
            if len(seg) < 2 or seg[1] not in READ_ONLY_GIT:
                return False
        elif head not in READ_ONLY:
            return False
    return True


def bash_touches_ledger_files(cmd):
    """A Bash command that would change Ledger's own files (reads are fine)."""
    return bool(cmd) and bool(LEDGER_PATH_RE.search(cmd)) and not _read_only(cmd)


def protected_path(rel):
    return bool(rel) and (rel.startswith(".claude/ledger/") or rel == ".claude/ledger"
                          or re.match(r"^\.claude/rules/ledger-[^/]*\.md$", rel) is not None)


def _block_span(project, rel):
    try:
        with open(os.path.join(project, rel), encoding="utf-8") as f:
            text = f.read()
    except OSError:
        return None, None
    m = re.search(re.escape(render.START) + r".*?" + re.escape(render.END), text, re.DOTALL)
    return ((m.start(), m.end()) if m else None), text


def edits_managed_block(project, tool_name, tool_input):
    """True when an Edit/Write to CLAUDE.md would change Ledger's managed block:
    a Write that drops or alters it, or an Edit whose text overlaps it in the file."""
    rel = rel_path(project, (tool_input or {}).get("file_path"))
    if rel not in ("CLAUDE.md", ".claude/CLAUDE.md"):
        return False
    span, text = _block_span(project, rel)
    if not span:
        return False
    block = text[span[0]:span[1]]
    if tool_name == "Write":
        return block not in ((tool_input or {}).get("content") or "")
    olds = [(tool_input or {}).get("old_string") or ""]
    olds += [(e or {}).get("old_string") or "" for e in (tool_input or {}).get("edits") or []]
    for old in olds:
        if not old:
            continue
        start = text.find(old)
        while start != -1:
            if start < span[1] and start + len(old) > span[0]:
                return True
            start = text.find(old, start + 1)
    return False


def forget_asked(prompt):
    return bool(FORGET_ASKED.search(prompt or ""))
