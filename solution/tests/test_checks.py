"""Job 2: end a rule when its condition is met, and notice instructions that went
stale because the code moved. All checks are code: git, file existence, scripts."""
import datetime
import json
import os
import unittest

from helpers import ScratchRepo, context, git, run_hook, run_ledger

from ledger import checks, gitinfo, match, store

TODAY = datetime.date.today()


def until_branch(project, name):
    return dict({"type": "branch_merged", "value": name}, **gitinfo.snapshot(project, name))


class UntilChecks(unittest.TestCase):
    def setUp(self):
        self.repo = ScratchRepo({"src/billing/a.py": "x\n", "legacy/old.py": "y\n", "CLAUDE.md": "# P\n"}, user="Ankit")
        self.p = self.repo.dir

    def tearDown(self):
        self.repo.cleanup()

    def merge_branch_with_commit(self, name):
        git(self.p, "checkout", "-q", name)
        self.repo.write("r.txt", "r\n")
        git(self.p, "add", "-A")
        git(self.p, "commit", "-q", "-m", "work on " + name)
        git(self.p, "checkout", "-q", "main")
        git(self.p, "merge", "-q", "--no-ff", "-m", "Merge branch '%s'" % name, name)

    def start(self, session="s"):
        return context(run_hook(self.p, "session_start", {"session_id": session}))

    def test_branch_merged_retires_rule_and_cleans_files(self):
        git(self.p, "branch", "redesign")
        run_ledger(self.p, "add", "--text", "Don't edit src/billing until the redesign is merged",
                   "--why", "conflicts", "--until", "branch_merged:redesign")
        self.assertIn("Don't edit src/billing", self.repo.read("CLAUDE.md"))
        self.assertNotIn("retired", self.start())  # empty branch: not merged
        self.merge_branch_with_commit("redesign")
        ctx = self.start("s2")
        r = store.load_ledger(self.p)["rules"][0]
        self.assertEqual(r["status"], "retired")
        self.assertIn("branch `redesign` is merged into main", r["status_reason"])
        self.assertIn("retired", ctx)
        self.assertIn("Don't edit src/billing", ctx)
        self.assertIn("branch `redesign` is merged", ctx)
        self.assertEqual(self.repo.read("CLAUDE.md"), "# P\n")  # block gone, person's text intact
        # Reported once, not every session.
        self.assertNotIn("Don't edit src/billing", self.start("s3"))

    def test_auto_saved_rule_also_retired(self):
        git(self.p, "branch", "redesign")
        store.add_rule(self.p, {"text": "don't touch src/billing until the redesign is merged",
                                "capture": "auto", "until": until_branch(self.p, "redesign")})
        self.merge_branch_with_commit("redesign")
        self.start()
        self.assertEqual(store.load_ledger(self.p)["rules"][0]["status"], "retired")
        self.assertNotIn("don't touch src/billing", self.start("s2"))

    def test_date(self):
        past = (TODAY - datetime.timedelta(days=1)).isoformat()
        future = (TODAY + datetime.timedelta(days=5)).isoformat()
        store.add_rule(self.p, {"text": "No deploys during the freeze", "until": {"type": "date", "value": past}})
        store.add_rule(self.p, {"text": "Use the old API", "until": {"type": "date", "value": future}})
        checks.run(self.p)
        st = [r["status"] for r in store.load_ledger(self.p)["rules"]]
        self.assertEqual(st, ["retired", "active"])

    def test_path_conditions(self):
        store.add_rule(self.p, {"text": "Keep legacy imports", "until": {"type": "path_missing", "value": "legacy/"}})
        store.add_rule(self.p, {"text": "Use the shim", "until": {"type": "path_exists", "value": "src/new_api.py"}})
        checks.run(self.p)
        self.assertEqual([r["status"] for r in store.load_ledger(self.p)["rules"]], ["active", "active"])
        os.remove(os.path.join(self.p, "legacy/old.py"))
        os.rmdir(os.path.join(self.p, "legacy"))
        self.repo.write("src/new_api.py", "z\n")
        checks.run(self.p)
        self.assertEqual([r["status"] for r in store.load_ledger(self.p)["rules"]], ["retired", "retired"])

    def test_text_condition_left_alone(self):
        store.add_rule(self.p, {"text": "x", "until": {"type": "text", "value": "the launch is over"}})
        checks.run(self.p)
        self.assertEqual(store.load_ledger(self.p)["rules"][0]["status"], "active")

    def test_until_extraction_for_paths(self):
        f = match.extract_rule("keep the legacy imports until legacy/ is deleted", self.p)
        self.assertEqual(f["until"], {"type": "path_missing", "value": "legacy/"})
        f = match.extract_rule("never call the old client until src/new_api.py exists", self.p)
        self.assertEqual(f["until"], {"type": "path_exists", "value": "src/new_api.py"})


class RefChecks(unittest.TestCase):
    def setUp(self):
        self.repo = ScratchRepo({
            "scripts/seed.sh": "echo\n",
            "package.json": json.dumps({"scripts": {"build": "x", "lint": "y"}}),
            "Makefile": "test:\n\techo t\nlint:\n\techo l\n",
        })
        self.p = self.repo.dir

    def tearDown(self):
        self.repo.cleanup()

    def test_missing_refs_mark_rule_stale(self):
        store.add_rule(self.p, {"text": "Seed with the script", "refs": ["scripts/seed.sh"]})
        store.add_rule(self.p, {"text": "Build with npm", "refs": ["npm run build"]})
        store.add_rule(self.p, {"text": "Test with make", "refs": ["make test"]})
        checks.run(self.p)
        self.assertFalse(any(r.get("stale_reason") for r in store.load_ledger(self.p)["rules"]))
        os.remove(os.path.join(self.p, "scripts/seed.sh"))
        self.repo.write("package.json", json.dumps({"scripts": {"lint": "y"}}))
        self.repo.write("Makefile", "lint:\n\techo l\n")
        report = checks.run(self.p)
        rules = store.load_ledger(self.p)["rules"]
        self.assertTrue(all(r["status"] == "active" for r in rules))  # flagged, not silently removed
        self.assertIn("scripts/seed.sh", rules[0]["stale_reason"])
        self.assertIn("build", rules[1]["stale_reason"])
        self.assertIn("make test", rules[2]["stale_reason"])
        self.assertEqual(len(report["stale_rules"]), 3)


class NativeDrift(unittest.TestCase):
    MD = """# Shop

- Run `make test` before pushing.
- Billing lives in `src/billing/`.
- Old code is in `src/legacy/`, don't import from it.
- Config is `config/app.yml`.
- Use `npm run build` for production.
- Push to `origin/main` only via PR.
- Call `client.fetch()` with a timeout.
- Secrets go in `.env`, never committed.
- Docs: `https://example.com/docs`.
- Run `make lint` first.
"""

    def setUp(self):
        self.repo = ScratchRepo({
            "CLAUDE.md": self.MD, "src/billing/a.py": "x\n", "src/legacy/b.py": "y\n",
            "config/app.yml": "a: 1\n", "Makefile": "test:\n\techo\n",
            "package.json": json.dumps({"scripts": {"build": "x"}}),
        })
        self.p = self.repo.dir

    def tearDown(self):
        self.repo.cleanup()

    def test_only_moved_code_reported_with_line_numbers(self):
        os.remove(os.path.join(self.p, "src/legacy/b.py"))
        os.rmdir(os.path.join(self.p, "src/legacy"))
        os.remove(os.path.join(self.p, "config/app.yml"))
        found = checks.native_drift(self.p)
        got = sorted((d["line"], d["ref"]) for d in found)
        self.assertEqual(got, [(5, "src/legacy/"), (6, "config/app.yml"), (12, "make lint")])
        self.assertTrue(all(d["file"] == "CLAUDE.md" for d in found))

    def test_session_start_reports_drift_then_stays_short(self):
        os.remove(os.path.join(self.p, "config/app.yml"))
        ctx = context(run_hook(self.p, "session_start", {"session_id": "a"}))
        self.assertIn("CLAUDE.md line 6", ctx)
        self.assertIn("config/app.yml", ctx)
        ctx2 = context(run_hook(self.p, "session_start", {"session_id": "b"}))
        self.assertIn("line", ctx2)
        self.assertLess(len(ctx2), len(ctx))
        self.assertEqual(self.repo.read("CLAUDE.md"), self.MD)  # never edited silently

    def test_git_says_where_a_moved_path_went(self):
        # scenarios/job2.sh, real run: Claude was told "stale" but not where the script went.
        from helpers import git
        git(self.p, "mv", "config/app.yml", "config/settings.yml"); git(self.p, "commit", "-qm", "rename config")
        git(self.p, "rm", "-rq", "src/legacy"); git(self.p, "commit", "-qm", "drop legacy")
        found = {d["ref"]: d["why"] for d in checks.native_drift(self.p)}
        self.assertIn("renamed to `config/settings.yml`", found["config/app.yml"])
        self.assertIn("rename config", found["config/app.yml"])
        self.assertIn("deleted in", found["src/legacy/"])
        ctx = context(run_hook(self.p, "session_start", {"session_id": "a"}))
        self.assertIn("config/settings.yml", ctx)
        ctx2 = context(run_hook(self.p, "session_start", {"session_id": "b"}))  # each session starts fresh
        self.assertIn("config/settings.yml", ctx2)

    def test_bare_file_names_found_anywhere_in_the_project(self):
        # Demo dry run: "`src/expenses/`: one module per concern (`models.py`, `db.py`)" was
        # flagged as "no longer exists" because the bare names were looked up at the root.
        from helpers import git
        self.repo.write("src/pkg/models.py", "x\n")
        self.repo.write("src/pkg/db.py", "x\n")
        self.repo.write("CLAUDE.md", self.MD + "- `src/pkg/`: one module per concern (`models.py`, `db.py`, `gone.py`).\n")
        git(self.p, "add", "-A"); git(self.p, "commit", "-qm", "pkg")
        found = [(d["line"], d["ref"]) for d in checks.native_drift(self.p)]
        self.assertIn((13, "gone.py"), found)
        self.assertNotIn((13, "models.py"), found)
        self.assertNotIn((13, "db.py"), found)
        # A bare name still counts as gone once no file of that name is left anywhere.
        git(self.p, "rm", "-q", "src/pkg/db.py"); git(self.p, "commit", "-qm", "drop db")
        checks._NAMES.clear()
        found = [(d["line"], d["ref"]) for d in checks.native_drift(self.p)]
        self.assertIn((13, "db.py"), found)
        self.assertNotIn((13, "models.py"), found)

    def test_rules_files_checked_but_not_ledgers_own(self):
        self.repo.write(".claude/rules/api.md", "---\npaths:\n  - \"api/**\"\n---\n- See `api/handlers/`.\n")
        found = checks.native_drift(self.p)
        self.assertIn((".claude/rules/api.md", "api/handlers/"), [(d["file"], d["ref"]) for d in found])


if __name__ == "__main__":
    unittest.main()
