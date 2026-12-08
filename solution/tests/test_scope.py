"""Job 3: bring a rule up in the folder, task or moment it is for, and nowhere else."""
import os
import unittest

from helpers import ScratchRepo, context, run_hook, run_ledger

from ledger import scope, store


class Stems(unittest.TestCase):
    def test_stem(self):
        for words, stem in [(("migrating", "migration", "migrations", "migrate", "migrated"), "migrat"),
                            (("release", "releasing", "released", "releases"), "releas"),
                            (("deploy", "deploying", "deployment", "deploys"), "deploy"),
                            (("commit", "committing", "commits"), "commit"),
                            (("push", "pushing", "pushes"), "push")]:
            for w in words:
                self.assertEqual(scope.stem(w), stem, w)

    def test_extract_moment(self):
        cases = {
            "when migrating this, always back up the db first": ["migrat"],
            "Before releasing, always run the changelog script.": ["releas"],
            "when writing migrations, always use `make migration`": ["migrat"],
            "if you touch the payment code, always ping Sam first": ["pay"],
            "Whenever you deploy, always tag the commit first.": ["deploy"],
            "Never commit directly to main.": [],
            "From now on use pnpm.": [],
        }
        for text, want in cases.items():
            self.assertEqual(scope.extract_moment(text)[1], want, text)
        self.assertEqual(scope.extract_moment("when migrating this, back up the db")[0], "when migrating this")

    def test_text_stems(self):
        self.assertIn("migrat", scope.text_stems("please add a migration for users"))
        self.assertIn("migrat", scope.text_stems("db/migrations/002_add_users.sql"))
        self.assertIn("releas", scope.text_stems("npm run release -- --minor"))


class PathScope(unittest.TestCase):
    def setUp(self):
        self.repo = ScratchRepo({"src/billing/charge.py": "x\n", "src/web/app.py": "y\n"}, user="Ankit")
        self.p = self.repo.dir

    def tearDown(self):
        self.repo.cleanup()

    def tool(self, name, rel, session="s1"):
        return run_hook(self.p, "pre_tool_use", {"session_id": session, "tool_name": name,
                                                 "tool_input": {"file_path": os.path.join(self.p, rel)}})

    def test_auto_rule_shown_once_per_session_where_it_belongs(self):
        store.add_rule(self.p, {"text": "don't touch src/billing until the redesign is merged",
                                "why": "it'll conflict", "scope": ["src/billing/**"], "capture": "auto"})
        ctx = context(self.tool("Read", "src/billing/charge.py"))
        self.assertIn("don't touch src/billing", ctx)
        self.assertIn("it'll conflict", ctx)
        self.assertIsNone(self.tool("Read", "src/billing/charge.py"))
        self.assertIsNone(self.tool("Read", "src/web/app.py"))
        self.assertIn("don't touch src/billing", context(self.tool("Read", "src/billing/charge.py", session="s2")))

    def test_rendered_scoped_rule_left_to_native_loading_except_new_files(self):
        run_ledger(self.p, "add", "--text", "Billing amounts are integers in cents", "--scope", "src/billing/**")
        self.assertTrue(self.repo.exists(".claude/rules/ledger-src-billing.md"))
        self.assertIsNone(self.tool("Read", "src/billing/charge.py"))
        self.assertIn("integers in cents", context(self.tool("Write", "src/billing/refund.py")))


class MomentScope(unittest.TestCase):
    def setUp(self):
        self.repo = ScratchRepo({"CLAUDE.md": "# P\n", "db/migrations/001.sql": "--\n"}, user="Ankit")
        self.p = self.repo.dir
        code, out = run_ledger(self.p, "add", "--text", "Back up the database before running migrations",
                               "--why", "a bad migration lost data in March", "--when", "migrating")
        self.assertEqual(code, 0, out)

    def tearDown(self):
        self.repo.cleanup()

    def prompt(self, text, session="s1"):
        return context(run_hook(self.p, "user_prompt_submit", {"session_id": session, "prompt": text}))

    def test_moment_rule_not_in_claude_md(self):
        self.assertNotIn("Back up the database", self.repo.read("CLAUDE.md"))
        self.assertNotIn("Back up the database", context(run_hook(self.p, "session_start", {"session_id": "x"})))

    def test_prompt_at_the_moment_brings_it_up_once(self):
        ctx = self.prompt("please add a migration for the users table")
        self.assertIn("Back up the database", ctx)
        self.assertIn("a bad migration lost data", ctx)
        self.assertEqual(self.prompt("now migrate the orders table too"), "")
        self.assertIn("Back up the database", self.prompt("add a migration", session="s2"))

    def test_other_tasks_do_not_see_it(self):
        self.assertEqual(self.prompt("fix the navbar colour on mobile"), "")

    def test_command_and_path_moments(self):
        out = run_hook(self.p, "pre_tool_use", {"session_id": "s3", "tool_name": "Bash",
                                                "tool_input": {"command": "python manage.py migrate"}})
        self.assertIn("Back up the database", context(out))
        out = run_hook(self.p, "pre_tool_use", {"session_id": "s4", "tool_name": "Edit",
                                                "tool_input": {"file_path": os.path.join(self.p, "db/migrations/001.sql")}})
        self.assertIn("Back up the database", context(out))
        out = run_hook(self.p, "pre_tool_use", {"session_id": "s5", "tool_name": "Bash",
                                                "tool_input": {"command": "npm test"}})
        self.assertIsNone(out)

    def test_fallback_saves_the_moment(self):
        run_hook(self.p, "user_prompt_submit", {"session_id": "f", "prompt":
                 "when releasing, always run the changelog script first"})
        run_hook(self.p, "stop", {"session_id": "f"})
        run_hook(self.p, "stop", {"session_id": "f", "stop_hook_active": True})
        r = [r for r in store.load_ledger(self.p)["rules"] if r.get("capture") == "auto"][0]
        self.assertEqual(r["triggers"], ["releas"])
        self.assertEqual(r["moment"], "when releasing")


if __name__ == "__main__":
    unittest.main()
