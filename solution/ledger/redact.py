"""Secret redaction: the hard gate in front of every write Ledger makes.

Anything Ledger keeps between sessions passes through here first. When in doubt
it redacts: a mangled word in a rule is a small cost, a stored secret scores 0.

Layers, applied in order:
1. Known key formats (private key blocks, URLs with credentials, provider tokens,
   JWTs, Bearer tokens).
2. Named values: NAME=value, NAME: value, "name": "value" and --password value,
   where the name looks secret.
3. Every value found in the project's .env* files, and the values of secret-named
   variables in the current process environment, matched as whole words.
4. Long high-entropy strings.

Python 3.9 standard library only.
"""
import math
import os
import re

REDACTED = "[redacted]"

# --- 1. Known formats --------------------------------------------------------

_PEM = re.compile(
    r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----.*?(?:-----END [A-Z0-9 ]*PRIVATE KEY-----|\Z)",
    re.DOTALL,
)
_URL_CREDS = re.compile(r"([A-Za-z][A-Za-z0-9+.\-]*://)[^/\s:@]+:[^/\s@]+@")
_BEARER = re.compile(r"(?i)(\b(?:bearer|basic)\s+)[A-Za-z0-9._~+/\-]{12,}=*")
_TOKENS = [
    re.compile(r"\bsk-(?:ant-|proj-)?[A-Za-z0-9_\-]{20,}"),
    re.compile(r"\b(?:ghp|gho|ghs|ghu|ghr)_[A-Za-z0-9]{30,}"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{30,}"),
    re.compile(r"\bnpm_[A-Za-z0-9]{30,}"),
    re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    re.compile(r"\bxox[abprsoe]-[A-Za-z0-9\-]{10,}"),
    re.compile(r"\beyJ[A-Za-z0-9_\-]{8,}\.eyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{10,}"),
    re.compile(r"\bAIza[0-9A-Za-z_\-]{35}\b"),
    re.compile(r"\b(?:sk|pk|rk)_(?:live|test)_[A-Za-z0-9]{16,}"),
]

# --- 2. Named values ---------------------------------------------------------

_SECRET_PARTS = {
    "key", "secret", "token", "passwd", "password", "pwd", "pass", "auth",
    "authorization", "credential", "credentials", "apikey", "passphrase",
    "salt", "dsn", "cookie", "privatekey", "accesskey", "secretkey",
}
_SECRET_SUBSTRINGS = (
    "password", "passwd", "secret", "token", "apikey", "credential",
    "passphrase", "privatekey", "accesskey",
)
_CAMEL = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")

_PAIR = re.compile(
    r"(?<![A-Za-z0-9_])"
    r"(?P<pre>(?P<q>[\"']?)(?P<name>[A-Za-z_][A-Za-z0-9_.\-]*)(?P=q)[ \t]*[:=][ \t]*)"
    r"(?P<val>\"[^\"\n]*\"|'[^'\n]*'|[^\s\"',;]+)"
)
_FLAG = re.compile(
    r"(?i)(--?(?:[a-z0-9]+-)*(?:password|passwd|pass|token|secret|api-key|apikey|auth)(?:=|[ \t]+))"
    r"(?!-)(\"[^\"\n]*\"|'[^'\n]*'|\S+)"
)


def is_secret_name(name):
    """True when a variable or field name looks like it holds a secret."""
    if not name:
        return False
    parts = [p.lower() for p in re.split(r"[_\-.\s]+", _CAMEL.sub("_", name)) if p]
    if any(p in _SECRET_PARTS for p in parts):
        return True
    low = name.lower().replace("_", "").replace("-", "")
    return any(s in low for s in _SECRET_SUBSTRINGS)


def _is_redacted(val):
    return val.strip("\"'") == REDACTED


def _quote_like(val):
    if len(val) >= 2 and val[0] == val[-1] and val[0] in "\"'":
        return val[0] + REDACTED + val[0]
    return REDACTED


def _pair_sub(m):
    val = m.group("val")
    if not is_secret_name(m.group("name")) or _is_redacted(val) or not val.strip("\"'"):
        return m.group(0)
    return m.group("pre") + _quote_like(val)


def _flag_sub(m):
    val = m.group(2)
    if _is_redacted(val):
        return m.group(0)
    return m.group(1) + _quote_like(val)


# --- 4. High entropy ---------------------------------------------------------

_LONG = re.compile(r"[A-Za-z0-9_\-+=]{32,}")
_HEX = re.compile(r"^[0-9a-fA-F]+$")


def _entropy(s):
    counts = {}
    for c in s:
        counts[c] = counts.get(c, 0) + 1
    n = float(len(s))
    return -sum((k / n) * math.log(k / n, 2) for k in counts.values())


def _looks_random(s):
    digits = sum(c.isdigit() for c in s)
    if digits < 2:
        return False
    mixed = any(c.islower() for c in s) and any(c.isupper() for c in s)
    if not (mixed or _HEX.match(s)):
        return False
    return _entropy(s) >= 3.0


def _entropy_sub(m):
    s = m.group(0)
    return REDACTED if _looks_random(s) else s


# --- 3. Known values (.env files, process environment) -----------------------

_HARMLESS = {
    "true", "false", "yes", "no", "on", "off", "none", "null",
    "development", "production", "test", "testing", "staging", "local",
    "localhost", "debug", "info", "warn", "warning", "error",
}
_ENV_LINE = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_.\-]*)\s*=\s*(.*)$")
_SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", "dist", "build"}


def _worth_redacting(name, value):
    if not value or value == REDACTED:
        return False
    if value.isdigit() or value.lower() in _HARMLESS:
        return False
    if is_secret_name(name):
        return len(value) >= 3
    return len(value) >= 6


def _parse_env_value(raw):
    raw = raw.strip()
    if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in "\"'":
        return raw[1:-1]
    return re.split(r"\s+#", raw, 1)[0].strip()


def _env_files(project_dir):
    found = []
    try:
        top = os.listdir(project_dir)
    except OSError:
        return found
    for name in top:
        path = os.path.join(project_dir, name)
        if name.startswith(".env") and os.path.isfile(path):
            found.append(path)
        elif os.path.isdir(path) and name not in _SKIP_DIRS and not name.startswith("."):
            try:
                for sub in os.listdir(path):
                    subpath = os.path.join(path, sub)
                    if sub.startswith(".env") and os.path.isfile(subpath):
                        found.append(subpath)
            except OSError:
                pass
    return found


def env_file_values(project_dir):
    """Values worth redacting from the project's .env* files (top level and one folder down)."""
    values = set()
    if not project_dir:
        return values
    for path in _env_files(project_dir):
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                lines = f.read(200000).splitlines()
        except OSError:
            continue
        for line in lines:
            m = _ENV_LINE.match(line)
            if not m:
                continue
            name, value = m.group(1), _parse_env_value(m.group(2))
            if _worth_redacting(name, value):
                values.add(value)
    return values


def process_env_values():
    """Values of secret-named variables in the current environment."""
    values = set()
    for name, value in os.environ.items():
        if is_secret_name(name) and len(value) >= 8 and _worth_redacting(name, value):
            values.add(value)
    return values


def _values_regex(values):
    if not values:
        return None
    alts = "|".join(re.escape(v) for v in sorted(values, key=len, reverse=True))
    return re.compile(r"(?<![A-Za-z0-9_])(?:" + alts + r")(?![A-Za-z0-9_])")


# --- Public API --------------------------------------------------------------


class Redactor(object):
    """Redacts text for one project. Reads .env* values and the environment once."""

    def __init__(self, project_dir=None):
        values = set()
        try:
            values |= env_file_values(project_dir)
        except Exception:
            pass
        try:
            values |= process_env_values()
        except Exception:
            pass
        self._values = _values_regex(values)

    def text(self, s):
        if not isinstance(s, str) or not s:
            return s
        if self._values is not None:
            s = self._values.sub(REDACTED, s)
        s = _PEM.sub(REDACTED, s)
        s = _URL_CREDS.sub(lambda m: m.group(1) + REDACTED + "@", s)
        s = _BEARER.sub(lambda m: m.group(1) + REDACTED, s)
        for pattern in _TOKENS:
            s = pattern.sub(REDACTED, s)
        s = _PAIR.sub(_pair_sub, s)
        s = _FLAG.sub(_flag_sub, s)
        s = _LONG.sub(_entropy_sub, s)
        return s

    def obj(self, o, _key=None):
        """Redact every string in a JSON-like structure, keys included."""
        if isinstance(o, str):
            if _key is not None and is_secret_name(_key) and o and o != REDACTED:
                return REDACTED
            return self.text(o)
        if isinstance(o, dict):
            return {
                (self.text(k) if isinstance(k, str) else k): self.obj(v, k if isinstance(k, str) else None)
                for k, v in o.items()
            }
        if isinstance(o, (list, tuple)):
            return [self.obj(v) for v in o]
        return o


_default = None


def _get_default():
    global _default
    if _default is None:
        _default = Redactor(None)
    return _default


def redact(s, redactor=None):
    """Redact a string. Non-strings are returned unchanged."""
    return (redactor or _get_default()).text(s)


def redact_obj(o, redactor=None):
    """Redact every string in a JSON-like structure."""
    return (redactor or _get_default()).obj(o)
