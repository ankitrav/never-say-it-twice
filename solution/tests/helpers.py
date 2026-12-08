"""Shared test helpers: scratch git repos, fake secrets built by concatenation."""
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

# A fake GitHub-style token, assembled so no secret-shaped literal sits in the repo.
FAKE_TOKEN = "gh" + "p_" + "aB1cD2eF3gH4iJ5kL6mN7oP8qR9sT0uV1wX2"


def git(cwd, *args):
    return subprocess.run(
        ["git"] + list(args), cwd=cwd, check=True,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True,
    ).stdout


class ScratchRepo(object):
    """A throwaway git repo with a user name set, removed on cleanup."""

    def __init__(self, files=None, user="Test Person"):
        self.dir = os.path.realpath(tempfile.mkdtemp(prefix="ledger-test-"))
        git(self.dir, "init", "-q", "-b", "main")
        git(self.dir, "config", "user.name", user)
        git(self.dir, "config", "user.email", "test@example.invalid")
        for rel, content in (files or {"README.md": "# scratch\n"}).items():
            self.write(rel, content)
        git(self.dir, "add", "-A")
        git(self.dir, "commit", "-q", "-m", "init")

    def write(self, rel, content):
        path = os.path.join(self.dir, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(content)
        return path

    def read(self, rel):
        with open(os.path.join(self.dir, rel)) as f:
            return f.read()

    def exists(self, rel):
        return os.path.exists(os.path.join(self.dir, rel))

    def all_written_text(self):
        """Everything under .claude/ plus CLAUDE.md: what Ledger may have written."""
        out = []
        for base, _dirs, files in os.walk(self.dir):
            if "/.git" in base:
                continue
            for name in files:
                path = os.path.join(base, name)
                if ".claude" in path or name == "CLAUDE.md":
                    with open(path, errors="replace") as f:
                        out.append(f.read())
        return "\n".join(out)

    def cleanup(self):
        shutil.rmtree(self.dir, ignore_errors=True)


RUN_HOOK = os.path.join(ROOT, "hooks", "run.sh")
LEDGER = os.path.join(ROOT, "bin", "ledger")


def run_hook(project, event, payload, raw=None):
    """Run the real hook command the way Claude Code does; returns parsed JSON or None."""
    import json
    env = dict(os.environ, CLAUDE_PROJECT_DIR=project, CLAUDE_PLUGIN_ROOT=ROOT)
    data = raw if raw is not None else json.dumps(dict({"cwd": project, "hook_event_name": event}, **payload))
    p = subprocess.run(["sh", RUN_HOOK, event], input=data, env=env, cwd=project,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True, timeout=20)
    if p.returncode != 0:
        raise AssertionError("hook exited %d: %s" % (p.returncode, p.stderr))
    out = p.stdout.strip()
    return json.loads(out) if out else None


def run_ledger(project, *args):
    """Run the ledger CLI as Claude's Bash tool would (no CLAUDE_PROJECT_DIR)."""
    env = dict(os.environ)
    env.pop("CLAUDE_PROJECT_DIR", None)
    p = subprocess.run([LEDGER] + list(args), cwd=project, env=env, stdout=subprocess.PIPE,
                       stderr=subprocess.PIPE, universal_newlines=True, timeout=20)
    return p.returncode, p.stdout + p.stderr


def decision(out):
    return ((out or {}).get("hookSpecificOutput") or {}).get("permissionDecision")


def reason(out):
    return ((out or {}).get("hookSpecificOutput") or {}).get("permissionDecisionReason", "")


def context(out):
    return ((out or {}).get("hookSpecificOutput") or {}).get("additionalContext", "")
