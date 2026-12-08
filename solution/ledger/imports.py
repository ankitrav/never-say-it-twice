"""Conservative import of enforceable lines from the person's own CLAUDE.md (job 6).

Only a line that names a backticked command or path in one of three clear forms is
imported, and only when the rule part has no condition or hedge (if, when, until,
without asking, in CI, maybe, ...). Anything else is left alone: a wrong block on
the person's machine is worse than a missed one.

  Use `X` instead of `Y`  /  Use `X`, not `Y`      -> block `Y`, instead: use `X`
  Never run `Y`  /  Don't use `Y`                    -> block `Y`
  Don't edit `P`  /  Never touch `P`                 -> block edits under `P`

Imported rules are origin "import", site "inline": they stay in the person's lines
and are never rendered into Ledger's block. When the line leaves CLAUDE.md, the
rule is retired.
"""
import os
import re

from . import render, store

_LIST_MARK = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")
_USE = re.compile(r"^(?:always\s+)?(?:use\s+)?`([^`]+)`\s*,?\s*(?:not|instead of|rather than)\s+`([^`]+)`", re.I)
_USE2 = re.compile(r"^(?:always\s+)?use\s+`([^`]+)`\s+instead\s+of\s+`([^`]+)`", re.I)
_RUN = re.compile(r"^(?:never|don't|dont|do not)\s+(?:ever\s+)?(?:run|use|call|execute)\s+`([^`]+)`", re.I)
_EDIT = re.compile(r"^(?:never|don't|dont|do not)\s+(?:ever\s+)?(?:edit|touch|modify|change)\s+`([^`]+)`", re.I)
_USE_LATER = re.compile(r"\buse\s+`([^`]+)`(?:\s+instead)?", re.I)
_HEDGE = re.compile(
    r"\?|\b(?:maybe|sometimes|usually|prefer|try|if|unless|except|when|whenever|until|without|"
    r"in ci|on ci|in production|in prod|any ?more|for now|rarely|generally|mostly|ideally|"
    r"possibly|probably|might|could|ask|asking|first)\b", re.I)
_SEPARATOR = re.compile(r"\s*(?:[;,:]|\s[-–—]\s|\sbecause\s|\ssince\s|\sas\s)")
_FENCE = re.compile(r"^\s*(```|~~~)")


def candidate_lines(text):
    """(line number, line) for lines outside Ledger's block and code fences that contain a backtick."""
    out, in_block, in_fence = [], False, False
    for n, line in enumerate(text.splitlines(), 1):
        if render.START in line:
            in_block = True
            continue
        if render.END in line:
            in_block = False
            continue
        if _FENCE.match(line):
            in_fence = not in_fence
            continue
        if not in_block and not in_fence and "`" in line:
            out.append((n, line))
    return out


def command_regex(cmd):
    """Match a command at a command boundary: `npm test` matches "cd x && npm test -w",
    not "pnpm test" or "npm testing"."""
    words = [re.escape(w) for w in cmd.split()]
    return r"(?:^|[\s;&|(])" + r"\s+".join(words) + r"(?=$|[\s;&|)])"


def path_glob(p, project):
    p = p.strip()
    if p.startswith("./"):
        p = p[2:]
    if not p or " " in p or not ("/" in p or "." in p or "*" in p):
        return None
    if "*" in p:
        return p
    full = os.path.join(project, p.rstrip("/"))
    if os.path.isdir(full) or p.endswith("/"):
        return p.rstrip("/") + "/**"
    if os.path.isfile(full) or "." in os.path.basename(p):
        return p
    return None


def _split(body, m_end):
    """(rule part, why) after a match: the why follows a separator like ";" or ", because"."""
    rest = body[m_end:]
    sep = _SEPARATOR.search(rest)
    if not sep:
        return body, ""
    why = rest[sep.end():].strip().rstrip(".").strip()
    return body[:m_end] + rest[:sep.start()], why


def parse_line(line, lineno, project, rel="CLAUDE.md"):
    """Fields for an enforceable rule from one CLAUDE.md line, or None."""
    body = _LIST_MARK.sub("", line).strip()
    where = "%s line %d" % (rel, lineno)
    m = _USE2.match(body) or _USE.match(body)
    if m:
        good, bad = m.group(1).strip(), m.group(2).strip()
        main, why = _split(body, m.end())
        if _HEDGE.search(main) or len(bad) < 2:
            return None
        enforce = {"edit_glob": None, "bash_regex": command_regex(bad),
                   "instead": "Use `%s` instead (%s)" % (good, where)}
        refs = [bad]
        scope = []
    else:
        m = _RUN.match(body)
        if m:
            bad = m.group(1).strip()
            main, why = _split(body, m.end())
            if _HEDGE.search(main) or len(bad) < 2:
                return None
            later = _USE_LATER.search(body[m.end():])
            instead = ("Use `%s` instead (%s)" % (later.group(1), where) if later
                       else "Don't run `%s`; see %s" % (bad, where))
            enforce = {"edit_glob": None, "bash_regex": command_regex(bad), "instead": instead}
            refs = [bad]
            scope = []
        else:
            m = _EDIT.match(body)
            if not m:
                return None
            target = m.group(1).strip()
            main, why = _split(body, m.end())
            glob = path_glob(target, project)
            if _HEDGE.search(main) or not glob:
                return None
            enforce = {"edit_glob": glob, "bash_regex": None,
                       "instead": "Leave `%s` alone, as %s says; ask the user first" % (target, where)}
            refs = [target]
            scope = [glob]
    return {
        "text": body, "why": why, "enforce": enforce, "refs": refs, "scope": scope,
        "origin": "import", "site": "inline", "kind": "convention",
        "source": {"file": rel, "line": lineno},
    }


def sync(project):
    """Bring imported rules in line with CLAUDE.md. Writes only when something changed.
    Returns (added, retired): lists of rules."""
    path = render.claude_md_path(project)
    rel = os.path.relpath(path, project)
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            text = f.read().replace("\r\n", "\n")
    except OSError:
        text = ""
    parsed = {}
    for n, line in candidate_lines(text):
        fields = parse_line(line, n, project, rel)
        if fields and fields["text"] not in parsed:
            parsed[fields["text"]] = fields
    data = store.load_ledger(project)
    imported = [r for r in data["rules"] if r.get("origin") == "import"]
    if not parsed and not any(r.get("status") == "active" for r in imported):
        return [], []
    added, retired, changed = [], [], False
    with store.locked(project):
        data = store.load_ledger(project)
        by_text = {}
        for r in data["rules"]:
            if r.get("origin") == "import":
                by_text.setdefault(r["text"], r)
        now = store.now_iso()
        for t, fields in parsed.items():
            r = by_text.get(t)
            if r is None:
                added.append(store.new_rule(project, data, fields))
                changed = True
            elif r.get("status") == "active":
                if r.get("source") != fields["source"] or r.get("enforce") != fields["enforce"]:
                    r["source"], r["enforce"] = fields["source"], fields["enforce"]
                    changed = True
            elif r.get("status_reason", "").startswith("no longer in"):
                r["status"], r["status_reason"] = "active", ""
                r["source"], r["enforce"] = fields["source"], fields["enforce"]
                r.setdefault("history", []).append({"when": now, "change": "back in %s" % rel})
                changed = True
        for r in data["rules"]:
            if r.get("origin") == "import" and r.get("status") == "active" and r["text"] not in parsed:
                r["status"] = "retired"
                r["status_reason"] = "no longer in %s" % rel
                r.setdefault("history", []).append({"when": now, "change": "retired", "why": r["status_reason"]})
                retired.append(r)
                changed = True
        if changed:
            store.save_ledger(project, data)
    return added, retired


# --- enforce patterns for rules saved from the user's own words ---------------------------

_DONT_TOUCH = re.compile(r"\b(?:don't|dont|do not|never)\s+(?:ever\s+)?(?:touch|edit|modify|change)\b", re.I)
_RUN_ANY = re.compile(r"\b(?:never|don't|dont|do not)\s+(?:ever\s+)?(?:run|use|call)\s+`([^`]+)`", re.I)
_USE_ANY = re.compile(r"\buse\s+`([^`]+)`\s*,?\s*(?:not|instead of|rather than)\s+`([^`]+)`", re.I)


def enforce_from_words(text, scope, until=None):
    """An enforce pattern for a rule saved by the Stop fallback, when its wording is clear."""
    m = _USE_ANY.search(text)
    if m:
        return {"edit_glob": None, "bash_regex": command_regex(m.group(2)),
                "instead": "Use `%s` instead" % m.group(1)}
    m = _RUN_ANY.search(text)
    if m:
        return {"edit_glob": None, "bash_regex": command_regex(m.group(1)),
                "instead": "Don't run `%s`; the user asked not to" % m.group(1)}
    if scope and _DONT_TOUCH.search(text):
        u = render.until_text(until)
        return {"edit_glob": scope[0] if len(scope) == 1 else list(scope), "bash_regex": None,
                "instead": "Leave %s alone%s; ask the user first" % (", ".join(scope), " until " + u if u else "")}
    return None
