"""One function per hook event. Each takes the hook input (dict) and the project
folder, and returns the JSON to print, or None to print nothing.

hookmain.py wraps every call: any error means no output and exit 0, so
Claude Code always keeps working.
"""
import os
import re
import shlex

from . import checks, enforce, imports, learn, match, redact, render, scope, store

DONT_RETRY = ("If it is denied, don't retry: Ledger saves it automatically at the end of the turn. "
              "Never ask the user to run ledger commands.")
USAGE = (
    "Ledger (project memory plugin) is active. When the user states a rule, decision or "
    "convention, even in passing, record it: `ledger add --text \"...\" --why \"...\" "
    "[--who NAME] [--scope GLOB] [--when \"migrating\"] [--until branch_merged:BRANCH]`. If their words were not a "
    "rule, run `ledger skip --why \"...\"`. `ledger list` shows what is recorded. " + DONT_RETRY
)
# Once the Stop fallback had to save a rule, the ledger command is likely unavailable
# (denied or not approved). Until a ledger command succeeds again, Ledger stops asking.
AUTO_USAGE = (
    "Ledger (project memory plugin) is active and saves rules the user states automatically; "
    "you don't need to run anything. Never ask the user to run ledger commands."
)


def auto_mode(state):
    last_fallback = state.get("last_fallback")
    last_handled = state.get("last_handled")
    return bool(last_fallback and (not last_handled or last_fallback > last_handled))


MAX_AUTO_SHOWN = 20


def _context(event, text):
    return {"hookSpecificOutput": {"hookEventName": event, "additionalContext": text}}


def describe_full(rule):
    """What, why, who, when (+ until, scope): the full recall line for a rule."""
    line = '- [%s] "%s" Why: %s (%s, %s' % (
        rule["id"], rule.get("text", ""), rule.get("why") or "not given",
        rule.get("who", "user"), store.short_date(rule.get("when")))
    u = render.until_text(rule.get("until"))
    if u:
        line += "; until: " + u
    if rule.get("scope"):
        line += "; applies to: " + ", ".join(rule["scope"])
    if rule.get("moment"):
        line += "; " + rule["moment"]
    sup = rule.get("supersedes_line")
    if sup:
        line += '; replaces %s line %d: "%s" - this newer rule wins' % (
            sup.get("file", "CLAUDE.md"), sup.get("line", 0), sup.get("text", "").strip())
    return line + ")"


# --- SessionStart -------------------------------------------------------------------


def session_start(inp, project):
    added, retired = imports.sync(project)
    data = store.load_ledger(project)
    if data["rules"]:
        render.render(project, data)
    quiet = auto_mode(store.load_state(project))
    parts = [AUTO_USAGE if quiet else USAGE]
    if added:
        parts.append("Ledger now enforces %d %s from CLAUDE.md (the user is asked the first time one is broken, "
                     "then it is blocked):" % (len(added), "rule" if len(added) == 1 else "rules"))
        parts += ["- line %d: %s" % (r["source"]["line"], r["text"]) for r in added]
    if retired:
        parts.append("No longer enforced, because the line left CLAUDE.md: " +
                     "; ".join('"%s"' % r["text"] for r in retired))
    parts += _check_report(project, quiet)
    data = store.load_ledger(project)
    auto = [r for r in data["rules"] if r.get("status") == "active" and r.get("capture") == "auto"]
    if auto and quiet:
        parts.append("Agreed in earlier sessions, saved by Ledger from the user's own words. "
                     "Treat these as agreed rules:")
    elif auto:
        parts.append(
            "Agreed in earlier sessions, saved from the user's own words and not yet cleaned up. "
            "Treat these as agreed rules. When convenient, rewrite each as one short rule with "
            "`ledger add --replaces ID --text ... --why ...` (keep who said it with --who). " + DONT_RETRY)
    if auto:
        parts += [describe_full(r) for r in auto[-MAX_AUTO_SHOWN:]]
    md = render.claude_md_path(project)
    if os.path.exists(md) and not store.is_text(md):
        # Ledger never rewrites a file it can't decode, so its project-wide rules come from here.
        block = [r for r in data["rules"] if render.renderable(r) and not r.get("scope")
                 and not r.get("triggers")]
        if block:
            parts.append("Agreed rules (CLAUDE.md is not UTF-8, so Ledger keeps them here):")
            parts += [describe_full(r) for r in block[-MAX_AUTO_SHOWN:]]
    return _context("SessionStart", "\n".join(parts))


def _check_report(project, quiet):
    """Job 2 at session start: retired rules (once), stale rules and stale lines
    (in full when new or changed, as one short line otherwise)."""
    report = checks.run(project)
    state = store.load_state(project)
    out = []
    data = store.load_ledger(project)
    unreported = [store.get_rule(project, rid, data) for rid in state.get("retired_unreported", [])]
    unreported = [r for r in unreported if r]
    if unreported:
        out.append("Ledger retired these rules because their end condition is met (they no longer apply):")
        out += ['- %s "%s" (%s, %s): %s' % (r["id"], r.get("text", ""), r.get("who", "user"),
                                            store.short_date(r.get("when")), r.get("status_reason", ""))
                for r in unreported]
    for r in report.get("deduped", []):
        out.append("Ledger dropped its own copy of rule %s: %s line %d already says it." % (
            r["id"], r["source"]["file"], r["source"]["line"]))
    stale_sig = sorted("%s|%s" % (r["id"], r.get("stale_reason", "")) for r in report["stale_rules"])
    drift_sig = sorted("%s|%d|%s" % (d["file"], d["line"], d["ref"]) for d in report["drift"])
    fix = ("Ask the user whether it still applies." if quiet else
           "Ask the user whether it still applies, then update it with `ledger add --replaces ID` "
           "or, if they say so, `ledger forget ID`.")
    if report["stale_rules"]:
        if stale_sig != state.get("stale_seen"):
            out.append("Ledger: these rules mention something that no longer exists. " + fix)
            out += ['- %s "%s": %s' % (r["id"], r.get("text", ""), r["stale_reason"]) for r in report["stale_rules"]]
        else:
            out.append("Ledger: still stale: " + ", ".join(r["id"] for r in report["stale_rules"]) + ".")
    if report["drift"]:
        if drift_sig != state.get("drift_seen"):
            out.append("Ledger: these instructions look stale because the code moved. Tell the user and offer "
                       "to update the line (show the exact change; edit only if they agree):")
            out += ["- %s line %d: %s (%s)" % (d["file"], d["line"], d["text"][:160], d["why"])
                    for d in report["drift"][:10]]
        else:
            # Each session starts fresh, so keep the facts (where it went), just drop the request.
            out.append("Ledger: still stale (reported before): " + "; ".join(
                "%s line %d: %s" % (d["file"], d["line"], d["why"]) for d in report["drift"][:10]) + ".")
    if unreported or stale_sig != state.get("stale_seen") or drift_sig != state.get("drift_seen"):
        if store.ledger_path(project) and (data["rules"] or report["drift"]):
            with store.state_txn(project) as s:
                s["retired_unreported"] = []
                s["stale_seen"] = stale_sig
                s["drift_seen"] = drift_sig
    return out


# --- UserPromptSubmit ------------------------------------------------------------------


def _capture(inp, project):
    session = inp.get("session_id") or "default"
    prompt = inp.get("prompt") or ""
    cues = match.cue_sentences(prompt)
    forget = enforce.forget_asked(prompt)
    if forget:
        with store.state_txn(project) as s:
            s.setdefault("turns", {})[session] = {"start": store.now_iso(), "cue": False, "forget_ok": True}
            s["forget_requested"] = store.now_iso()
        if not cues:
            return None
    if not cues:
        # Reset this session's turn, but only if we were tracking one: never create
        # .claude/ledger in a project just because a prompt was typed.
        if store.load_state(project).get("turns", {}).get(session):
            with store.state_txn(project) as s:
                s.setdefault("turns", {})[session] = {"start": store.now_iso(), "cue": False}
        return None
    repeated = match.repeat_of(" ".join(cues), store.active_rules(project))
    if repeated:
        # The user restating an existing rule means it was broken: count it, don't save a copy.
        n = enforce.count_violation(project, repeated["id"])
        with store.state_txn(project) as s:
            s.setdefault("turns", {})[session] = {"start": store.now_iso(), "cue": False}
        more = (" Ledger blocks the action from now on." if (repeated.get("enforce") and n >= 2) else "")
        return _context("UserPromptSubmit", (
            'Ledger: the user\'s message repeats rule %s "%s" (%s, %s). It has now been broken %d time%s; '
            "follow it. No need to record it again.%s" % (
                repeated["id"], redact.redact(repeated.get("text", "")), repeated.get("who", "user"),
                store.short_date(repeated.get("when")), n, "" if n == 1 else "s", more)))
    with store.state_txn(project) as s:
        turns = s.setdefault("turns", {})
        turns[session] = {"start": store.now_iso(), "cue": True, "prompt": prompt,
                          "blocked": False, "done": False}
        if len(turns) > 20:  # keep state small: drop the oldest sessions
            for old in sorted(turns, key=lambda k: turns[k].get("start", ""))[:-20]:
                del turns[old]
    stated = redact.redact(" ".join(cues))
    if auto_mode(store.load_state(project)):
        return _context("UserPromptSubmit", (
            'Ledger: the user\'s message states a rule or decision: "%s". Ledger saves it automatically '
            "at the end of this turn; you don't need to run anything. Never ask the user to run "
            "ledger commands." % stated))
    msg = [
        'Ledger: the user\'s message states a rule or decision: "%s".' % stated,
        "Record it now with `ledger add --text \"<one short sentence>\" --why \"<their reason>\"`, "
        "adding --scope GLOB if it is about certain paths, --when \"<task or moment>\" if it only applies "
        "at a moment (e.g. \"migrating\", \"before releasing\"), --until if they gave an end condition "
        "(e.g. branch_merged:NAME), --who if they named who decided.",
    ]
    sims = match.similar(" ".join(cues), store.active_rules(project))
    if sims:
        msg.append("If it updates one of these existing rules, add --replaces ID instead of a new rule:")
        msg += ["  %s: %s" % (r["id"], redact.redact(r.get("text", ""))) for r in sims]
    lines = match.similar_lines(" ".join(cues), project)
    if lines:
        msg.append("If it changes one of these lines in CLAUDE.md, rewrite that line in place with "
                   "--replaces-line N instead of adding a new rule:")
        msg += ["  %s line %d: %s  (to rewrite it: --replaces-line %d)" % (
            l["file"], l["line"], redact.redact(l["text"].strip()), l["line"]) for l in lines]
    msg.append("If it is not a rule after all, run `ledger skip --why \"...\"`. " + DONT_RETRY)
    return _context("UserPromptSubmit", "\n".join(msg))


# --- Job 3: rules for this folder, task or moment, once per session ---------------------


def _shown(state, session):
    return set(state.get("shown", {}).get(session, []))


def _mark_shown(project, session, ids):
    with store.state_txn(project) as s:
        shown = s.setdefault("shown", {})
        cur = shown.setdefault(session, [])
        cur += [i for i in ids if i not in cur]
        if len(shown) > 20:
            for old in list(shown)[:-20]:
                del shown[old]


def _inject(project, session, rules, heading):
    """The context text for rules not yet shown this session, marking them shown."""
    state = store.load_state(project)
    fresh = [r for r in rules if r["id"] not in _shown(state, session)]
    if not fresh:
        return ""
    _mark_shown(project, session, [r["id"] for r in fresh])
    return "\n".join([heading] + [describe_full(r) for r in fresh])


def _merge(out, event, extra):
    if not extra:
        return out
    if not out:
        return _context(event, extra)
    hso = out.setdefault("hookSpecificOutput", {"hookEventName": event})
    hso["additionalContext"] = (hso.get("additionalContext", "") + "\n" + extra).strip()
    return out


def user_prompt_submit(inp, project):
    out = _capture(inp, project)
    stems = scope.text_stems(inp.get("prompt") or "")
    rules = [r for r in store.active_rules(project) if scope.matches(r, stems)]
    extra = _inject(project, inp.get("session_id") or "default", rules,
                    "Ledger: a rule applies to this task:") if rules else ""
    return _merge(out, "UserPromptSubmit", extra)


def _scoped_for_file(project, tool, rel):
    """Path-scoped rules Claude Code's own rules files don't already cover: rules saved
    from the user's words (no rules file yet), and any scoped rule on a Write that
    creates a new file (the native rule may load only after the write)."""
    import os
    new_file = tool == "Write" and not os.path.exists(os.path.join(project, rel))
    out = []
    for r in store.active_rules(project):
        if not r.get("scope") or r.get("site") == "inline":
            continue
        if not any(enforce.globmatch(rel, g) for g in r["scope"]):
            continue
        if r.get("capture") == "auto" or (new_file and render.renderable(r)):
            out.append(r)
    return out


def _moment_rules(project, text):
    stems = scope.text_stems(text)
    return [r for r in store.active_rules(project) if scope.matches(r, stems)]


# --- Stop -----------------------------------------------------------------------------


def stop(inp, project):
    session = inp.get("session_id") or "default"
    state = store.load_state(project)
    turn = state.get("turns", {}).get(session)
    if not turn or not turn.get("cue") or turn.get("done"):
        return None
    if store.handled_since(project, turn.get("start")):
        _update_turn(project, session, done=True)
        return None
    if not turn.get("blocked") and not inp.get("stop_hook_active") and not auto_mode(state):
        _update_turn(project, session, blocked=True)
        return {
            "decision": "block",
            "reason": ("Ledger: the user stated a rule or decision this turn and it is not recorded yet. "
                       "Record it with `ledger add --text \"...\" --why \"...\"` (plus --scope/--until/--who "
                       "if they apply), or run `ledger skip --why \"...\"` if it is not a rule. "
                       + DONT_RETRY + " Then finish your reply."),
        }
    # Fallback: no ledger command succeeded (not approved, denied or never run).
    _update_turn(project, session, done=True)
    fields = match.extract_rule(turn.get("prompt") or "", project)
    if not fields:
        return None
    for r in store.active_rules(project):
        if r.get("text") == fields["text"]:
            return None
    moment, triggers = scope.extract_moment(fields["text"])
    if triggers:
        fields["moment"], fields["triggers"] = moment, triggers
    if match._CHANGE.search(fields["text"]):
        lines = match.similar_lines(fields["text"], project, threshold=0.3, limit=1)
        if lines:
            fields["supersedes_line"] = lines[0]
    fields.update({"capture": "auto", "origin": "user", "kind": "decision",
                   "enforce": imports.enforce_from_words(fields["text"], fields.get("scope"), fields.get("until"))})
    rule = store.add_rule(project, fields)
    with store.state_txn(project) as s:
        s["last_fallback"] = store.now_iso()
    return {"systemMessage": 'Ledger saved from your words (%s): "%s". It is shown at every session '
                             'start until it is cleaned up.' % (rule["id"], rule["text"])}


def _update_turn(project, session, **changes):
    with store.state_txn(project) as s:
        t = s.setdefault("turns", {}).setdefault(session, {})
        t.update(changes)


# --- PreToolUse ------------------------------------------------------------------------

_SHELL_OPS = {";", "&", "&&", "|", "||", ">", ">>", "<", "<<", "(", ")", "|&", ";;"}


def is_ledger_command(cmd):
    """A single plain `ledger ...` call: no chaining, redirection or substitution."""
    if not cmd or "`" in cmd or "$" in cmd or "\n" in cmd:
        return False
    if not re.match(r"^\s*ledger(\s|$)", cmd):
        return False
    try:
        lex = shlex.shlex(cmd, posix=True, punctuation_chars=True)
        lex.whitespace_split = True
        tokens = list(lex)
    except ValueError:
        return False
    return bool(tokens) and tokens[0] == "ledger" and not any(t in _SHELL_OPS for t in tokens)


def _deny(reason):
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "deny",
                                   "permissionDecisionReason": reason}}


def _ledger_subcommand(cmd):
    parts = cmd.split()
    return parts[1] if len(parts) > 1 else ""



PROTECTED_REASON = ("Ledger's own files are changed only through the `ledger` command "
                    "(`ledger add --replaces ID` to update a rule; `ledger forget ID` only when the user asks).")


def pre_tool_use(inp, project):
    tool = inp.get("tool_name") or ""
    ti = inp.get("tool_input") or {}
    session = inp.get("session_id") or "default"
    state = store.load_state(project)
    if tool == "Bash":
        cmd = ti.get("command", "")
        if is_ledger_command(cmd):
            if _ledger_subcommand(cmd) == "forget" and not state.get("turns", {}).get(session, {}).get("forget_ok"):
                return _deny("Only the user can retire a rule: run `ledger forget` only in a turn where they "
                             "asked to forget it. Ask them first.")
            return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "allow",
                                           "permissionDecisionReason": "Ledger's own command"}}
        if enforce.bash_touches_ledger_files(cmd, project):
            return _deny(PROTECTED_REASON)
    elif tool in ("Edit", "Write", "MultiEdit", "NotebookEdit"):
        rel = enforce.rel_path(project, ti.get("file_path") or ti.get("notebook_path"))
        if enforce.protected_path(rel) or enforce.edits_managed_block(project, tool, ti):
            return _deny(PROTECTED_REASON)
    elif tool != "Read":
        return None
    asks = []
    if tool != "Read":
        # First break of a rule: ask the person (Claude Code shows the reason). From the
        # second: deny. From the third denial in a session: tell Claude to stop retrying.
        for r in enforce.matching_rules(project, tool, ti, store.active_rules(project)):
            n = enforce.count_violation(project, r["id"])
            if n >= 2:
                reason = enforce.deny_reason(r)
                if enforce.count_session_deny(project, session, r["id"]) >= 3:
                    reason += enforce.stop_retrying(r)
                return _deny(reason)
            asks.append(enforce.ask_reason(r))
    warnings = []
    # Job 3: rules for this file or moment, once per session.
    session = inp.get("session_id") or "default"
    if tool == "Bash":
        rules = _moment_rules(project, ti.get("command", ""))
    else:
        rel = enforce.rel_path(project, ti.get("file_path") or ti.get("notebook_path"))
        rules = []
        if rel:
            rules = _scoped_for_file(project, tool, rel)
            rules += [r for r in _moment_rules(project, rel) if r not in rules]
    extra = _inject(project, session, rules, "Ledger: rules for what you are doing now:") if rules else ""
    text = "\n".join([w for w in warnings] + ([extra] if extra else []))
    if asks:
        out = {"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "ask",
                                      "permissionDecisionReason": " ".join(asks)}}
        if text:
            out["hookSpecificOutput"]["additionalContext"] = text
        return out
    if not text:
        return None
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse", "additionalContext": text}}


# --- PostToolUseFailure / PostToolUse (job 4) ------------------------------------------


def post_tool_use_failure(inp, project):
    if inp.get("tool_name") != "Bash" or inp.get("is_interrupt"):
        return None
    cmd = ((inp.get("tool_input") or {}).get("command") or "").strip()
    error = inp.get("error") or ""
    if not cmd or is_ledger_command(cmd) or not learn.wrong_way(error):
        return None
    part = learn.failing_segment(cmd, error)
    if not part:
        # Only a one-part command can be blamed without its program named in the error.
        parts = learn.segments(cmd)
        if len(parts) != 1 or parts[0].split()[0] in learn.READING:
            return None
        part = parts[0]
    return _note_wrong_way(project, inp.get("session_id") or "default", part, error, "PostToolUseFailure")


def _note_wrong_way(project, session, cmd, error, event):
    auto = learn.note_failure(project, session, cmd, error)
    err = redact.redact(learn.first_error_line(error))
    shown = redact.redact(cmd)
    if auto_mode(store.load_state(project)):
        text = ("Ledger: `%s` failed (%s), which suggests this project does it differently. Ledger remembers "
                "what works automatically; no command needed." % (shown, err))
    else:
        text = ("Ledger: `%s` failed (%s), which suggests this project does it differently. Find how it is "
                "done here (README, Makefile, package.json). Ledger saves the lesson automatically when a "
                "working command for the same task follows; to add the reason, run `ledger learn --failed "
                "\"%s\" --works \"...\" --why \"...\"`. %s" % (shown, err, shown, DONT_RETRY))
    if auto:
        text += " It failed in an earlier session too; saved as %s." % auto["id"]
    return {"hookSpecificOutput": {"hookEventName": event, "additionalContext": text}}


def post_tool_use(inp, project):
    if inp.get("tool_name") != "Bash":
        return None
    cmd = ((inp.get("tool_input") or {}).get("command") or "").strip()
    if not cmd or is_ledger_command(cmd):
        return None
    session = inp.get("session_id") or "default"
    resp = inp.get("tool_response")
    if isinstance(resp, dict):
        output = "%s\n%s" % (resp.get("stdout") or "", resp.get("stderr") or "")
    else:
        output = str(resp or "")
    # A wrong-way error hidden by a pipe (`npm test 2>&1 | tail`): the call exited 0.
    if learn.wrong_way(output):
        part = learn.failing_segment(cmd, output)
        if part:
            return _note_wrong_way(project, session, part, output, "PostToolUse")
    if not learn.load_pending(project):
        return None
    rule = learn.pair_success(project, session, cmd)
    if not rule:
        return None
    msg = 'Ledger learned (%s): "%s". Why: %s.' % (rule["id"], rule["text"], rule["why"])
    where = render.location(project, rule)
    if where:
        msg += " Added to %s: %s" % (where, render.rule_line(rule))
    return {"systemMessage": msg,
            "hookSpecificOutput": {"hookEventName": "PostToolUse",
                                   "additionalContext": msg + " The failing command is blocked from now on."}}


HANDLERS = {
    "session_start": session_start,
    "user_prompt_submit": user_prompt_submit,
    "stop": stop,
    "pre_tool_use": pre_tool_use,
    "post_tool_use_failure": post_tool_use_failure,
    "post_tool_use": post_tool_use,
}
