"""ledger.json -> files Claude Code loads natively.

  CLAUDE.md, between START and END     active, refined, unscoped rules (site: block)
  .claude/rules/ledger-<slug>.md       active, refined, scoped rules, with paths: frontmatter

Not rendered: rules saved by the Stop fallback until refined (capture: auto),
rules that live in the person's own lines (site: inline), and inactive rules.
Rendering is deterministic, and a file is written only when its content changes,
so an unchanged ledger gives zero diff.
"""
import os
import re

from . import redact, store

START = "<!-- ledger:start -->"
END = "<!-- ledger:end -->"
HEADER = "## Rules recorded by Ledger\n<!-- Managed by the Ledger plugin: change with `ledger add --replaces ID`, not by hand. -->"
RULES_DIR = os.path.join(".claude", "rules")
MAX_BLOCK_LINES = 15

_BLOCK_RE = re.compile(r"\n*" + re.escape(START) + r".*?" + re.escape(END) + r"\n?", re.DOTALL)


def until_text(until):
    if not until:
        return ""
    t, v = until.get("type"), until.get("value", "")
    if t == "branch_merged":
        return "branch `%s` merged" % v
    if t == "path_exists":
        return "`%s` exists" % v
    if t == "path_missing":
        return "`%s` is gone" % v
    return str(v)


def _sentence(text):
    text = (text or "").strip()
    return text if text.endswith((".", "!", "?")) else text + "."


def rule_line(rule, marker="- ", with_id=True):
    parts = [marker + _sentence(rule.get("text", ""))]
    why = (rule.get("why") or "").strip()
    if why:
        parts.append("Why: " + _sentence(why))
    meta = [rule.get("who", "user"), store.short_date(rule.get("when"))]
    u = until_text(rule.get("until"))
    tail = ", ".join(meta)
    if u:
        tail += "; until: " + u
    if with_id:
        tail += ", " + rule["id"]
    parts.append("(%s)" % tail)
    return " ".join(parts)


def renderable(rule):
    return (rule.get("status") == "active" and rule.get("capture") != "auto"
            and rule.get("site", "block") == "block")


def claude_md_path(project):
    root = os.path.join(project, "CLAUDE.md")
    alt = os.path.join(project, ".claude", "CLAUDE.md")
    if not os.path.exists(root) and os.path.exists(alt):
        return alt
    return root


def _slug(glob):
    s = re.sub(r"[^A-Za-z0-9]+", "-", glob.replace("**", "").replace("*", "")).strip("-").lower()
    return s or "all"


def _write_if_changed(project, path, text, changed, eol="\n"):
    try:
        current, _ = store.read_doc(path)
    except store.NotText:
        return
    if current == text:
        return
    d = os.path.dirname(path)
    if not os.path.isdir(d):
        os.makedirs(d)
    # Ledger's lines are redacted when built; the person's text stays as is, line ends included.
    store.write_doc(path, text, eol)
    changed.append(os.path.relpath(path, project))


def _render_claude_md(project, rules, changed):
    red = redact.Redactor(project)
    lines = [red.text(rule_line(r)) for r in rules][-MAX_BLOCK_LINES:]
    path = claude_md_path(project)
    try:
        current, eol = store.read_doc(path)
    except store.NotText:
        return  # not UTF-8: never rewritten; SessionStart shows these rules instead
    if current is None and not lines:
        return
    current = current or ""
    existing = _BLOCK_RE.search(current)
    if not lines:
        if existing is None:
            return  # nothing of ours in the file: leave it byte for byte
        # Take out the block and the one blank line Ledger put before it; nothing else.
        start = current.index(START)
        end = current.index(END, start) + len(END)
        before, after = current[:start], current[end:]
        if after.startswith("\n"):
            after = after[1:]
        if before.endswith("\n\n"):
            before = before[:-1]
        new = before + after
    else:
        block = START + "\n" + HEADER + "\n" + "\n".join(lines) + "\n" + END + "\n"
        if existing is not None:
            # Update the block where it is, so the person's layout and the diff stay minimal.
            new = _BLOCK_RE.sub(lambda m: ("\n\n" if m.start() > 0 else "") + block, current, count=1)
        else:
            # Append after the person's text, keeping it byte for byte (only a missing final
            # newline is added), with one blank line before the block.
            base = current if not current or current.endswith("\n") else current + "\n"
            new = base + ("\n" if base else "") + block  # always exactly one blank line: removable
    _write_if_changed(project, path, new, changed, eol)


def _render_rules_files(project, rules, changed):
    red = redact.Redactor(project)
    groups = {}
    for r in rules:
        key = tuple(r["scope"])
        groups.setdefault(key, []).append(r)
    wanted = {}
    for scope, rs in groups.items():
        name = "ledger-%s.md" % _slug(scope[0])
        while name in wanted:
            name = name[:-3] + "-x.md"
        globs = "\n".join('  - "%s"' % g.replace('"', '\\"') for g in scope)
        body = ("---\npaths:\n" + globs + "\n---\n"
                + "# Ledger rules for %s\n" % ", ".join(scope)
                + "<!-- Managed by the Ledger plugin: change with `ledger add --replaces ID`, not by hand. -->\n"
                + "\n".join(red.text(rule_line(r)) for r in rs) + "\n")
        wanted[name] = body
    d = os.path.join(project, RULES_DIR)
    for name, body in sorted(wanted.items()):
        _write_if_changed(project, os.path.join(d, name), body, changed)
    if os.path.isdir(d):
        for name in sorted(os.listdir(d)):
            if name.startswith("ledger-") and name.endswith(".md") and name not in wanted:
                os.remove(os.path.join(d, name))
                changed.append(os.path.join(RULES_DIR, name))


def location(project, rule):
    """Where a rule is rendered (relative path), or None if it is kept in ledger.json only."""
    if not renderable(rule):
        return None
    if rule.get("scope"):
        return os.path.join(RULES_DIR, "ledger-%s.md" % _slug(rule["scope"][0]))
    if rule.get("triggers"):
        return None
    return os.path.relpath(claude_md_path(project), project)


def render(project, data=None):
    """Bring CLAUDE.md's block and the ledger rules files in line with ledger.json.
    Returns the list of files changed (relative paths); empty when nothing changed."""
    data = data or store.load_ledger(project)
    active = [r for r in data["rules"] if renderable(r)]
    changed = []
    # A rule tied to a moment ("when migrating") is brought up by the hooks at that moment;
    # the CLAUDE.md block loads everywhere, so it does not go there.
    _render_claude_md(project, [r for r in active if not r.get("scope") and not r.get("triggers")], changed)
    _render_rules_files(project, [r for r in active if r.get("scope")], changed)
    return changed
