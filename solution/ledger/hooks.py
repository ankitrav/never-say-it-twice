"""One function per hook event. Each takes the hook input (dict) and the project
folder, and returns the JSON to print, or None to print nothing.

hookmain.py wraps every call: any error means no output and exit 0, so
Claude Code always keeps working.
"""
import re
import shlex

from . import match, redact, render, store

DONT_RETRY = ("If it is denied, don't retry: Ledger saves it automatically at the end of the turn. "
              "Never ask the user to run ledger commands.")
USAGE = (
    "Ledger (project memory plugin) is active. When the user states a rule, decision or "
    "convention, even in passing, record it: `ledger add --text \"...\" --why \"...\" "
    "[--who NAME] [--scope GLOB] [--until branch_merged:BRANCH]`. If their words were not a "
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
    return line + ")"


# --- SessionStart -------------------------------------------------------------------


def session_start(inp, project):
    data = store.load_ledger(project)
    if data["rules"]:
        render.render(project, data)
    quiet = auto_mode(store.load_state(project))
    parts = [AUTO_USAGE if quiet else USAGE]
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
    return _context("SessionStart", "\n".join(parts))


# --- UserPromptSubmit ------------------------------------------------------------------


def user_prompt_submit(inp, project):
    session = inp.get("session_id") or "default"
    prompt = inp.get("prompt") or ""
    cues = match.cue_sentences(prompt)
    if not cues:
        # Reset this session's turn, but only if we were tracking one: never create
        # .claude/ledger in a project just because a prompt was typed.
        if store.load_state(project).get("turns", {}).get(session):
            with store.state_txn(project) as s:
                s.setdefault("turns", {})[session] = {"start": store.now_iso(), "cue": False}
        return None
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
        "adding --scope GLOB if it is about certain paths, --until if they gave an end condition "
        "(e.g. branch_merged:NAME), --who if they named who decided.",
    ]
    sims = match.similar(" ".join(cues), store.active_rules(project))
    if sims:
        msg.append("If it updates one of these existing rules, add --replaces ID instead of a new rule:")
        msg += ["  %s: %s" % (r["id"], redact.redact(r.get("text", ""))) for r in sims]
    msg.append("If it is not a rule after all, run `ledger skip --why \"...\"`. " + DONT_RETRY)
    return _context("UserPromptSubmit", "\n".join(msg))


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
    fields.update({"capture": "auto", "origin": "user", "kind": "decision"})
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


def pre_tool_use(inp, project):
    if inp.get("tool_name") != "Bash":
        return None
    cmd = (inp.get("tool_input") or {}).get("command", "")
    if is_ledger_command(cmd):
        return {"hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "allow",
            "permissionDecisionReason": "Ledger's own command",
        }}
    return None


HANDLERS = {
    "session_start": session_start,
    "user_prompt_submit": user_prompt_submit,
    "stop": stop,
    "pre_tool_use": pre_tool_use,
}
