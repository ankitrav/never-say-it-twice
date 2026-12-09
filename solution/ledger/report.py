"""A read-only report of what Ledger keeps, for the person (`ledger show`, `/ledger`).

It reads ledger.json and state.json and writes nothing: no render, no checks, no
counters. Rules are grouped by where they apply, each with what, why, who, when, the
end condition, where it lives, how it is guarded and how often it was broken.
"""
import json
import os
import re

from . import render, store

MAX_RETIRED = 5


def _command_from_regex(rx):
    """imports.command_regex / learn.lesson_regex("npm test") back to "npm test", for display."""
    m = re.match(r"^\(\?:\^\|\[[^\]]*\]\)(?:\\s\*)?(.*)\(\?=\$\|\[[^\]]*\]\)$", rx or "")
    body = m.group(1) if m else (rx or "")
    body = body.replace(r"\s+", " ")
    return re.sub(r"\\(.)", r"\1", body)


def _when(rule):
    return store.short_date(rule.get("when")) or "date unknown"


def _source(rule):
    origin, capture = rule.get("origin"), rule.get("capture")
    if origin == "import":
        src = rule.get("source") or {}
        return "a line in your %s (line %s)" % (src.get("file", "CLAUDE.md"), src.get("line", "?"))
    if origin == "failure":
        return "learned from a failed command" + (" (seen in two sessions)" if capture == "auto" else "")
    if capture == "auto":
        return "saved automatically from what was said (Claude had not recorded it)"
    return "recorded by Claude when it was said"


def _lives(project, rule):
    if rule.get("site") == "inline":
        src = rule.get("source") or {}
        return "%s line %s (your own line)" % (src.get("file", "CLAUDE.md"), src.get("line", "?"))
    where = render.location(project, rule)
    if where:
        return where
    if rule.get("triggers"):
        return ".claude/ledger/ledger.json; brought up only %s" % (rule.get("moment") or "at its moment")
    if rule.get("capture") == "auto":
        return ".claude/ledger/ledger.json until refined; shown at every session start"
    return ".claude/ledger/ledger.json"


def _guard(rule, counts):
    e = rule.get("enforce") or {}
    if not e:
        return None
    parts = []
    globs = e.get("edit_glob")
    if globs:
        globs = globs if isinstance(globs, list) else [globs]
        parts.append("edits to %s" % ", ".join("`%s`" % g for g in globs))
    if e.get("bash_regex"):
        parts.append("running `%s`" % _command_from_regex(e["bash_regex"]))
    n = counts.get(rule["id"], {}).get("violations", 0)
    nxt = "asks you first" if n == 0 else "is denied"
    line = "blocks %s; broken %d time%s, next break %s" % (" and ".join(parts) or "matching actions",
                                                            n, "" if n == 1 else "s", nxt)
    if e.get("instead"):
        line += ". Instead: %s" % re.sub(r"\s+instead$", "", e["instead"].rstrip("."))
    return line


def _rule_block(project, rule, counts, full=False):
    head = "- **%s** %s" % (rule["id"], rule.get("text", "").strip())
    rows = [head]

    def row(label, value):
        if value:
            rows.append("    %-6s %s" % (label, value))

    row("why", (rule.get("why") or "").strip() or "not given")
    who = rule.get("who") or "unknown"
    row("who", "%s, %s, %s" % (who, _when(rule), _source(rule)))
    u = render.until_text(rule.get("until"))
    row("until", u)
    if rule.get("scope"):
        row("where", ", ".join("`%s`" % s for s in rule["scope"]))
    if rule.get("moment"):
        row("when", rule["moment"])
    row("lives", _lives(project, rule))
    row("guard", _guard(rule, counts))
    if rule.get("stale_reason"):
        row("stale", rule["stale_reason"])
    sup = rule.get("supersedes_line")
    if sup:
        row("wins", 'over %s line %s: "%s"' % (sup.get("file", "CLAUDE.md"), sup.get("line"), sup.get("text", "").strip()))
    for old in rule.get("replaced_lines") or []:
        row("was", '%s line %s, %s: "%s"' % (old.get("file"), old.get("line"), store.short_date(old.get("when")),
                                            (old.get("text") or "").strip()))
    if rule.get("replaces"):
        row("replaces", "rule %s" % rule["replaces"])
    if full:
        for h in rule.get("history") or []:
            row("history", "%s: %s%s" % (store.short_date(h.get("when")), h.get("change", ""),
                                        " (%s)" % h["why"] if h.get("why") else ""))
    return rows


def _section(project, title, rules, counts, full):
    if not rules:
        return []
    out = ["", "## %s" % title]
    for r in rules:
        out += _rule_block(project, r, counts, full)
    return out


def _read(project, name):
    """Read one of Ledger's files without the loaders' side effects (they move a corrupt
    file aside): this view changes nothing. Returns (data, problem)."""
    path = store.ledger_path(project, name)
    if not os.path.exists(path):
        return None, None
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f), None
    except (ValueError, OSError) as e:
        return None, "%s could not be read (%s)" % (os.path.relpath(path, project), e.__class__.__name__)


def show(project, show_all=False, rule_id=None):
    data, problem = _read(project, "ledger.json")
    if problem:
        return "# Ledger\n\n%s. Ledger's hooks will keep a copy of it and start fresh." % problem
    state, _ = _read(project, "state.json")
    counts = state.get("counters", {}) if isinstance(state, dict) else {}
    rules = data.get("rules", []) if isinstance(data, dict) else []
    rules = [r for r in rules if isinstance(r, dict) and r.get("id")]
    name = os.path.basename(os.path.abspath(project))
    if rule_id:
        r = next((x for x in rules if x.get("id") == rule_id), None)
        if not r:
            return "Ledger has no rule %s. Run `ledger show` to see them all." % rule_id
        return "\n".join(["# Ledger rule %s (%s)" % (r["id"], r.get("status", "active"))]
                         + _rule_block(project, r, counts, full=True)
                         + (["    reason %s" % r["status_reason"]] if r.get("status_reason") else []))
    active = [r for r in rules if r.get("status") == "active"]
    if not rules:
        return ("# Ledger: nothing recorded yet in %s\n\nState a rule in passing (\"from now on use pnpm\", "
                "\"don't touch src/billing until the redesign is merged, it'll conflict\") and Ledger keeps "
                "it, with who, when and why." % name)

    lessons = [r for r in active if r.get("kind") == "lesson"]
    imported = [r for r in active if r.get("origin") == "import" and r not in lessons]
    rest = [r for r in active if r not in lessons and r not in imported]
    moments = [r for r in rest if r.get("triggers")]
    scoped = [r for r in rest if r.get("scope") and r not in moments]
    unrefined = [r for r in rest if r.get("capture") == "auto" and r not in moments and r not in scoped]
    everywhere = [r for r in rest if r not in moments and r not in scoped and r not in unrefined]
    guarded = sum(1 for r in active if r.get("enforce"))
    stale = sum(1 for r in active if r.get("stale_reason"))

    out = ["# Ledger: %d active rule%s in %s" % (len(active), "" if len(active) == 1 else "s", name),
           "%d guarded (asked on the first break, blocked after)%s." % (
               guarded, ", %d stale (something they mention no longer exists)" % stale if stale else "")]
    out += _section(project, "Everywhere", everywhere, counts, show_all)
    out += _section(project, "Only in certain folders", scoped, counts, show_all)
    out += _section(project, "Only at a certain task or moment", moments, counts, show_all)
    out += _section(project, "Saved from your words, waiting to be refined", unrefined, counts, show_all)
    out += _section(project, "Lessons from failed commands", lessons, counts, show_all)
    out += _section(project, "Lines from your CLAUDE.md that Ledger enforces", imported, counts, show_all)

    gone = [r for r in rules if r.get("status") != "active"]
    if gone:
        gone.sort(key=lambda r: ((r.get("history") or [{}])[-1].get("when") or r.get("when") or ""), reverse=True)
        shown = gone if show_all else gone[:MAX_RETIRED]
        out += ["", "## No longer applies (%d%s)" % (len(gone), "" if show_all or len(gone) <= MAX_RETIRED
                                                     else ", latest %d" % MAX_RETIRED)]
        for r in shown:
            out.append("- **%s** %s (%s: %s)" % (r["id"], r.get("text", "").strip(), r.get("status"),
                                                 r.get("status_reason") or "no reason recorded"))
        if not show_all and len(gone) > MAX_RETIRED:
            out.append("  `ledger show --all` lists them all.")
    out += ["", "Read-only view of .claude/ledger/ledger.json. To change a rule, just tell Claude; "
                "to drop one, ask Claude to forget it. `ledger show ID` shows one rule's full history."]
    return "\n".join(out)
