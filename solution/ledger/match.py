"""Deterministic text matching: decision cues, rule extraction for the Stop
fallback, and similarity between rules. No model calls.

Cue patterns are deliberately strong: bare "no", "actually", "stop", "always" or
"because" never fire on their own.
"""
import os
import re
import subprocess

_FLAGS = re.IGNORECASE

CUES = [re.compile(p, _FLAGS) for p in [
    r"\bfrom now on\b",
    r"\bgoing forward\b",
    r"\bin (?:the )?future\b",
    r"\bremember (?:that|to)\b",
    r"\b(?:don't|dont|do not|never)\s+(?:ever\s+)?(?:use|run|edit|touch|change|modify|commit|push|add|"
    r"call|import|delete|remove|deploy|install|merge|rename|move|upgrade|bump)\b",
    r"\balways\s+(?:use|run|ask|check|add|write|test|call|keep|put|commit)\b",
    r"\buntil\b.*\b(?:merged|done|released|shipped|finished|over|lands|landed)\b",
    r"\buntil\s+\d{4}-\d{2}-\d{2}\b",
    r"\bwe(?:'ve)?\s+(?:decided|agreed|chose)\b",
    r"\b(?:let's|lets|we'll|we will)\s+(?:use|stick with|go with|keep)\b",
    r"\bleave\b.{1,60}?\balone\b",
    r"\buse\s+\S+\s+instead\b",
    r"\binstead of\s+\S+,?\s+use\b",
    r"\bstop\s+(?:using|doing|running|adding|calling|editing)\b",
    r"\bthe reason (?:is|was)\b",
    r"\bthat's why we\b",
]]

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


def is_cue(sentence):
    return any(p.search(sentence) for p in CUES)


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


def extract_until(text, project):
    m = _UNTIL_DATE.search(text)
    if m:
        return {"type": "date", "value": m.group(1)}
    m = _UNTIL.search(text)
    if not m:
        return None
    branch = find_branch(project, m.group(2)) if m.group(3).lower() in ("merged", "lands", "landed") else None
    if branch:
        return {"type": "branch_merged", "value": branch}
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


def extract_rule(prompt, project):
    """Fields for a rule saved from the user's own words, or None if no cue.

    Used by the Stop hook when no `ledger` command succeeded in the turn.
    """
    all_s = sentences(prompt)
    idx = [i for i, s in enumerate(all_s) if is_cue(s)]
    if not idx:
        return None
    text = " ".join(all_s[i] for i in idx)
    why = ""
    m = _WHY_IN.search(text)
    if m:
        why = (m.group(1) + m.group(2)).strip(" ,.;")
    else:
        nxt = idx[-1] + 1
        if nxt < len(all_s) and not is_cue(all_s[nxt]) and _WHY_NEXT.search(all_s[nxt]):
            why = all_s[nxt]
    return {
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
    return {w for w in re.findall(r"[a-z0-9][a-z0-9._\-/]*", _norm(text).lower())
            if len(w) >= 3 and w not in _STOP}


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
