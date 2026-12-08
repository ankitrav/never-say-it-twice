"""Job 3, task and moment scope: a rule can carry a moment ("when migrating this",
"before releasing", "if you touch the payment code"). Its words are reduced to
stems (migrating, migration, migrations -> "migrat") and matched against the
user's prompt, Bash commands and file paths, so the rule comes up at that moment
and nowhere else. Plain code, no model.
"""
import re

_SUFFIXES = ("ments", "ment", "ings", "ing", "ions", "ion", "ed", "es", "s", "e")
STOP = {
    "the", "a", "an", "this", "that", "these", "those", "any", "some", "new", "to", "on", "in", "for",
    "of", "with", "it", "its", "them", "code", "file", "files", "stuff", "things", "something",
    "anything", "project", "repo", "here", "there", "my", "our", "your", "you", "we", "i", "are", "is",
    "be", "up", "out", "all", "and", "or",
}
# Action words too general to be a moment on their own when something more specific is there.
GENERIC = {"writ", "add", "chang", "touch", "edit", "creat", "updat", "fix", "run", "mak", "work",
           "do", "us", "get", "hav", "go", "try", "look", "handl", "deal", "don", "finish", "ready",
           "sure", "need", "ask", "modify", "modifi"}
_MOMENT = re.compile(
    r"\b(?P<kw>when(?:ever)?|while|before|after|during)\s+(?:(?:you|we|i)(?:'re|'m|\s+are|\s+am)?\s+)?"
    r"(?P<body>[^,.;:!?]{2,60})", re.I)
_MOMENT_IF = re.compile(
    r"\b(?P<kw>if)\s+(?:you|we)(?:'re|\s+are)?\s+"
    r"(?P<body>(?:touch|chang|edit|add|work on|modif|writ|deploy|releas|push|merg)\w*\b[^,.;:!?]{0,40})", re.I)
_INSTRUCTION = {"always", "never", "use", "run", "don't", "dont", "do", "please", "make", "check", "ask",
                "ping", "tell", "keep", "back", "remember"}


def stem(word):
    w = word.lower()
    for suf in _SUFFIXES:
        if w.endswith(suf) and len(w) - len(suf) >= 3:
            if suf == "s" and w.endswith("ss"):
                continue
            w = w[:-len(suf)]
            break
    if len(w) >= 4 and w[-1] == w[-2] and w[-1] not in "aeiouls":
        w = w[:-1]
    return w


def text_stems(text):
    return {stem(t) for t in re.findall(r"[A-Za-z]+", text or "") if len(t) >= 3}


def moment_stems(phrase):
    """The specific stems of a moment phrase; generic actions dropped if anything else is left."""
    words = [w for w in re.findall(r"[A-Za-z']+", phrase.lower()) if w not in STOP]
    stems = []
    for w in words:
        s = stem(w)
        if len(s) >= 3 and s not in stems:
            stems.append(s)
    specific = [s for s in stems if s not in GENERIC]
    return specific if specific else stems


def extract_moment(text):
    """(moment phrase, stems) from a rule's text, or ("", [])."""
    for rx in (_MOMENT, _MOMENT_IF):
        m = rx.search(text or "")
        if not m:
            continue
        kept = []
        for w in m.group("body").split():
            if w.lower().strip("'") in _INSTRUCTION:
                break
            kept.append(w)
            if len(kept) == 4:
                break
        if not kept:
            continue
        phrase = "%s %s" % (m.group("kw").lower(), " ".join(kept))
        stems = [s for s in moment_stems(" ".join(kept)) if s not in GENERIC]
        if stems:  # "when you're done" has nothing specific: not a moment
            return phrase, stems
    return "", []


def matches(rule, stems):
    trig = rule.get("triggers") or []
    return bool(trig) and any(t in stems for t in trig)
