"""`ledger add` without --edit-glob/--bash-regex still guards a rule whose wording is
clear, the same way the Stop fallback does.

Found on the first install from GitHub: the user said "never edit vendor/, it's
generated code", Claude ran `ledger add ... --scope "vendor/**"` but forgot
--edit-glob, and the rule was saved with "0 guarded", so repeats were never blocked.

Re-run just this file:  cd solution/tests && python3 -m unittest -v test_add_guard
"""
import os
import unittest

from helpers import ScratchRepo, decision, run_hook, run_ledger

from ledger import store

PHRASE = "never edit vendor/, it's generated code"


class AddDerivesGuard(unittest.TestCase):
    def setUp(self):
        self.repo = ScratchRepo({"vendor/lib/a.go": "package lib\n", "src/main.go": "package main\n"})
        self.p = self.repo.dir

    def tearDown(self):
        self.repo.cleanup()

    def rule(self):
        rules = store.active_rules(self.p)
        self.assertEqual(len(rules), 1)
        return rules[0]

    def edit(self, rel, session="s1"):
        return run_hook(self.p, "pre_tool_use", {"session_id": session, "tool_name": "Edit",
                                                 "tool_input": {"file_path": os.path.join(self.p, rel)}})

    def assert_guards_vendor(self):
        self.assertEqual(self.rule()["enforce"]["edit_glob"], "vendor/**")
        self.assertIsNone(self.edit("src/main.go"))
        self.assertEqual(decision(self.edit("vendor/lib/a.go")), "ask")
        self.assertEqual(decision(self.edit("vendor/lib/a.go")), "deny")

    def test_exact_command_claude_ran(self):
        """The call from the install test, unchanged: --scope given, no --edit-glob."""
        code, out = run_ledger(self.p, "add", "--text", "Never edit files under vendor/",
                               "--why", "vendor/ is generated code", "--scope", "vendor/**")
        self.assertEqual(code, 0, out)
        self.assert_guards_vendor()

    def test_exact_phrase_without_scope(self):
        """The user's own words as the text, and Claude forgot --scope too."""
        code, out = run_ledger(self.p, "add", "--text", PHRASE, "--why", "it's generated code")
        self.assertEqual(code, 0, out)
        self.assert_guards_vendor()

    def test_report_counts_it_as_guarded(self):
        run_ledger(self.p, "add", "--text", PHRASE, "--why", "it's generated code")
        code, out = run_ledger(self.p, "show")
        self.assertEqual(code, 0, out)
        self.assertIn("1 guarded", out)

    def test_explicit_flags_win(self):
        run_ledger(self.p, "add", "--text", PHRASE, "--why", "generated", "--edit-glob", "vendor/lib/**")
        self.assertEqual(self.rule()["enforce"]["edit_glob"], "vendor/lib/**")

    def test_unclear_wording_stays_unguarded(self):
        run_ledger(self.p, "add", "--text", "Prefer small commits in vendor/", "--why", "easier review")
        self.assertIsNone(self.rule().get("enforce"))


if __name__ == "__main__":
    unittest.main()
