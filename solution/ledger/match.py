"""Deterministic text matching: decision cues, rule extraction for the Stop
fallback, and similarity between rules. No model calls.

Cue patterns are deliberately strong: bare "no", "actually", "stop", "always" or
"because" never fire on their own.
"""
import os
import re
import subprocess

from . import gitinfo, store

_FLAGS = re.IGNORECASE

CUES = [re.compile(p, _FLAGS) for p in [
    r"\bfrom now on\b",
    r"\bgoing forward\b",
    r"\bin (?:the )?future\b",
    r"\bremember (?:that|to)\b",
    # "don't run it" / "don't touch anything" are about this reply, not a rule.
    r"\b(?:don't|dont|do not|never)\s+(?:ever\s+)?(?:use|run|edit|touch|change|modify|commit|push|add|"
    r"call|import|delete|remove|deploy|install|merge|rename|move|upgrade|bump|paste|hardcode|hard-code|"
    r"log|print|store|expose|skip|bypass|disable)\b(?!\s+(?:it|that|this|them|anything|everything|yet|now|me)\b)",
    r"\balways\s+(?:use|run|ask|check|add|write|test|call|keep|put|commit|load|read|validate|pin|tag|"
    r"wrap|format|lint|update|document|back)\b",
    r"\b(?:must|should)\s+(?:always|never)\b",
    r"\b(?:is|are)\s+always\b[^.?!]*\bnever\b(?!\s+mind)",
    r"\buntil\b.*\b(?:merged|done|released|shipped|finished|over|lands|landed|deleted|removed|gone|exists)\b",
    r"\buntil\s+\d{4}-\d{2}-\d{2}\b",
    r"\bwe(?:'ve)?\s+(?:decided|agreed|chose)\b",
    r"\b(?:let's|lets|we'll|we will)\s+(?:use|stick with|go with|keep)\b",
    r"\bleave\b.{1,60}?\balone\b",
    r"\buse\s+\S+\s+instead\b",
    r"\binstead of\s+\S+,?\s+use\b",
    r"\bstop\s+(?:using|doing|running|adding|calling|editing)\b",
    r"\bthe reason (?:is|was)\b",
    r"\bthat's why we\b",
    # Decisions by anyone: "Fred decided we...", "the team agreed to...", "we settled on...".
    # "I decided to look at it first" is about this task, not a rule.
    r"\b(?:decided|agreed|settled)\s+(?:that|we|on)\b",
    r"(?<!\bI )\b(?:decided|agreed)\s+to\b",
    r"\bbeen\s+(?:decided|agreed)\b",
    # "Every new migration must...", "Commits should follow...": a subject (not a pronoun,
    # not "all of these") then a modal. "...should pass now" is an expectation, not a rule.
    r"^\W*(?!(?:it|it's|this|that|there|these|those|i|we|you|he|she|they|which|what|who|"
    r"all of|each of|one of|some of|any of)\b)(?:[\w'./\-]+\s+){1,5}?"
    r"(?:must|should|needs to|need to|has to|have to)\s+(?:not\s+|never\s+|always\s+)?[a-z]+\b(?!.*\b(?:now|after this|after that|once this|once that)\b)",
    # Imperative always/never at the start of a clause: "When releasing, always bump...".
    r"(?:^|[,;:]\s*)(?:please\s+)?(?:always|never)\s+(?!(?:mind|seen|been|had|heard|thought|the|a|an|this|that|my|so|again)\b)[a-z]{3,}",
    r"\b(?:is|are)\s+(?:always|never)\s+[a-z]+ed\b",
    # "We switched to ruff", "we've moved from Jest to Vitest" (not "we moved to the next ticket").
    r"\bwe(?:'ve|\s+have)?\s+(?:now\s+)?(?:switched|moved|migrated)\s+(?:over\s+)?(?:to|from)\s+"
    r"(?!(?:the\s+)?(?:next|other|another|main|master)\b)",
    r"\bwe(?:'re|\s+are)?\s+(?:use|using)\s+\S+(?:\s+\S+)?\s+now\b",
    r"\bwe\s+now\s+(?:use|deploy|build|run|host|store|ship|test|write|release)\b",
    r"\buse\s+[^,.;]{1,40}?,?\s+not\s+[\w`]",
    r"\b(?:our|the)\s+(?:convention|rule|policy|standard|practice)\s+(?:here\s+)?is\s*(?::|(?:to|that|we|never|always|no)\b)",
    r"(?:^|[,;:]\s*)prefer\s+.+?\s+(?:over|to|instead of|rather than)\s+",
]]

# A question is not a rule ("Should we always use pnpm?"), unless it carries durable
# wording ("Can you remember that the staging DB resets nightly?").
_STRONG = re.compile(r"\b(?:from now on|going forward|in (?:the )?future|remember (?:that|to))\b", _FLAGS)

_SENTENCE_SPLIT = re.compile(r"(?<=[.!?])\s+|\n+")
_WHY_IN = re.compile(
    r"\b(because|since|so that|otherwise|it'll|it will|that's why|the reason (?:is|was))\b(.*)$", _FLAGS)
_WHY_NEXT = re.compile(r"\b(because|since|so|otherwise|it'll|it will|that's why|the reason)\b", _FLAGS)
_UNTIL_DATE = re.compile(r"\buntil\s+(\d{4}-\d{2}-\d{2})\b", _FLAGS)
_UNTIL = re.compile(
    r"\buntil\s+((.+?)\s+(?:(?:is|are|gets|get|has been|have been)\s+)?"
    r"(merged|done|released|shipped|finished|over|lands|landed))\b", _FLAGS)
_BACKTICK = re.compile(r"`([^`\n]+)`")
_PATHISH = re.compile(r"(?<![\w@:/.\-])((?:\.{0,2}[\w\-]+/)+[\w.*\-]*)")
_EXT_GLOB = re.compile(r"(?<![\w/*])(\*\.[A-Za-z0-9]+)\b")
_BRANCH_STOP = {"the", "a", "an", "branch", "pr", "our", "this", "that", "new", "its", "their", "my"}


def _norm(text):
    return (text or "").replace("’", "'").replace("‘", "'")


def sentences(text):
    return [s.strip() for s in _SENTENCE_SPLIT.split(_norm(text)) if s.strip()]


# Words that make an instruction durable: with one of these it is a rule even if it
# also reads like a request ("Just so you know, we never push on Fridays").
_DURABLE = re.compile(
    r"\b(?:from now on|going forward|in (?:the )?future|always|never|until|"
    r"we(?:'ve)? (?:decided|agreed|chose)|remember|alone|instead|"
    r"stop (?:using|doing|running|adding|calling|editing)|the reason|that's why|"
    r"let's|lets|we'll|we will)\b", _FLAGS)
# One-off instructions for this reply or this task, not rules:
# "Answer in two sentences and don't edit files", "don't commit anything yet".
_ONE_OFF = re.compile(
    r"^(?:please\s+)?(?:answer|reply|respond|explain|tell me|show me|just|summari[sz]e|list|describe)\b"
    r"|\b(?:for now|this time|right now|yet|in (?:this|your) (?:reply|answer|response|task|session))\b"
    r"|\b(?:don't|dont|do not)\s+(?:\w+\s+)?(?:edit|touch|change|modify|delete|commit|push|run|add|remove)"
    r"\s+(?:any\s+|the\s+)?(?:files?|anything|it|them|that|this|code|yet|now)\b"
    r"(?!\s+(?:in|under|inside|from|at)\b)", _FLAGS)


def is_cue(sentence):
    if sentence.rstrip().endswith("?") and not _STRONG.search(sentence):
        return False
    body = _LEAD_IN.sub("", sentence).strip() or sentence
    if not any(p.search(sentence) or p.search(body) for p in CUES):
        return False
    return not (_ONE_OFF.search(sentence) and not _DURABLE.search(sentence))


_LEAD_IN = re.compile(
    r"^(?:(?:ok(?:ay)?|so|also|oh|and|but|btw|by the way|fyi|heads[- ]up|one more thing|one thing|"
    r"(?:a )?quick note|note|just so you know|before we start|before you start|thanks|thank you|"
    r"alright|actually|hey)\b[\s,:;.!\-\u2013\u2014]*)+", _FLAGS)


def trim_lead_in(sentence):
    """Drop conversational lead-ins ("Quick note before we start:") from saved text."""
    s = _LEAD_IN.sub("", sentence).strip()
    head, colon, tail = s.partition(":")
    if colon and tail.strip() and len(head.split()) <= 8 and not is_cue(head) and is_cue(tail):
        s = tail.strip()
    return s or sentence


def cue_sentences(text):
    """The sentences of a prompt that state a rule or decision (strong cues only)."""
    return [s for s in sentences(text) if is_cue(s)]


# --- Fallback extraction ---------------------------------------------------------


def _branches(project):
    try:
        out = subprocess.run(
            ["git", "for-each-ref", "--format=%(refname:short)", "refs/heads", "refs/remotes"],
            cwd=project, timeout=1, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            universal_newlines=True,
        ).stdout
    except Exception:
        return []
    names = []
    for line in out.splitlines():
        name = line.strip()
        if not name or name.endswith("/HEAD"):
            continue
        if name.startswith("origin/"):
            name = name[len("origin/"):]
        if name not in names:
            names.append(name)
    return names


def find_branch(project, phrase):
    """The branch a phrase like "the auth redesign" names, or None."""
    words = [w for w in re.findall(r"[a-z0-9]+", phrase.lower()) if w not in _BRANCH_STOP]
    if not words:
        return None
    slug = "-".join(words)
    best = None
    for name in _branches(project):
        low = name.lower()
        tokens = set(re.split(r"[-_/.]+", low))
        if low == slug or low.endswith("/" + slug):
            return name
        if set(words) <= tokens and (best is None or len(name) < len(best)):
            best = name
    return best


_UNTIL_GONE = re.compile(r"\buntil\s+`?([\w./\-]+/?)`?\s+(?:is|are|gets|get|has been)\s+(?:deleted|removed|gone)\b", _FLAGS)
_UNTIL_THERE = re.compile(r"\buntil\s+`?([\w./\-]+/?)`?\s+(?:exists|is (?:added|created|in place)|lands)\b", _FLAGS)


def extract_until(text, project):
    m = _UNTIL_DATE.search(text)
    if m:
        return {"type": "date", "value": m.group(1)}
    m = _UNTIL_GONE.search(text)
    if m and ("/" in m.group(1) or "." in m.group(1)):
        return {"type": "path_missing", "value": m.group(1)}
    m = _UNTIL_THERE.search(text)
    if m and ("/" in m.group(1) or "." in m.group(1)):
        return {"type": "path_exists", "value": m.group(1)}
    m = _UNTIL.search(text)
    if not m:
        return None
    branch = find_branch(project, m.group(2)) if m.group(3).lower() in ("merged", "lands", "landed") else None
    if branch:
        until = {"type": "branch_merged", "value": branch}
        until.update(gitinfo.snapshot(project, branch))
        return until
    return {"type": "text", "value": m.group(1).strip()}


def _scope_from(candidate, project):
    c = candidate.strip().rstrip(".,;:)!?")
    if not c or " " in c:
        return None
    if c.startswith("*."):
        return "**/" + c
    full = os.path.join(project, c.rstrip("/"))
    if os.path.isdir(full):
        return c.rstrip("/") + "/**"
    if os.path.isfile(full):
        return c
    if "/" not in c:
        return None
    if c.endswith("/"):
        return c + "**"
    if "." in os.path.basename(c) or "*" in c:
        return c
    if os.path.exists(os.path.join(project, c.split("/")[0])):
        return c + "/**"
    return None


def extract_scope(text, project):
    found = []
    rest = text
    for m in _BACKTICK.finditer(text):
        found.append(m.group(1))
    rest = _BACKTICK.sub(" ", text)
    found += [m.group(1) for m in _PATHISH.finditer(rest)]
    found += [m.group(1) for m in _EXT_GLOB.finditer(rest)]
    scope = []
    for c in found:
        g = _scope_from(c, project)
        if g and g not in scope:
            scope.append(g)
    return scope


_NAME = r"([A-Z][a-z]+(?:\s+[A-Z][a-z]+)?)"
_WHO_PATTERNS = [
    re.compile(r"\b(?i:as|per)\s+" + _NAME + r"(?:\s+(?i:said|says|asked|wants))?\b"),
    re.compile(r"\b" + _NAME + r"\s+(?:decided|said|says|wants|asked|agreed|prefers|insists|told us)\b"),
]
_NOT_NAMES = {"I", "We", "You", "They", "He", "She", "Someone", "Everyone", "Everybody", "The", "Team",
              "It", "This", "That", "As", "Per", "From", "Never", "Always", "Don", "Do", "Please", "Our"}


def extract_who(text):
    """The person the user names as having decided, if any ("Maria decided...", "as Sam said")."""
    for rx in _WHO_PATTERNS:
        for m in rx.finditer(text):
            name = m.group(1)
            if name.split()[0] not in _NOT_NAMES:
                return name
    return None


def extract_rule(prompt, project):
    """Fields for a rule saved from the user's own words, or None if no cue.

    Used by the Stop hook when no `ledger` command succeeded in the turn.
    """
    all_s = sentences(prompt)
    idx = [i for i, s in enumerate(all_s) if is_cue(s)]
    if not idx:
        return None
    text = " ".join(trim_lead_in(all_s[i]) for i in idx)
    why = ""
    m = _WHY_IN.search(text)
    if m:
        why = (m.group(1) + m.group(2)).strip(" ,.;")
    else:
        nxt = idx[-1] + 1
        if nxt < len(all_s) and not is_cue(all_s[nxt]) and _WHY_NEXT.search(all_s[nxt]):
            why = all_s[nxt]
    return {
        "who": extract_who(" ".join(all_s[i] for i in idx)),
        "text": text,
        "why": why,
        "until": extract_until(text, project),
        "scope": extract_scope(text, project),
    }


# --- Similarity ---------------------------------------------------------------------

_STOP = {
    "the", "and", "not", "now", "for", "with", "use", "using", "instead", "of", "we", "our",
    "to", "a", "an", "in", "on", "it", "is", "be", "do", "don't", "dont", "never", "always",
    "this", "that", "from", "here", "there", "please", "should", "must", "all", "any",
}


def _tokens(text):
    words = (w.rstrip(".,;:!?)/") for w in re.findall(r"[a-z0-9][a-z0-9._\-/]*", _norm(text).lower()))
    return {w for w in words if len(w) >= 3 and w not in _STOP}


def similar(text, rules, limit=3, threshold=0.2):
    """Active rules sharing words with text, best first."""
    a = _tokens(text)
    if not a:
        return []
    scored = []
    for r in rules:
        if r.get("status", "active") != "active":
            continue
        b = _tokens(r.get("text", ""))
        inter = a & b
        if not inter:
            continue
        score = len(inter) / float(len(a | b))
        if score >= threshold:
            scored.append((score, r))
    scored.sort(key=lambda x: -x[0])
    return [r for _s, r in scored[:limit]]


_CHANGE = re.compile(r"\b(?:now|instead|any ?more|no longer|switch(?:ed)?|moved|migrated|changed?|actually|from now on|going forward)\b", _FLAGS)


def repeat_of(text, rules, threshold=0.6):
    """The active rule the user is restating, or None. A message that changes a rule
    ("use X instead now") is an update, not a repeat."""
    if _CHANGE.search(_norm(text)):
        return None
    best = similar(text, rules, limit=1, threshold=threshold)
    return best[0] if best else None


def person_lines(project):
    """(file, line number, text) for the person's own lines in CLAUDE.md: outside
    Ledger's block and code fences, not headings, comments or blank lines."""
    from . import render
    path = render.claude_md_path(project)
    rel = os.path.relpath(path, project)
    try:
        text, _ = store.read_doc(path)
    except store.NotText:
        return []  # its lines can't be rewritten safely, so don't point at them
    lines = (text or "").split("\n")
    out, in_block, in_fence = [], False, False
    for n, line in enumerate(lines, 1):
        if render.START in line:
            in_block = True
            continue
        if render.END in line:
            in_block = False
            continue
        if line.lstrip().startswith(("```", "~~~")):
            in_fence = not in_fence
            continue
        t = line.strip()
        if in_block or in_fence or not t or t.startswith(("#", "<!--", "---")):
            continue
        out.append((rel, n, line))
    return out


_TERM = r"`?([\w@./+-]+)`?"
_REPLACED = [  # (regex, group of the new term, group of the old term)
    (re.compile(r"\b(?:use\s+)?" + _TERM + r"\s+(?:instead of|rather than)\s+" + _TERM, re.I), 1, 2),
    (re.compile(_TERM + r",?\s+not\s+" + _TERM + r"\b", re.I), 1, 2),
    (re.compile(r"\b(?:switch(?:ed|ing)?|mov(?:e|ed|ing)|migrat(?:e|ed|ing))\s+from\s+" + _TERM + r"\s+to\s+" + _TERM, re.I), 2, 1),
    (re.compile(r"\bno more\s+" + _TERM + r"\b[^.]*?\b(?:use|using)\s+" + _TERM, re.I), 2, 1),
]
_NOT_TERMS = {"a", "an", "the", "it", "this", "that", "them", "we", "us", "just", "and", "or", "use", "so"}


def replaced_terms(text):
    """(new, old) pairs in "use pnpm instead of npm", "pnpm, not npm", "switch from npm to pnpm"."""
    out = []
    for rx, new_g, old_g in _REPLACED:
        for m in rx.finditer(_norm(text)):
            new, old = m.group(new_g).lower().strip(".,"), m.group(old_g).lower().strip(".,")
            if new != old and new not in _NOT_TERMS and old not in _NOT_TERMS:
                out.append((new, old))
    return out


def _has_word(line, word):
    return re.search(r"(?<![\w@./+-])" + re.escape(word) + r"(?![\w@/+-])", line, re.I) is not None


def similar_lines(text, project, threshold=0.3, limit=3, by_term=True):
    """The person's CLAUDE.md lines that say something close to text, best first. A line
    that names the term being replaced ("npm" in "use pnpm instead of npm") and not the
    new one comes first, however many other words the user used."""
    lines = person_lines(project)
    found = []
    for new, old in (replaced_terms(text) if by_term else []):
        for f, n, line in lines:
            if _has_word(line, old) and not _has_word(line, new) and all(x["line"] != n for x in found):
                found.append({"file": f, "line": n, "text": line})
    pseudo = [{"id": "%s:%d" % (f, n), "text": line, "status": "active", "_file": f, "_line": n}
              for f, n, line in lines]
    for r in similar(text, pseudo, limit=limit, threshold=threshold):
        if all(x["line"] != r["_line"] for x in found):
            found.append({"file": r["_file"], "line": r["_line"], "text": r["text"]})
    return found[:limit]


def says_the_same(a, b):
    """Two lines say the same thing: nearly the same words, the same backticked commands
    and paths, and neither replaces something the other keeps ("make test, not npm test")."""
    if set(_BACKTICK.findall(a)) != set(_BACKTICK.findall(b)):
        return False
    if replaced_terms(a) or replaced_terms(b):
        return False
    ta, tb = _tokens(a), _tokens(b)
    return bool(ta and tb) and len(ta & tb) / float(len(ta | tb)) >= 0.85
