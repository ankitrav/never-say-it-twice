"""Secret redaction: the hard gate in front of every write Ledger makes.

Anything Ledger keeps between sessions passes through here first. It is strict on
anything that looks like a token, and leaves normal words alone: "don't deploy to
production" stays as written even when an .env file says DEPLOY_TARGET=production.

Layers, applied in order:
1. Known key formats (private key blocks, URLs with credentials, provider tokens,
   JWTs, Bearer tokens).
2. Named values: NAME=value, NAME: value, "name": "value" and --password value,
   where the name looks secret.
3. Values from the project's .env* files, and the values of secret-named variables
   in the current process environment, matched as whole words. An .env value is
   hidden only if its name sounds secret or the value looks like a token.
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
_URL_CREDS = re.compile(r"([A-Za-z][A-Za-z0-9+.\-]*://)[^/\s:@]*:[^/\s@]+@")  # user optional: redis://:pw@
# Secrets carried in a URL's query string: ?api_key=..., &token=..., &sig=...
_QUERY = re.compile(r"(?i)([?&][A-Za-z0-9_\-]*?(?:token|key|secret|sig|signature|password|passwd|pwd|auth|"
                    r"credential|session)[A-Za-z0-9_\-]*=)[^&\s#'\"]+")
_WEBHOOKS = [
    re.compile(r"(hooks\.slack\.com/(?:services|workflows|triggers)/)[A-Za-z0-9/_\-]+"),
    re.compile(r"(discord(?:app)?\.com/api/webhooks/)[A-Za-z0-9/_\-]+"),
    re.compile(r"(webhook\.office\.com/webhookb2/)[A-Za-z0-9/_@\-]+"),
]
# Database clients take the password glued to -p: mysql -pSECRET; sshpass -p SECRET.
_DB_PW = re.compile(r"(\b(?:mysql|mariadb|mysqldump|mysqladmin|mycli)\b[^\n;&|]*?\s-p)"
                    r"(?:[ \t]*'[^'\n]*'|[ \t]*\"[^\"\n]*\"|(?=\S)[^\s'\"]+)")
_SSHPASS = re.compile(r"(\bsshpass\b(?:\s+-[A-Za-z]+)*?\s+-p[ \t]*)(?:'[^'\n]*'|\"[^\"\n]*\"|\S+)")
# A bare AWS secret access key: 40 characters of base64 with mixed case and digits.
_AWS_SECRET = re.compile(r"(?<![A-Za-z0-9/+=])[A-Za-z0-9/+]{40}(?![A-Za-z0-9/+=])")


def _aws_sub(m):
    s = m.group(0)
    digits = sum(c.isdigit() for c in s)
    upper = sum(c.isupper() for c in s)
    lower = sum(c.islower() for c in s)
    return REDACTED if digits >= 1 and upper >= 4 and lower >= 4 and _entropy(s) >= 4.0 else s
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
    re.compile(r"\bglpat-[A-Za-z0-9_\-]{20,}"),
    re.compile(r"\bhf_[A-Za-z0-9]{30,}"),
    re.compile(r"\bxapp-[A-Za-z0-9\-]{10,}"),
]

# --- 2. Named values ---------------------------------------------------------

_SECRET_PARTS = {
    "key", "secret", "token", "passwd", "password", "pwd", "pw", "pass", "auth",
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
    r"(?P<val>\"[^\"\n]*\"|'[^'\n]*'|(?!//)[^\s\"',;]+)"  # not "https://..." as name: value
)
# A secret stated in prose: "the password for staging is hunter2", "our api key is Zx81-qq".
# The value is hidden only if it looks like one (a digit or a symbol in it, or 12+ characters),
# so "the token is expired" and "the password is stored in 1Password" stay as they are.
_PROSE = re.compile(
    r"(?i)(?P<pre>\b(?:password|passwd|passphrase|pass ?code|secret|token|api[ _-]?key|access[ _-]?key|"
    r"private[ _-]?key|credentials?)"
    r"(?:\s+(?:for|of|on|to)\s+(?:the\s+)?[\w.-]+(?:\s+[\w.-]+)?)?"
    r"(?:'s\s+|\s*[:=]\s+|\s+(?:is|was)(?:\s+set\s+to)?\s+|\s+to\s+|\s+)[\"'`]?)"
    r"(?P<val>[^\s\"'`,;]+)")


def _prose_sub(m):
    val = m.group("val")
    core = val.rstrip(".,;:!?)")
    if not core:
        return m.group(0)
    looks = (any(c.isdigit() for c in core) or any(not c.isalnum() for c in core) or len(core) >= 12)
    if not looks:
        return m.group(0)
    return m.group("pre") + REDACTED + val[len(core):]


_FLAG = re.compile(
    r"(?i)(--?(?:[a-z0-9]+-)*(?:password|passwd|pass|token|secret|api-key|apikey|auth)(?:=|[ \t]+))"
    r"(?!-)(\"[^\"\n]*\"|'[^'\n]*'|\S+)"
)


def is_secret_name(name):
    """True when a variable or field name looks like it holds a secret."""
    if not name:
        return False
    parts = [p.lower() for p in re.split(r"[_\-.\s]+", _CAMEL.sub("_", name)) if p]
    parts += [p.rstrip("0123456789") for p in parts]  # E2E_PASS2, DB_PASS1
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


_LINE_START = re.compile(r"^[ \t\-*]*(?:export[ \t]+)?$")
_TOKENISH_CHARS = re.compile(r"[0-9_\-+/=.!@#$%^&*~]")


def _at_line_start(m):
    start = m.start()
    line_begin = m.string.rfind("\n", 0, start) + 1
    return bool(_LINE_START.match(m.string[line_begin:start]))


def _pair_sub(m):
    val = m.group("val")
    if not is_secret_name(m.group("name")) or _is_redacted(val) or not val.strip("\"'"):
        return m.group(0)
    quoted = val[0] in "\"'"
    if not quoted and ":" in m.group("pre") and "=" not in m.group("pre"):
        # "NAME: value" is also how prose reads ("the key: we use pnpm"). Treat it
        # as a secret only on a config-style line or when the value looks like one.
        tokenish = len(val) >= 6 and bool(_TOKENISH_CHARS.search(val))
        if not (_at_line_start(m) or tokenish):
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


_SHORT_TOKEN = re.compile(r"(?<![A-Za-z0-9_])[A-Za-z0-9_\-+=!@#$%^&*~]{8,}(?![A-Za-z0-9_])")


def _short_token_sub(m):
    s = m.group(0)
    if any(c.isalpha() for c in s) and any(c.isdigit() for c in s):
        return REDACTED
    return s


# --- 3. Known values (.env files, process environment) -----------------------

_HARMLESS = {
    "true", "false", "yes", "no", "on", "off", "none", "null",
    "development", "production", "test", "testing", "staging", "local",
    "localhost", "debug", "info", "warn", "warning", "error",
}
_ENV_LINE = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_.\-]*)\s*=\s*(.*)$")
_SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", "dist", "build", "target", "vendor", ".next", "coverage"}


_PLAIN_URL = re.compile(r"^[A-Za-z][A-Za-z0-9+.\-]*://[^@\s]*$")


def looks_like_token(value):
    """A value that reads like a key or token, not like a word: long, no spaces,
    letters mixed with digits. Plain URLs and paths are not tokens."""
    if len(value) < 12 or any(c.isspace() for c in value):
        return False
    if _PLAIN_URL.match(value) or value.startswith(("/", "./", "~/")):
        return False
    return any(c.isalpha() for c in value) and any(c.isdigit() for c in value)


def _worth_redacting(name, value):
    """Hide an .env or environment value only if it sounds like a secret (its name
    says so) or looks like a token. Normal words such as "production" stay."""
    if not value or value == REDACTED:
        return False
    if value.isdigit() or value.lower() in _HARMLESS:
        return False
    if _PLAIN_URL.match(value) or value.startswith(("/", "./", "~/")):
        return False
    if is_secret_name(name):
        return len(value) >= 6
    return looks_like_token(value)


def _parse_env_value(raw):
    raw = raw.strip()
    if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in "\"'":
        return raw[1:-1]
    return re.split(r"\s+#", raw, maxsplit=1)[0].strip()


ENV_DEPTH = 4         # apps/web/.env in a monorepo is three folders down
ENV_MAX_DIRS = 2000   # keep hooks fast on huge trees


def _env_files(project_dir):
    """.env* files in the project, up to ENV_DEPTH folders down, skipping dependency,
    build and hidden folders."""
    found = []
    if not project_dir or not os.path.isdir(project_dir):
        return found
    root_depth = project_dir.rstrip(os.sep).count(os.sep)
    seen = 0
    for d, dirs, files in os.walk(project_dir):
        seen += 1
        if seen > ENV_MAX_DIRS:
            break
        found += [os.path.join(d, f) for f in files if f.startswith(".env")]
        if d.rstrip(os.sep).count(os.sep) - root_depth >= ENV_DEPTH:
            dirs[:] = []
        else:
            dirs[:] = [x for x in dirs if x not in _SKIP_DIRS and not x.startswith(".")]
    return found


def env_file_values(project_dir):
    """Values worth redacting from the project's .env* files (up to ENV_DEPTH folders down)."""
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
            try:
                name, value = m.group(1), _parse_env_value(m.group(2))
                if _worth_redacting(name, value):
                    values.add(value)
            except Exception:
                # Fail closed: if a line can't be judged, hide its raw value.
                raw = m.group(2).strip().strip("\"'")
                if len(raw) >= 4:
                    values.add(raw)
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
    forms = set()
    for v in values:
        forms.add(v)
        forms.add(re.escape(v))  # the same value inside a regex Ledger built (bash_regex)
    long_alts = "|".join(re.escape(v) for v in sorted((f for f in forms if len(f) >= 6), key=len, reverse=True))
    short_alts = "|".join(re.escape(v) for v in sorted((f for f in forms if len(f) < 6), key=len, reverse=True))
    parts = []
    if long_alts:  # long values: hidden even when glued to something (mysql -pSECRET)
        parts.append(r"(?:" + long_alts + r")")
    if short_alts:
        parts.append(r"(?<![A-Za-z0-9_])(?:" + short_alts + r")(?![A-Za-z0-9_])")
    return re.compile("|".join(parts))


# --- Public API --------------------------------------------------------------


class Redactor(object):
    """Redacts text for one project. Reads .env* values and the environment once."""

    def __init__(self, project_dir=None):
        # Fail closed: if the known values can't be loaded, hide every token-like
        # string instead (strict mode), never fewer.
        self.strict = False
        values = set()
        try:
            values |= env_file_values(project_dir)
        except Exception:
            self.strict = True
        try:
            values |= process_env_values()
        except Exception:
            self.strict = True
        try:
            self._values = _values_regex(values)
        except Exception:
            self._values = None
            self.strict = True

    def text(self, s):
        if not isinstance(s, str) or not s:
            return s
        if self._values is not None:
            s = self._values.sub(REDACTED, s)
        s = _PEM.sub(REDACTED, s)
        s = _URL_CREDS.sub(lambda m: m.group(1) + REDACTED + "@", s)
        s = _QUERY.sub(lambda m: m.group(1) + REDACTED, s)
        for pattern in _WEBHOOKS:
            s = pattern.sub(lambda m: m.group(1) + REDACTED, s)
        s = _DB_PW.sub(lambda m: m.group(1) + REDACTED, s)
        s = _SSHPASS.sub(lambda m: m.group(1) + REDACTED, s)
        s = _AWS_SECRET.sub(_aws_sub, s)
        s = _BEARER.sub(lambda m: m.group(1) + REDACTED, s)
        for pattern in _TOKENS:
            s = pattern.sub(REDACTED, s)
        s = _PAIR.sub(_pair_sub, s)
        s = _PROSE.sub(_prose_sub, s)
        s = _FLAG.sub(_flag_sub, s)
        s = _LONG.sub(_entropy_sub, s)
        if self.strict:
            s = _SHORT_TOKEN.sub(_short_token_sub, s)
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


def set_project(project_dir):
    """Hooks and the CLI call this once, so every redact() also knows the project's .env values."""
    global _default
    _default = Redactor(project_dir)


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
