"""Git facts for end conditions, checked with code. Every call has a short timeout
and returns a safe "don't know" on any failure.

A branch counts as merged only if it had commits of its own that are now in the
default branch. A branch that was created and never committed to looks merged to
`git branch --merged`; here it does not.
"""
import re
import subprocess

SHORT = 12  # short shas: under the redactor's 32-character entropy rule, so they survive


def _git(project, *args):
    try:
        p = subprocess.run(["git"] + list(args), cwd=project, timeout=2,
                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, universal_newlines=True)
        return p.returncode, p.stdout.strip()
    except Exception:
        return 1, ""


def _ref_exists(project, ref):
    return _git(project, "rev-parse", "--verify", "--quiet", ref + "^{commit}")[0] == 0


def default_branch(project):
    code, out = _git(project, "symbolic-ref", "--short", "refs/remotes/origin/HEAD")
    if code == 0 and out.startswith("origin/"):
        name = out[len("origin/"):]
        return name if _ref_exists(project, "refs/heads/" + name) else out
    for name in ("main", "master", "trunk", "develop"):
        if _ref_exists(project, "refs/heads/" + name):
            return name
    code, out = _git(project, "symbolic-ref", "--short", "HEAD")
    return out if code == 0 and out else None


def resolve(project, branch):
    for ref in ("refs/heads/" + branch, "refs/remotes/origin/" + branch):
        code, out = _git(project, "rev-parse", "--verify", "--quiet", ref + "^{commit}")
        if code == 0 and out:
            return out
    return None


def is_ancestor(project, a, b):
    return _git(project, "merge-base", "--is-ancestor", a, b)[0] == 0


def snapshot(project, branch):
    """Saved with a branch_merged condition, so a later check can tell an empty
    branch from one that gained commits."""
    tip = resolve(project, branch)
    base = default_branch(project)
    if not tip:
        return {"tip": None, "ahead": False}
    ahead = bool(base) and not is_ancestor(project, tip, base)
    return {"tip": tip[:SHORT], "ahead": ahead}


def _merge_names(project, base, branch):
    code, out = _git(project, "log", base, "--merges", "--format=%s", "-n", "500")
    if code != 0:
        return False
    pat = re.compile(r"(?<![\w-])" + re.escape(branch) + r"(?![\w-])")
    return any(pat.search(line) for line in out.splitlines())


def _on_first_parent_line(project, base, sha):
    code, out = _git(project, "rev-list", "--first-parent", "-n", "20000", base)
    return code == 0 and sha in out.split()


def _reflog_has_commits(project, branch):
    code, out = _git(project, "reflog", "show", "--format=%gs", "refs/heads/" + branch)
    return code == 0 and any(line.startswith("commit") for line in out.splitlines())


def branch_merged(project, until):
    """(merged, reason) for a {"type": "branch_merged", "value": NAME, "tip": ..., "ahead": ...}."""
    branch = (until or {}).get("value")
    base = default_branch(project)
    if not branch or not base or branch == base:
        return False, ""
    tip = resolve(project, branch)
    if not tip:
        # Deleted branch: merged only if the default branch's history names it in a merge.
        if _merge_names(project, base, branch):
            return True, "branch `%s` was merged into %s and deleted" % (branch, base)
        return False, ""
    if not is_ancestor(project, tip, base):
        return False, ""
    saved_tip = until.get("tip")
    had_own_commits = (
        until.get("ahead")
        or (saved_tip and not tip.startswith(saved_tip))
        or not _on_first_parent_line(project, base, tip)
        or _merge_names(project, base, branch)
        or _reflog_has_commits(project, branch)
    )
    if had_own_commits:
        return True, "branch `%s` is merged into %s" % (branch, base)
    return False, ""


def moved(project, path):
    """Where a path that no longer exists went, from git history: {"to": new path, "sha",
    "subject"} for a rename, {"to": None, ...} for a delete, or None if git doesn't know.
    A folder ("src/legacy/") follows the files under it."""
    path = path.strip().rstrip("/")
    if not path:
        return None
    code, out = _git(project, "log", "-M", "--diff-filter=RD", "--name-status", "-n", "200",
                     "--format=%x01%h%x09%s")
    if code != 0 or not out:
        return None
    for chunk in out.split("\x01"):
        lines = chunk.strip().splitlines()
        if not lines or "\t" not in lines[0]:
            continue
        sha, subject = lines[0].split("\t", 1)
        for line in lines[1:]:
            parts = line.split("\t")
            if not parts or not parts[0]:
                continue
            kind, old = parts[0][0], parts[1] if len(parts) > 1 else ""
            new = parts[2] if kind == "R" and len(parts) > 2 else None
            if old == path:
                return {"to": new, "sha": sha[:SHORT], "subject": subject}
            if old.startswith(path + "/"):
                rest = old[len(path):]
                to = new[:-len(rest)] + "/" if new and new.endswith(rest) else None
                return {"to": to, "sha": sha[:SHORT], "subject": subject}
    return None
