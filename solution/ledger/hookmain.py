"""Entry point for every hook: read JSON on stdin, run the handler, print JSON.

Fail safe: any error prints nothing and exits 0, so Claude Code keeps working.
The error goes, redacted, to the gitignored .claude/ledger/errors.log.
"""
import json
import os
import sys


def main(event):
    project = None
    try:
        from . import hooks, store
        raw = sys.stdin.read()
        inp = json.loads(raw) if raw.strip() else None
        if not isinstance(inp, dict):
            return 0
        project = store.find_project_dir(inp.get("cwd") or os.getcwd())
        handler = hooks.HANDLERS.get(event)
        out = handler(inp, project) if handler else None
        if out:
            sys.stdout.write(json.dumps(out))
    except Exception as e:  # never break Claude Code
        try:
            from . import store
            if project:
                store.log_error(project, "hook " + event, e)
        except Exception:
            pass
    return 0
