"""The `ledger` command Claude runs through Bash. See SPEC.md, "CLI".

Exit codes: 0 done, 1 error, 2 usage, 3 similar rules found (nothing saved),
4 refused (forget without the user asking).
Every success that records or dismisses a rule marks the turn handled, so the
Stop hook's fallback knows it does not need to save anything itself.
"""
import argparse
import os
import re
import sys

from . import checks, gitinfo, imports, match, redact, render, store

UNTIL_TYPES = ("branch_merged", "path_exists", "path_missing", "date")


def parse_until(raw, project=None):
    if not raw:
        return None
    t, sep, v = raw.partition(":")
    if sep and t in UNTIL_TYPES and v:
        until = {"type": t, "value": v.strip()}
        if t == "branch_merged" and project:
            until.update(gitinfo.snapshot(project, until["value"]))
        return until
    return {"type": "text", "value": raw}


def _print(s):
    print(redact.redact(s))


def _enforce(project, a, text, until):
    """The flags Claude gave, or else the pattern the Stop fallback would derive from the
    wording (so "never edit vendor/" guards vendor/** even when Claude forgets --edit-glob)."""
    if a.edit_glob or a.bash_regex or a.instead:
        return {"edit_glob": a.edit_glob, "bash_regex": a.bash_regex, "instead": a.instead}
    return imports.enforce_from_words(text, a.scope or match.extract_scope(text, project), until)


def cmd_add(project, a):
    data = store.load_ledger(project)
    if a.replaces and not store.get_rule(project, a.replaces, data):
        _print("ledger: no rule %s. Run `ledger list` to see ids." % a.replaces)
        return 2
    if a.replaces_line is not None:
        return _add_replacing_line(project, a)
    if not a.replaces and not a.new:
        cands = [r for r in match.similar(a.text, store.active_rules(project, data))]
        lines = match.similar_lines(a.text, project)
        if cands or lines:
            _print("Not saved: something similar already exists. Replace the outdated one, or keep both:")
            for r in cands:
                _print("  rule %s: %s" % (r["id"], r["text"]))
            for l in lines:
                _print("  %s line %d: %s  (to rewrite it: --replaces-line %d)" % (
                    l["file"], l["line"], l["text"].strip(), l["line"]))
            _print("Run again with --replaces ID (update that rule), --replaces-line N (rewrite that "
                   "CLAUDE.md line in place), or --new (it is a different rule).")
            return 3
    enforce = _enforce(project, a, a.text, parse_until(a.until, project))
    moment = triggers = None
    if a.when:
        from . import scope
        moment = a.when.strip()
        moment = moment if moment.lower().startswith(("when", "before", "after", "while", "if", "during")) else "when " + moment
        triggers = scope.moment_stems(a.when)
    rule = store.add_rule(project, {
        "moment": moment,
        "triggers": triggers,
        "text": a.text.strip(),
        "why": (a.why or "").strip(),
        "who": a.who,
        "kind": a.kind,
        "scope": a.scope or [],
        "until": parse_until(a.until, project),
        "refs": a.refs or [],
        "enforce": enforce,
        "replaces": a.replaces,
    })
    old_rule = store.get_rule(project, a.replaces) if a.replaces else None
    render.render(project)
    store.mark_handled(project)
    md = render.claude_md_path(project)
    if os.path.exists(md) and not store.is_text(md):
        _print("Saved %s: %s\n%s is not UTF-8, so Ledger left it alone; the rule is kept in "
               ".claude/ledger/ledger.json and shown at every session start." % (
                   rule["id"], rule["text"], os.path.relpath(md, project)))
        return 0
    msg = ["Saved %s: %s%s" % (rule["id"], rule["text"], " (replaces %s)" % a.replaces if a.replaces else "")]
    # Show the exact change, so the person sees what they are accepting.
    where = render.location(project, rule)
    if where:
        msg.append("Added to %s: %s" % (where, render.rule_line(rule)))
    elif rule.get("triggers"):
        msg.append("Kept in .claude/ledger/ledger.json; brought up %s." % rule.get("moment", "at its moment"))
    if old_rule:
        old_where = render.location(project, dict(old_rule, status="active"))
        if old_where:
            msg.append("Removed from %s: %s" % (old_where, render.rule_line(old_rule)))
    _print("\n".join(msg))
    return 0


_MARKER = re.compile(r"^(\s*(?:[-*+]|\d+[.)])\s+)")


def _add_replacing_line(project, a):
    """Rewrite one line of the person's CLAUDE.md in place, keeping the old line in
    ledger.json. The rule then lives in that line only (site: inline)."""
    md = render.claude_md_path(project)
    rel = os.path.relpath(md, project)
    allowed = {n: line for _f, n, line in match.person_lines(project)}
    n = a.replaces_line
    if n not in allowed:
        _print("ledger: %s line %d is not one of the person's instruction lines (blank, heading, "
               "Ledger's block or out of range). Nothing changed." % (rel, n))
        return 2
    try:
        text, eol = store.read_doc(md)
    except store.NotText:
        _print("ledger: %s is not UTF-8, so Ledger does not rewrite it. Nothing changed." % rel)
        return 2
    lines = (text or "").split("\n")
    old = lines[n - 1]
    m = _MARKER.match(old)
    marker = m.group(1) if m else ""
    now = store.now_iso()
    fields = {"text": a.text.strip(), "why": (a.why or "").strip(), "who": store.author(project, a.who),
              "when": now, "until": parse_until(a.until, project)}
    red = redact.Redactor(project)
    new_line = red.text(render.rule_line(dict(fields, id=""), marker=marker or "", with_id=False))
    enforce = _enforce(project, a, fields["text"], fields["until"])
    rule = store.add_rule(project, dict(fields, kind=a.kind, scope=a.scope or [], refs=a.refs or [],
                                        enforce=enforce, site="inline",
                                        replaced_lines=[{"file": rel, "line": n, "text": old, "when": now}],
                                        source={"file": rel, "line": n, "text": new_line}))
    lines[n - 1] = new_line
    store.write_doc(md, "\n".join(lines), eol)
    store.mark_handled(project)
    _print("Saved %s and rewrote %s line %d in place.\n  was: %s\n  now: %s" % (rule["id"], rel, n, old.strip(), new_line.strip()))
    return 0


def cmd_skip(project, a):
    store.mark_handled(project)
    _print("Noted: not a rule (%s)." % (a.why or "no reason given"))
    return 0


def _describe(r):
    bits = [r["id"], r.get("status", "active")]
    if r.get("capture") == "auto":
        bits.append("auto, not refined")
    line = "%s [%s] %s" % (bits[0], ", ".join(bits[1:]), r.get("text", ""))
    if r.get("why"):
        line += " | why: " + r["why"]
    line += " | %s, %s" % (r.get("who", ""), store.short_date(r.get("when")))
    if r.get("scope"):
        line += " | scope: " + ", ".join(r["scope"])
    u = render.until_text(r.get("until"))
    if u:
        line += " | until: " + u
    return line


def cmd_list(project, a):
    data = store.load_ledger(project)
    rules = data["rules"] if a.all else store.active_rules(project, data)
    if not rules:
        _print("No rules recorded yet.")
    for r in rules:
        _print(_describe(r))
    return 0


def cmd_show(project, a):
    from . import report
    _print(report.show(project, show_all=a.all, rule_id=a.id))
    return 0


def cmd_learn(project, a):
    from . import learn
    rule = learn.save_lesson(project, a.failed.strip(), a.works.strip(),
                             (a.why or "`%s` failed here" % a.failed).strip(), capture="manual", who=a.who)
    store.mark_handled(project)
    _print("Saved lesson %s: %s. `%s` is blocked from now on, with `%s` suggested instead."
           % (rule["id"], rule["text"], a.failed, a.works))
    return 0


def cmd_check(project, a):
    report = checks.run(project)
    if not (report["retired"] or report["stale_rules"] or report["drift"]):
        _print("All rules and instructions check out.")
    for r in report["retired"]:
        _print("Retired %s: %s (%s)" % (r["id"], r["text"], r["status_reason"]))
    for r in report["stale_rules"]:
        _print("Stale %s: %s (%s)" % (r["id"], r["text"], r["stale_reason"]))
    for d in report["drift"]:
        _print("Stale line %s:%d: %s" % (d["file"], d["line"], d["why"]))
    return 0


def cmd_render(project, a):
    changed = render.render(project)
    _print("Changed: " + ", ".join(changed) if changed else "Up to date.")
    return 0


FORGET_WINDOW_SECONDS = 30 * 60


def _forget_requested(project):
    import datetime
    asked = store.load_state(project).get("forget_requested")
    if not asked:
        return False
    try:
        t = datetime.datetime.strptime(asked, "%Y-%m-%dT%H:%M:%S.%fZ")
    except ValueError:
        return False
    now = datetime.datetime.strptime(store.now_iso(), "%Y-%m-%dT%H:%M:%S.%fZ")
    return (now - t).total_seconds() <= FORGET_WINDOW_SECONDS


def cmd_violation(project, a):
    from . import enforce
    r = store.get_rule(project, a.id)
    if not r or r.get("status") != "active":
        _print("ledger: no active rule %s." % a.id)
        return 2
    n = enforce.count_violation(project, a.id)
    store.mark_handled(project)
    tail = " Ledger blocks it from now on." if (r.get("enforce") and n >= 2) else ""
    _print("Counted: rule %s has been broken %d time%s.%s" % (a.id, n, "" if n == 1 else "s", tail))
    return 0


def cmd_forget(project, a):
    if not _forget_requested(project):
        _print("ledger: not forgotten. Only the user can retire a rule; ask them first.")
        return 4
    with store.locked(project):
        data = store.load_ledger(project)
        r = store.get_rule(project, a.id, data)
        if not r:
            _print("ledger: no rule %s." % a.id)
            return 2
        r["status"] = "retired"
        r["status_reason"] = "forgotten at the user's request" + (": " + a.why if a.why else "")
        r.setdefault("history", []).append({"when": store.now_iso(), "change": "retired", "why": r["status_reason"]})
        store.save_ledger(project, data)
    render.render(project)
    store.mark_handled(project)
    _print("Retired %s." % a.id)
    return 0


def build_parser():
    p = argparse.ArgumentParser(prog="ledger", description="Ledger: the project's memory of agreed rules.")
    sub = p.add_subparsers(dest="cmd")

    add = sub.add_parser("add", help="record a rule, decision or convention the user stated")
    add.add_argument("--text", required=True, help="the rule, one short sentence")
    add.add_argument("--why", help="the reason the user gave")
    add.add_argument("--who", help="who decided it, if the user named someone (default: git user)")
    add.add_argument("--scope", action="append", help="glob of paths it applies to (repeatable)")
    add.add_argument("--until", help="end condition: branch_merged:NAME, path_exists:P, path_missing:P, date:YYYY-MM-DD, or free text")
    add.add_argument("--when", help="the task or moment it applies to, e.g. \"migrating\" or \"before releasing\" "
                                    "(brought up only then, not loaded everywhere)")
    add.add_argument("--refs", action="append", help="path or command the rule depends on (repeatable)")
    add.add_argument("--edit-glob", help="block edits to these paths when the rule is broken again")
    add.add_argument("--bash-regex", help="block commands matching this regex when the rule is broken again")
    add.add_argument("--instead", help="what to do instead, shown when an action is blocked")
    add.add_argument("--kind", default="decision", choices=["decision", "convention", "lesson"])
    g = add.add_mutually_exclusive_group()
    g.add_argument("--replaces", metavar="ID", help="this rule updates rule ID")
    g.add_argument("--new", action="store_true", help="save even though similar rules exist")
    g.add_argument("--replaces-line", type=int, metavar="N",
                   help="rewrite line N of CLAUDE.md in place with this rule (the old line is kept in ledger.json)")

    le = sub.add_parser("learn", help="record how the project really does something, after a command failed")
    le.add_argument("--failed", required=True, help="the command that failed")
    le.add_argument("--works", required=True, help="the command that works here")
    le.add_argument("--why", help="why the first one fails here")
    le.add_argument("--who", help="who said so, if the user named someone")

    skip = sub.add_parser("skip", help="the user's words were not a rule: mark this turn handled")
    skip.add_argument("--why", help="one line on why it is not a rule")

    ls = sub.add_parser("list", help="show active rules")
    ls.add_argument("--all", action="store_true", help="include retired and superseded rules")
    sub.add_parser("status", help="same as list")
    sh = sub.add_parser("show", help="read-only report for the person: every active rule with why, who, when, "
                                     "where it applies, how it is guarded (the /ledger command)")
    sh.add_argument("id", nargs="?", help="one rule, with its full history")
    sh.add_argument("--all", action="store_true", help="every retired rule too, and full histories")
    sub.add_parser("render", help="rewrite CLAUDE.md's block and rules files from ledger.json")
    sub.add_parser("check", help="retire rules whose end condition is met; report stale rules and lines")

    vi = sub.add_parser("violation", help="the user pointed out that a rule was broken again")
    vi.add_argument("id")

    fg = sub.add_parser("forget", help="retire a rule (only when the user asks)")
    fg.add_argument("id")
    fg.add_argument("--why")
    return p


def main(argv=None):
    parser = build_parser()
    a = parser.parse_args(argv)
    if not a.cmd:
        parser.print_help()
        return 2
    project = store.find_project_dir()
    redact.set_project(project)
    if a.cmd == "status":
        a.all = False
    handler = {
        "add": cmd_add, "skip": cmd_skip, "list": cmd_list, "status": cmd_list,
        "render": cmd_render, "forget": cmd_forget, "violation": cmd_violation, "check": cmd_check, "learn": cmd_learn, "show": cmd_show,
    }[a.cmd]
    try:
        return handler(project, a)
    except Exception as e:  # never a traceback for Claude to chase
        store.log_error(project, "cli " + a.cmd, e)
        _print("ledger: error: %s" % e)
        return 1


if __name__ == "__main__":
    sys.exit(main())
