import json
import os
import subprocess
import unittest

from helpers import FAKE_TOKEN, ROOT, ScratchRepo

from ledger import store

LEDGER = os.path.join(ROOT, "bin", "ledger")


def run(cwd, *args):
    env = dict(os.environ)
    env.pop("CLAUDE_PROJECT_DIR", None)
    p = subprocess.run([LEDGER] + list(args), cwd=cwd, env=env, stdout=subprocess.PIPE,
                       stderr=subprocess.PIPE, universal_newlines=True, timeout=20)
    return p.returncode, p.stdout + p.stderr


class CliTest(unittest.TestCase):
    def setUp(self):
        self.repo = ScratchRepo({"src/billing/a.py": "x\n"})
        self.p = self.repo.dir

    def tearDown(self):
        self.repo.cleanup()

    def test_add_writes_ledger_and_claude_md_and_marks_handled(self):
        t0 = store.now_iso()
        code, out = run(self.p, "add", "--text", "Use make test, not npm test", "--why", "Makefile sets env")
        self.assertEqual(code, 0, out)
        self.assertIn("r1", out)
        self.assertIn("Use make test, not npm test", self.repo.read("CLAUDE.md"))
        self.assertTrue(store.handled_since(self.p, t0))

    def test_token_in_why_never_reaches_disk(self):
        code, out = run(self.p, "add", "--text", "Deploy with the CI token", "--why", "it is " + FAKE_TOKEN)
        self.assertEqual(code, 0, out)
        self.assertNotIn(FAKE_TOKEN, self.repo.all_written_text())
        self.assertNotIn(FAKE_TOKEN, out)

    def test_similar_rule_stops_and_lists_candidates(self):
        run(self.p, "add", "--text", "Use pnpm, not npm")
        t0 = store.now_iso()
        code, out = run(self.p, "add", "--text", "We use pnpm instead of npm now")
        self.assertEqual(code, 3, out)
        self.assertIn("r1", out)
        self.assertIn("--replaces", out)
        self.assertEqual(len(store.load_ledger(self.p)["rules"]), 1)
        self.assertFalse(store.handled_since(self.p, t0))

    def test_replaces_supersedes(self):
        run(self.p, "add", "--text", "Use npm")
        code, out = run(self.p, "add", "--text", "Use pnpm", "--replaces", "r1")
        self.assertEqual(code, 0, out)
        rules = store.load_ledger(self.p)["rules"]
        self.assertEqual(rules[0]["status"], "superseded")
        md = self.repo.read("CLAUDE.md")
        self.assertNotIn("- Use npm.", md)
        self.assertIn("- Use pnpm.", md)

    def test_scope_and_until(self):
        code, out = run(self.p, "add", "--text", "Don't edit billing", "--scope", "src/billing/**",
                        "--until", "branch_merged:redesign", "--who", "Maria")
        self.assertEqual(code, 0, out)
        r = store.load_ledger(self.p)["rules"][0]
        self.assertEqual(r["scope"], ["src/billing/**"])
        self.assertEqual((r["until"]["type"], r["until"]["value"]), ("branch_merged", "redesign"))
        self.assertEqual(r["who"], "Maria")
        self.assertTrue(self.repo.exists(".claude/rules/ledger-src-billing.md"))

    def test_add_shows_the_exact_change(self):
        code, out = run(self.p, "add", "--text", "Use npm", "--why", "old habit")
        self.assertIn("Added to CLAUDE.md: - Use npm. Why: old habit.", out)
        code, out = run(self.p, "add", "--text", "Use pnpm", "--replaces", "r1")
        self.assertIn("Added to CLAUDE.md: - Use pnpm.", out)
        self.assertIn("Removed from CLAUDE.md: - Use npm. Why: old habit.", out)
        code, out = run(self.p, "add", "--text", "Billing is in cents", "--scope", "src/billing/**")
        self.assertIn("Added to .claude/rules/ledger-src-billing.md: - Billing is in cents.", out)

    def test_skip_marks_handled(self):
        t0 = store.now_iso()
        code, out = run(self.p, "skip", "--why", "just a question")
        self.assertEqual(code, 0, out)
        self.assertTrue(store.handled_since(self.p, t0))

    def test_list(self):
        run(self.p, "add", "--text", "Rule one")
        code, out = run(self.p, "list")
        self.assertEqual(code, 0)
        self.assertIn("r1", out)
        self.assertIn("Rule one", out)

    def test_runs_from_subfolder(self):
        code, out = run(os.path.join(self.p, "src"), "add", "--text", "From a subfolder")
        self.assertEqual(code, 0, out)
        self.assertTrue(self.repo.exists(".claude/ledger/ledger.json"))

    def test_ledger_json_is_valid(self):
        run(self.p, "add", "--text", "x")
        with open(os.path.join(self.p, ".claude/ledger/ledger.json")) as f:
            self.assertEqual(json.load(f)["rules"][0]["text"], "x")


if __name__ == "__main__":
    unittest.main()
