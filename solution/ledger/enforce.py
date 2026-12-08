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
            if rx and cmd and runs_command(cmd, rx):
                hits.append(r)
                continue
            if _globs(e) and cmd and bash_writes_to(project, cmd, _globs(e)):
                hits.append(r)
        elif tool_name in ("Edit", "Write", "MultiEdit", "NotebookEdit"):
            rel = rel_path(project, (tool_input or {}).get("file_path") or (tool_input or {}).get("notebook_path"))
            if rel and any(globmatch(rel, g) for g in _globs(e)):
                hits.append(r)
    return hits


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


# --- reading a shell command ------------------------------------------------------------
# A wrong block is worse than a missed one, so a command counts as writing a path only when
# it plainly does. Heredoc bodies and quoted text are data, not commands.

_HEREDOC = re.compile(r"<<-?[ \t]*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\1([^\n]*)\n(?:.*?\n)??[ \t]*\2[ \t]*(?=\n|$)", re.S)
_QUOTED_TEXT = re.compile(r"'[^']*'|\"(?:[^\"\\]|\\.)*\"")
_PIECES = re.compile(r"\s*(?:;|&&|\|\||\|&?|&(?!>)|\n)\s*")
_WRAPPERS = {"sudo", "env", "nohup", "time", "exec", "nice", "xargs", "doas"}
# Tools that only look: a forbidden command named after them is an argument, not a run.
READING = {"cat", "less", "more", "head", "tail", "grep", "egrep", "fgrep", "rg", "ag", "ack", "ls", "jq",
           "wc", "diff", "file", "stat", "bat", "sort", "uniq", "cut", "which", "type", "command", "whereis",
           "man", "echo", "printf", "find", "tree", "realpath", "dirname", "basename", "true", "test", "["}
_WRITE_ANY = {"rm", "rmdir", "unlink", "touch", "truncate", "tee", "chmod", "chown", "shred", "mkdir"}
_WRITE_LAST = {"cp", "install", "rsync", "ln", "scp"}
_GIT_WRITES = {"checkout", "restore", "rm", "mv", "reset", "clean", "apply"}
_INTERPRETERS = {"python", "python3", "node", "ruby", "perl", "sh", "bash", "zsh", "php", "deno"}
_REDIR_OUT = {">", ">>", ">|", "&>", "&>>"}
_REDIR_OTHER = {"<", "<<", "<<<", "<&", ">&", "<>"}


def strip_heredocs(cmd):
    return _HEREDOC.sub(lambda m: "<<" + m.group(2) + m.group(3), cmd or "")


def _head(words):
    i = 0
    while i < len(words) and (re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", words[i]) or
                              os.path.basename(words[i]) in _WRAPPERS):
        i += 1
    return (os.path.basename(words[i]), words[i + 1:]) if i < len(words) else ("", [])


def runs_command(cmd, rx):
    """Does cmd run the command rx describes? Checked per part of the command, with quoted
    text and heredoc bodies removed, skipping parts that only read (`which npm`, `grep npm`)."""
    text = _QUOTED_TEXT.sub("''", strip_heredocs(cmd))
    for piece in _PIECES.split(text):
        head, _ = _head(piece.split())
        if not head or head in READING:
            continue
        try:
            if re.search(rx, piece):
                return True
        except re.error:
            return False
    return False


def _segments(cmd):
    try:
        lex = shlex.shlex(strip_heredocs(cmd), posix=True, punctuation_chars=True)
        lex.whitespace_split = True
        tokens = list(lex)
    except ValueError:
        return None
    segs, cur = [], []
    for t in tokens:
        if t in (";", "&&", "||", "|", "&", "|&", "(", ")"):
            if cur:
                segs.append(cur)
            cur = []
        else:
            cur.append(t)
    if cur:
        segs.append(cur)
    return segs


def _split_redirects(seg):
    """(words, files written by > or >>) for one part of a command."""
    words, targets, i = [], [], 0
    while i < len(seg):
        t = seg[i]
        nxt = seg[i + 1] if i + 1 < len(seg) else ""
        if t.isdigit() and (nxt in _REDIR_OUT or nxt in _REDIR_OTHER):
            i += 1
            continue
        if t in _REDIR_OUT:
            if nxt and not nxt.startswith("&") and nxt != "/dev/null":
                targets.append(nxt)
            i += 2
            continue
        if t in _REDIR_OTHER:
            i += 2
            continue
        words.append(t)
        i += 1
    return words, targets


def written_paths(project, cmd):
    """(project-relative path, reaches_inside) for each path a command writes, or None if
    the command can't be read (unbalanced quotes). reaches_inside is True when the write
    also changes what is under a folder (rm -r, mv, git clean, chmod -R, find -delete);
    `mkdir -p src`, `touch src` or `cp x src/` do not touch src/generated/. An interpreter
    running inline code gives ("<inline>", False) plus any Ledger path named in that code."""
    segs = _segments(cmd)
    if segs is None:
        return None
    out, cwd = [], ""

    def add(p, inside):
        rel = rel_path(project, p if os.path.isabs(p) else os.path.join(cwd, p))
        if rel:
            out.append((rel, inside))

    for seg in segs:
        words, redirects = _split_redirects(seg)
        head, args = _head(words)
        opts = [a for a in args if a.startswith("-")]
        plain = [a for a in args if not a.startswith("-")]
        recursive = any(re.match(r"^-[A-Za-z]*[rR]", o) or o in ("--recursive",) for o in opts)
        for t in redirects:
            add(t, False)
        if head == "cd":
            cwd = os.path.join(cwd, plain[0]) if plain and not os.path.isabs(plain[0]) else (plain[0] if plain else "")
        elif head in ("rm", "rmdir", "unlink", "shred"):
            for a in plain:
                add(a, head == "rm" and recursive or head == "rmdir")
        elif head == "mv":
            for a in plain[:-1]:
                add(a, True)  # the source and everything in it goes away
            if plain:
                add(_into(project, cwd, plain[-1], plain[:-1]), True)
        elif head in ("chmod", "chown"):
            for a in plain[1:]:
                add(a, False)  # permissions, not contents
        elif head in ("touch", "truncate", "tee", "mkdir"):
            for a in plain:
                add(a, False)
        elif head in _WRITE_LAST:
            if len(plain) >= 2:
                for src in plain[:-1]:
                    add(_into(project, cwd, plain[-1], [src]), recursive)
        elif head in ("sed", "perl") and any(o.startswith("-i") or o.startswith("--in-place") for o in opts):
            for a in plain:
                add(a, False)
        elif head == "git" and plain and plain[0] in _GIT_WRITES and not (plain[0] == "rm" and "--cached" in opts):
            sub = plain[0]
            for a in plain[1:]:
                add(a, sub in ("clean", "rm") and (sub == "clean" or recursive))
        elif head == "find" and "-delete" in args:
            for a in [x for x in plain if not x.startswith(("*", "{"))][:1]:
                add(a, True)
        elif head == "dd":
            for a in args:
                if a.startswith("of="):
                    add(a[3:], False)
        elif head in _INTERPRETERS and any(o in ("-c", "-e") for o in opts):
            out.append(("<inline>", False))
            for m in LEDGER_PATH_RE.finditer(" ".join(args)):
                add(m.group(0).strip("'\"(= "), False)
    return out


def _into(project, cwd, dest, sources):
    """`cp x src/` writes src/x: a destination that is a folder gets the source's name."""
    full = os.path.join(project, cwd, dest)
    if (dest.endswith("/") or os.path.isdir(full)) and len(sources) == 1:
        return os.path.join(dest, os.path.basename(sources[0].rstrip("/")))
    return dest


def _covers(rel, glob, inside):
    """Writing rel touches glob: rel matches it, or (for a write that reaches inside a
    folder) rel is a folder above it."""
    if globmatch(rel, glob):
        return True
    if not inside:
        return False
    return rel in (".", "") or glob.startswith(rel.rstrip("/") + "/")


def bash_writes_to(project, cmd, globs):
    """A Bash command that really writes to a path an edit rule protects (a redirect into
    it, cp/mv/rm/tee/touch/sed -i on it, git checkout of it), so an edit rule can't be
    dodged through the shell. Reading, searching or running code there is not a write."""
    for rel, inside in written_paths(project, cmd) or []:
        if any(_covers(rel, g, inside) for g in globs):
            return True
    return False


def bash_touches_ledger_files(cmd, project="."):
    """A Bash command that would change Ledger's own files. Reading them, `git add`,
    `git diff` and whole-tree commands like `git restore .` are fine. A command that
    can't be read and names them is refused. Nothing to protect, nothing refused."""
    if not os.path.isdir(os.path.join(project, ".claude", "ledger")):
        return False
    mentions = bool(cmd) and bool(LEDGER_PATH_RE.search(cmd))
    paths = written_paths(project, cmd)
    if paths is None:
        return mentions
    for rel, inside in paths:
        if rel == "<inline>":
            continue
        if protected_path(rel) or _covers(rel, ".claude/ledger/x", inside):
            return True
    if ("<inline>", False) in paths and mentions:
        return True
    return False


def protected_path(rel):
    return bool(rel) and (rel.startswith(".claude/ledger/") or rel == ".claude/ledger"
                          or re.match(r"^\.claude/rules/ledger-[^/]*\.md$", rel) is not None)


def _block_span(project, rel):
    try:
        with open(os.path.join(project, rel), encoding="utf-8", errors="replace") as f:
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
