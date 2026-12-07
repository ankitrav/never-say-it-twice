import os
import unittest

from helpers import ScratchRepo

from ledger import render, store


class RenderTest(unittest.TestCase):
    def setUp(self):
        self.repo = ScratchRepo({"CLAUDE.md": "# Project\n\nUse tabs.\n", "src/billing/a.py": "x\n"})
        self.p = self.repo.dir

    def tearDown(self):
        self.repo.cleanup()

    def test_block_rule_rendered_with_provenance(self):
        store.add_rule(self.p, {"text": "Use pnpm, not npm.", "why": "lockfile is pnpm-lock.yaml"})
        render.render(self.p)
        md = self.repo.read("CLAUDE.md")
        self.assertTrue(md.startswith("# Project\n\nUse tabs.\n"))
        self.assertIn(render.START, md)
        self.assertIn(render.END, md)
        self.assertIn("- Use pnpm, not npm. Why: lockfile is pnpm-lock.yaml. (Test Person, ", md)
        self.assertIn(", r1)", md)

    def test_until_shown(self):
        store.add_rule(self.p, {"text": "Leave billing alone", "until": {"type": "branch_merged", "value": "redesign"}})
        render.render(self.p)
        self.assertIn("until: branch `redesign` merged", self.repo.read("CLAUDE.md"))

    def test_render_is_stable(self):
        store.add_rule(self.p, {"text": "A rule"})
        self.assertTrue(render.render(self.p))
        self.assertEqual(render.render(self.p), [])

    def test_auto_and_inactive_rules_not_rendered(self):
        store.add_rule(self.p, {"text": "auto words", "capture": "auto"})
        r = store.add_rule(self.p, {"text": "old rule"})
        store.add_rule(self.p, {"text": "new rule", "replaces": r["id"]})
        store.add_rule(self.p, {"text": "inline rule", "site": "inline"})
        render.render(self.p)
        md = self.repo.read("CLAUDE.md")
        self.assertNotIn("auto words", md)
        self.assertNotIn("old rule", md)
        self.assertNotIn("inline rule", md)
        self.assertIn("new rule", md)

    def test_scoped_rule_goes_to_rules_file(self):
        store.add_rule(self.p, {"text": "Don't edit billing", "scope": ["src/billing/**"]})
        render.render(self.p)
        self.assertNotIn("Don't edit billing", self.repo.read("CLAUDE.md"))
        path = ".claude/rules/ledger-src-billing.md"
        body = self.repo.read(path)
        self.assertTrue(body.startswith('---\npaths:\n  - "src/billing/**"\n---\n'))
        self.assertIn("- Don't edit billing.", body)

    def test_stale_rules_file_removed(self):
        r = store.add_rule(self.p, {"text": "Scoped", "scope": ["src/billing/**"]})
        render.render(self.p)
        store.add_rule(self.p, {"text": "Unscoped now", "replaces": r["id"]})
        render.render(self.p)
        self.assertFalse(self.repo.exists(".claude/rules/ledger-src-billing.md"))

    def test_block_removed_when_empty(self):
        r = store.add_rule(self.p, {"text": "Temp"})
        render.render(self.p)
        data = store.load_ledger(self.p)
        data["rules"][0]["status"] = "retired"
        store.save_ledger(self.p, data)
        render.render(self.p)
        self.assertEqual(self.repo.read("CLAUDE.md"), "# Project\n\nUse tabs.\n")

    def test_creates_claude_md_when_missing(self):
        os.remove(os.path.join(self.p, "CLAUDE.md"))
        store.add_rule(self.p, {"text": "A rule"})
        render.render(self.p)
        self.assertIn("A rule", self.repo.read("CLAUDE.md"))

    def test_no_claude_md_created_without_rules(self):
        os.remove(os.path.join(self.p, "CLAUDE.md"))
        render.render(self.p)
        self.assertFalse(self.repo.exists("CLAUDE.md"))


if __name__ == "__main__":
    unittest.main()
