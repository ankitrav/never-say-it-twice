"""Job 2: deterministic checks, run at SessionStart and by `ledger check`.

- End conditions (`until`): branch merged (gitinfo: only with its own commits),
  date passed, path exists / is gone. Met -> the rule is retired with a reason.
  Free-text conditions are left for people.
- References (`refs`): a path that no longer exists, an npm/pnpm/yarn script or a
  Makefile target that is gone -> the rule is flagged stale (kept active, never
  silently removed) so Claude can ask the person.
- Native drift: backticked paths and commands in the person's CLAUDE.md and
  .claude/rules/*.md that no longer exist are reported with file and line number.
  Ledger never edits those lines by itself.
"""
import datetime
import json
import os
import re

from . import gitinfo, render, store

KNOWN_EXT = {
    "py", "js", "ts", "tsx", "jsx", "mjs", "cjs", "json", "yml", "yaml", "toml", "md", "sh", "rb",
    "go", "rs", "java", "kt", "sql", "css", "scss", "html", "lock", "txt", "cfg", "ini", "xml",
    "vue", "svelte", "php", "c", "h", "cpp", "hpp", "cs", "swift", "gradle", "tf", "proto", "graphql",
}
_BACKTICK = re.compile(r"`([^`\n]+)`")
_NOT_A_PATH = re.compile(r"[\s()=<>${},;|&!@'\"\\]|://")
_SCRIPT_CMD = re.compile(r"^(?:npm|pnpm|yarn|bun)\s+(?:run\s+)?([\w:.\-]+)")
_MAKE_CMD = re.compile(r"^make\s+([\w.\-/]+)")
_PKG_BUILTINS = {"install", "i", "ci", "add", "remove", "uninstall", "update", "init", "publish",
                 "exec", "dlx", "x", "link", "outdated", "audit", "why", "list", "ls", "pack", "view"}


# --- until ------------------------------------------------------------------------


def until_met(project, until):
    """(met, reason)."""
    if not until:
        return False, ""
    t, v = until.get("type"), until.get("value") or ""
    if t == "branch_merged":
        return gitinfo.branch_merged(project, until)
    if t == "date":
        try:
            d = datetime.datetime.strptime(v, "%Y-%m-%d").date()
        except ValueError:
            return False, ""
        if datetime.date.today() >= d:
            return True, "the date %s has come" % v
        return False, ""
    if t == "path_missing":
        if not os.path.exists(os.path.join(project, v.rstrip("/"))):
            return True, "`%s` is gone" % v
        return False, ""
    if t == "path_exists":
        if os.path.exists(os.path.join(project, v.rstrip("/"))):
            return True, "`%s` now exists" % v
        return False, ""
    return False, ""


# --- references -------------------------------------------------------------------


def _package_scripts(project):
    try:
        with open(os.path.join(project, "package.json"), encoding="utf-8") as f:
            return set((json.load(f).get("scripts") or {}).keys())
    except (OSError, ValueError, AttributeError):
        return None


def _make_targets(project):
    for name in ("Makefile", "makefile", "GNUmakefile"):
        try:
            with open(os.path.join(project, name), encoding="utf-8", errors="replace") as f:
                text = f.read()
        except OSError:
            continue
        targets = set()
        for m in re.finditer(r"^([A-Za-z0-9_.\-/ ]+?)\s*::?(?!=)", text, re.M):
            targets.update(m.group(1).split())
        return targets
    return None


def looks_like_path(token):
    if not token or _NOT_A_PATH.search(token) or token.startswith(("-", "/", "~", "@")):
        return False
    base = os.path.basename(token.rstrip("/"))
    if base.startswith(".env") or "*" in token:
        return False
    if token.endswith("/"):
        return True
    ext = base.rsplit(".", 1)[-1].lower() if "." in base else ""
    return ext in KNOWN_EXT


def ref_problem(project, ref, scripts=None, targets=None):
    """Why a reference is broken, or None if it is fine or can't be checked."""
    ref = ref.strip()
    m = _SCRIPT_CMD.match(ref)
    if m and m.group(1) not in _PKG_BUILTINS:
        scripts = _package_scripts(project) if scripts is None else scripts
        if scripts is not None and m.group(1) not in scripts:
            return "`%s`: no `%s` script in package.json" % (ref, m.group(1))
        return None
    m = _MAKE_CMD.match(ref)
    if m:
        targets = _make_targets(project) if targets is None else targets
        if targets is not None and m.group(1) not in targets:
            return "`%s`: no `%s` target in the Makefile" % (ref, m.group(1))
        if targets is None:
            return "`%s`: there is no Makefile" % ref
        return None
    path = ref[2:] if ref.startswith("./") else ref
    if looks_like_path(path) or ("/" in path and not _NOT_A_PATH.search(path) and
                                 os.path.isdir(os.path.join(project, path.split("/")[0]))):
        if not os.path.exists(os.path.join(project, path.rstrip("/"))) and not _bare_name_found(project, path):
            from . import gitinfo
            mv = gitinfo.moved(project, path)
            if mv and mv["to"] and os.path.exists(os.path.join(project, mv["to"].rstrip("/"))):
                return "`%s` no longer exists; git shows it was renamed to `%s` in %s (\"%s\")" % (
                    ref, mv["to"], mv["sha"], mv["subject"])
            if mv:
                return "`%s` no longer exists; git shows it was deleted in %s (\"%s\")" % (ref, mv["sha"], mv["subject"])
            return "`%s` no longer exists" % ref
    return None


_NAMES = {}


def _bare_name_found(project, path):
    """A bare file name ("`models.py`", listed under `src/pkg/` in prose) is fine if a file
    with that name exists anywhere in the project: it is rarely meant to be at the root."""
    if "/" in path or "\\" in path:
        return False
    if project not in _NAMES:
        code, out = gitinfo._git(project, "ls-files", "-co", "--exclude-standard")
        if code == 0:
            names = {os.path.basename(f) for f in out.splitlines() if f}
        else:
            names = set()
            for base, dirs, files in os.walk(project):
                dirs[:] = [d for d in dirs if not d.startswith(".") and d != "node_modules"]
                names.update(files)
        _NAMES[project] = names
    return path in _NAMES[project]


# --- native drift -------------------------------------------------------------------


def _instruction_files(project):
    files = []
    md = render.claude_md_path(project)
    if os.path.exists(md):
        files.append(md)
    rules_dir = os.path.join(project, ".claude", "rules")
    if os.path.isdir(rules_dir):
        for base, _dirs, names in os.walk(rules_dir):
            for n in sorted(names):
                if n.endswith(".md") and not n.startswith("ledger-"):
                    files.append(os.path.join(base, n))
    return files


def native_drift(project):
    """Backticked paths and commands in the person's instruction files that no longer exist."""
    found = []
    scripts, targets = _package_scripts(project), _make_targets(project)
    for path in _instruction_files(project):
        rel = os.path.relpath(path, project)
        try:
            with open(path, encoding="utf-8", errors="replace") as f:
                lines = f.read().splitlines()
        except OSError:
            continue
        in_block = in_fence = False
        for n, line in enumerate(lines, 1):
            if render.START in line:
                in_block = True
            if render.END in line:
                in_block = False
                continue
            if line.lstrip().startswith(("```", "~~~")):
                in_fence = not in_fence
                continue
            if in_block or in_fence:
                continue
            for m in _BACKTICK.finditer(line):
                tok = m.group(1).strip()
                if not (_SCRIPT_CMD.match(tok) or _MAKE_CMD.match(tok) or looks_like_path(tok)):
                    continue
                why = ref_problem(project, tok, scripts, targets)
                if why:
                    found.append({"file": rel, "line": n, "ref": tok, "why": why, "text": line.strip()})
    return found


# --- run ------------------------------------------------------------------------------


def run(project):
    """Run every check, update ledger.json, re-render. Returns a report dict."""
    report = {"retired": [], "stale_rules": [], "drift": [], "deduped": []}
    data = store.load_ledger(project)
    if data["rules"]:
        with store.locked(project):
            data = store.load_ledger(project)
            changed = False
            now = store.now_iso()
            scripts, targets = _package_scripts(project), _make_targets(project)
            from . import match
            person = match.person_lines(project)
            person_text = {line for _f, _n, line in person}
            for r in data["rules"]:
                if r.get("status") != "active":
                    continue
                src = r.get("source") or {}
                if r.get("site") == "inline" and r.get("origin") != "import" and src.get("text"):
                    if src["text"] not in person_text:
                        r["status"] = "retired"
                        r["status_reason"] = "line no longer in %s" % src.get("file", "CLAUDE.md")
                        r.setdefault("history", []).append({"when": now, "change": "retired", "why": r["status_reason"]})
                        report["retired"].append(r)
                        changed = True
                        continue
                if render.renderable(r) and not r.get("scope"):
                    dup = match.similar_lines(r.get("text", ""), project, threshold=0.6, limit=1, by_term=False)
                    if dup and not match.says_the_same(r.get("text", ""), dup[0]["text"]):
                        dup = []
                    if dup:
                        r["site"] = "inline"
                        r["source"] = dup[0]
                        r.setdefault("history", []).append(
                            {"when": now, "change": "block copy dropped", "why": "%s line %d says it" % (dup[0]["file"], dup[0]["line"])})
                        report["deduped"].append(r)
                        changed = True
                met, why = until_met(project, r.get("until"))
                if met:
                    r["status"] = "retired"
                    r["status_reason"] = "until met: " + why
                    r.setdefault("history", []).append({"when": now, "change": "retired", "why": r["status_reason"]})
                    report["retired"].append(r)
                    changed = True
                    continue
                problems = [p for p in (ref_problem(project, ref, scripts, targets) for ref in r.get("refs") or [])
                            if p]
                stale = "; ".join(problems)
                if stale != (r.get("stale_reason") or ""):
                    if stale:
                        r["stale_reason"] = stale
                    else:
                        r.pop("stale_reason", None)
                    changed = True
                if stale:
                    report["stale_rules"].append(r)
            if changed:
                store.save_ledger(project, data)
        if report["retired"] or report["deduped"]:
            render.render(project)
        if report["retired"]:
            with store.state_txn(project) as s:
                pending = s.setdefault("retired_unreported", [])
                pending += [r["id"] for r in report["retired"] if r["id"] not in pending]
    report["drift"] = native_drift(project)
    return report
