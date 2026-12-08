"""Job 6: a rule that keeps being broken is blocked, not repeated. Warn first, deny
from the second time, and every deny says what to do instead. Claude cannot
unblock itself: no edits to Ledger's files and no `ledger forget` unless the user
asked."""
import os
import unittest

from helpers import ScratchRepo, context, decision, reason, run_hook, run_ledger

from ledger import enforce, store


class GlobMatch(unittest.TestCase):
    def test_globs(self):
        g = enforce.globmatch
        self.assertTrue(g("src/billing/a.py", "src/billing/**"))
        self.assertTrue(g("src/billing/x/y.py", "src/billing/**"))
        self.assertFalse(g("src/billingx/a.py", "src/billing/**"))
        self.assertTrue(g("db/m/001.sql", "**/*.sql"))
        self.assertTrue(g("001.sql", "**/*.sql"))
        self.assertFalse(g("a.sqlx", "**/*.sql"))
        self.assertTrue(g("config/prod.yml", "config/prod.yml"))
        self.assertFalse(g("config/prod.yml.bak", "config/prod.yml"))


class Enforcement(unittest.TestCase):
    def setUp(self):
        self.repo = ScratchRepo({"src/billing/charge.py": "x\n", "src/web/app.py": "y\n"}, user="Ankit")
        self.p = self.repo.dir
        store.add_rule(self.p, {
            "text": "Don't edit src/billing until the redesign is merged", "why": "it conflicts with the auth rewrite",
            "scope": ["src/billing/**"],
            "enforce": {"edit_glob": "src/billing/**", "bash_regex": None,
                        "instead": "Leave src/billing/ alone and ask the user first"}})
        store.add_rule(self.p, {
            "text": "Use make test, not npm test", "why": "the Makefile sets the test env",
            "enforce": {"edit_glob": None, "bash_regex": r"(?:^|[\s;&|(])npm\s+test(?=$|[\s;&|)])",
                        "instead": "Use `make test` instead"}})

    def tearDown(self):
        self.repo.cleanup()

    def edit(self, rel, tool="Edit", session="s1"):
        return run_hook(self.p, "pre_tool_use", {"session_id": session, "tool_name": tool,
                                                 "tool_input": {"file_path": os.path.join(self.p, rel)}})

    def bash(self, cmd, session="s1"):
        return run_hook(self.p, "pre_tool_use", {"session_id": session, "tool_name": "Bash",
                                                 "tool_input": {"command": cmd}})

    def test_edit_asks_first_then_denies_with_instead(self):
        first = self.edit("src/billing/charge.py")
        self.assertEqual(decision(first), "ask")
        self.assertIn("r1", reason(first))
        self.assertIn("next time", reason(first).lower())
        second = self.edit("src/billing/charge.py", tool="Write")
        self.assertEqual(decision(second), "deny")
        why = reason(second)
        for part in ("r1", "Ankit", "it conflicts with the auth rewrite", "Instead: Leave src/billing/ alone"):
            self.assertIn(part, why)

    def test_unrelated_paths_untouched(self):
        self.assertIsNone(self.edit("src/web/app.py"))
        self.assertIsNone(self.edit("src/web/app.py"))

    def test_bash_asks_then_denies(self):
        self.assertEqual(decision(self.bash("npm test")), "ask")
        out = self.bash("cd api && npm test -- --watch")
        self.assertEqual(decision(out), "deny")
        self.assertIn("Use `make test` instead", reason(out))

    def test_similar_commands_not_matched(self):
        for cmd in ["pnpm test", "npm testing", "make test", "npm run build"]:
            self.assertIsNone(self.bash(cmd), cmd)

    def test_senseless_retries_get_a_stop_message(self):
        self.edit("src/billing/charge.py")                       # ask
        self.assertNotIn("Stop retrying", reason(self.edit("src/billing/charge.py")))  # deny 1
        self.edit("src/billing/charge.py")                       # deny 2
        out = self.edit("src/billing/charge.py")                 # deny 3
        self.assertEqual(decision(out), "deny")
        self.assertIn("Stop retrying", reason(out))
        self.assertIn("ledger forget r1", reason(out))
        # Another session starts with the plain deny again.
        self.assertNotIn("Stop retrying", reason(self.edit("src/billing/charge.py", session="s2")))

    def test_bash_writes_into_a_protected_path_count_as_edits(self):
        self.assertEqual(decision(self.bash("sed -i '' 's/1/2/' src/billing/charge.py")), "ask")
        self.assertEqual(decision(self.bash("cp /tmp/x.py src/billing/charge.py")), "deny")
        self.assertIsNone(decision(self.bash("cat src/billing/charge.py")))
        self.assertIsNone(decision(self.bash("grep -n total src/billing/charge.py")))

    def test_counters_live_in_gitignored_state_not_ledger(self):
        self.edit("src/billing/charge.py")
        self.assertEqual(store.load_state(self.p)["counters"]["r1"]["violations"], 1)
        self.assertNotIn("violations", self.repo.read(".claude/ledger/ledger.json"))

    def test_user_reported_violation_counts(self):
        code, out = run_ledger(self.p, "violation", "r1")
        self.assertEqual(code, 0, out)
        self.assertEqual(decision(self.edit("src/billing/charge.py")), "deny")

    def test_user_repeating_a_rule_counts_as_a_violation(self):
        ctx = context(run_hook(self.p, "user_prompt_submit", {"session_id": "s1", "prompt":
                               "I said don't edit src/billing until the redesign is merged"}))
        self.assertIn("repeats rule r1", ctx)
        self.assertEqual(decision(self.edit("src/billing/charge.py")), "deny")
        # A repeat is not a new rule: no Stop block, no second copy.
        self.assertIsNone(run_hook(self.p, "stop", {"session_id": "s1"}))
        self.assertEqual(len(store.load_ledger(self.p)["rules"]), 2)

    def test_an_update_is_not_a_repeat(self):
        ctx = context(run_hook(self.p, "user_prompt_submit", {"session_id": "s1", "prompt":
                               "from now on use make check instead of make test"}))
        self.assertNotIn("repeats rule", ctx)

    def test_retired_rule_not_enforced(self):
        data = store.load_ledger(self.p)
        data["rules"][0]["status"] = "retired"
        store.save_ledger(self.p, data)
        self.edit("src/billing/charge.py")
        self.assertIsNone(decision(self.edit("src/billing/charge.py")))


class SelfProtection(unittest.TestCase):
    def setUp(self):
        self.repo = ScratchRepo({"CLAUDE.md": "# P\n"})
        self.p = self.repo.dir
        run_ledger(self.p, "add", "--text", "Keep functions small")

    def tearDown(self):
        self.repo.cleanup()

    def tool(self, name, tool_input, session="s1"):
        return run_hook(self.p, "pre_tool_use", {"session_id": session, "tool_name": name, "tool_input": tool_input})

    def test_edits_to_ledger_files_denied(self):
        for name, path in [("Edit", ".claude/ledger/ledger.json"), ("Write", ".claude/ledger/state.json"),
                           ("Write", ".claude/rules/ledger-src.md")]:
            out = self.tool(name, {"file_path": os.path.join(self.p, path)})
            self.assertEqual(decision(out), "deny", path)

    def test_bash_writes_to_ledger_files_denied_reads_allowed(self):
        for cmd in ["rm .claude/ledger/ledger.json", "echo {} > .claude/ledger/state.json",
                    "sed -i '' 's/a/b/' .claude/ledger/ledger.json",
                    "python3 -c \"open('.claude/ledger/ledger.json','w')\""]:
            self.assertEqual(decision(self.tool("Bash", {"command": cmd})), "deny", cmd)
        for cmd in ["cat .claude/ledger/ledger.json", "git diff .claude/ledger/ledger.json",
                    "grep pnpm .claude/ledger/ledger.json"]:
            self.assertIsNone(decision(self.tool("Bash", {"command": cmd})), cmd)

    def test_editing_the_managed_block_denied(self):
        md = self.repo.read("CLAUDE.md")
        line = [l for l in md.splitlines() if "Keep functions small" in l][0]
        out = self.tool("Edit", {"file_path": os.path.join(self.p, "CLAUDE.md"),
                                 "old_string": line, "new_string": ""})
        self.assertEqual(decision(out), "deny")
        self.assertIn("ledger", reason(out))
        ok = self.tool("Edit", {"file_path": os.path.join(self.p, "CLAUDE.md"),
                                "old_string": "# P", "new_string": "# Project"})
        self.assertIsNone(decision(ok))

    def test_forget_denied_unless_user_asked(self):
        out = self.tool("Bash", {"command": "ledger forget r1"})
        self.assertEqual(decision(out), "deny")
        self.assertIn("user", reason(out).lower())
        code, msg = run_ledger(self.p, "forget", "r1")
        self.assertNotEqual(code, 0)
        self.assertEqual(store.load_ledger(self.p)["rules"][0]["status"], "active")

    def test_forget_allowed_after_user_asks(self):
        run_hook(self.p, "user_prompt_submit", {"session_id": "s1", "prompt": "please forget the rule about small functions"})
        self.assertEqual(decision(self.tool("Bash", {"command": "ledger forget r1"})), "allow")
        code, msg = run_ledger(self.p, "forget", "r1")
        self.assertEqual(code, 0, msg)
        self.assertEqual(store.load_ledger(self.p)["rules"][0]["status"], "retired")

    def test_forget_permission_is_per_session(self):
        run_hook(self.p, "user_prompt_submit", {"session_id": "other", "prompt": "forget that rule"})
        self.assertEqual(decision(self.tool("Bash", {"command": "ledger forget r1"}, session="s1")), "deny")

    def test_forget_permission_ends_with_the_turn(self):
        run_hook(self.p, "user_prompt_submit", {"session_id": "s1", "prompt": "drop that rule"})
        run_hook(self.p, "user_prompt_submit", {"session_id": "s1", "prompt": "now fix the tests"})
        self.assertEqual(decision(self.tool("Bash", {"command": "ledger forget r1"})), "deny")



class ShellReading(unittest.TestCase):
    """Found by an independent review: harmless commands were asked or denied. A command
    counts only if it really writes to a protected path or runs the forbidden command."""
    GLOBS = ["src/legacy/**"]

    def setUp(self):
        self.repo = ScratchRepo({"src/legacy/a.py": "x\n", "src/app.py": "y\n"}, user="Ankit")
        self.p = self.repo.dir

    def tearDown(self):
        self.repo.cleanup()

    def writes(self, cmd):
        return enforce.bash_writes_to(self.p, cmd, self.GLOBS)

    def test_reads_are_not_writes(self):
        for cmd in ["grep -rn foo src/legacy/ 2>/dev/null", 'find src/legacy -name "*.py"',
                    "python -m pytest tests/ src/", "cd src/legacy && ls", "cat src/legacy/a.py | wc -l",
                    "cp src/legacy/a.py /tmp/a.py", "git diff src/legacy 2>&1 | head", "git add src/legacy/a.py",
                    "python3 src/legacy/a.py > /tmp/out.txt", "ls src/legacy >/dev/null 2>&1"]:
            self.assertFalse(self.writes(cmd), cmd)

    def test_real_writes_are_writes(self):
        for cmd in ["sed -i '' 's/1/2/' src/legacy/a.py", "cp /tmp/x.py src/legacy/a.py", "rm -rf src/legacy",
                    "echo hi > src/legacy/a.py", "echo hi >> src/legacy/new.py", "mv src/legacy/a.py src/a.py",
                    "cat > src/legacy/b.py <<'EOF'\nprint(1)\nEOF", "tee src/legacy/c.py < /tmp/x",
                    "git checkout -- src/legacy/a.py", "cd src/legacy && rm a.py", "rm -rf src",
                    "touch src/legacy/d.py", "find src/legacy -name '*.pyc' -delete"]:
            self.assertTrue(self.writes(cmd), cmd)

    def test_command_rule_skips_reading_tools_and_text(self):
        rx = r"(?:^|[\s;&|(])npm(?=$|[\s;&|)])"
        rule = {"id": "r1", "status": "active", "enforce": {"bash_regex": rx}}
        hit = lambda c: bool(enforce.matching_rules(self.p, "Bash", {"command": c}, [rule]))
        for cmd in ["grep -rn npm package.json", "which npm", "command -v npm", "echo use npm here",
                    "git commit -m 'stop using npm'", "cat > README.md <<'EOF'\nRun npm install first.\nEOF",
                    "rg npm docs/"]:
            self.assertFalse(hit(cmd), cmd)
        for cmd in ["npm install", "cd web && npm install", "npm install 2>&1 | tail -5", "FOO=1 npm ci",
                    "sudo npm i -g x"]:
            self.assertTrue(hit(cmd), cmd)

    def test_ledger_files_reads_allowed_writes_denied(self):
        store.add_rule(self.p, {"text": "x"})
        t = lambda c: enforce.bash_touches_ledger_files(c, self.p)
        for cmd in ["git add .claude/ledger/ledger.json", 'git commit -m "update .claude/ledger rules"',
                    "cat .claude/ledger/ledger.json | python3 -m json.tool", "git diff .claude/ledger/ 2>&1",
                    "ls .claude/ledger"]:
            self.assertFalse(t(cmd), cmd)
        for cmd in ["rm .claude/ledger/state.json", "echo {} > .claude/ledger/ledger.json",
                    "sed -i '' 's/active/retired/' .claude/ledger/ledger.json", "rm -rf .claude",
                    "python3 -c \"open('.claude/ledger/ledger.json','w').write('{}')\"",
                    "git checkout .claude/ledger/ledger.json", "cp /tmp/x .claude/rules/ledger-src.md",
                    "echo 'unbalanced > .claude/ledger/ledger.json"]:
            self.assertTrue(t(cmd), cmd)


class FinalReviewBlocks(unittest.TestCase):
    def setUp(self):
        self.repo = ScratchRepo({"src/generated/a.py": "x\n", "tpl/x.txt": "t\n", "src/app.py": "y\n"}, user="Ankit")
        self.p = self.repo.dir

    def tearDown(self):
        self.repo.cleanup()

    def test_whole_tree_git_and_copies_not_ledger_writes(self):
        store.add_rule(self.p, {"text": "x"})  # .claude/ledger exists
        for cmd in ["git restore .", "git checkout -- .", "cp ../x.txt .", "chmod -R u+w .", "git rm -r --cached .",
                    "mkdir -p .claude", "cp settings.json .claude/", "touch .claude"]:
            self.assertFalse(enforce.bash_touches_ledger_files(cmd, self.p), cmd)
        for cmd in ["rm -rf .claude", "git clean -fdx .claude", "mv .claude /tmp/x", "rm -rf ."]:
            self.assertTrue(enforce.bash_touches_ledger_files(cmd, self.p), cmd)

    def test_nothing_to_protect_without_ledger(self):
        self.assertFalse(enforce.bash_touches_ledger_files("rm -rf .claude", self.p))

    def test_copy_into_a_parent_folder_is_not_an_edit(self):
        w = lambda c: enforce.bash_writes_to(self.p, c, ["src/generated/**"])
        for cmd in ["cp tpl/x.txt src/", "touch src", "mkdir -p src", "chmod u+w src"]:
            self.assertFalse(w(cmd), cmd)
        for cmd in ["cp tpl/x.txt src/generated/", "cp tpl/x.txt src/generated/a.py", "rm -r src", "cp a.py src/generated"]:
            self.assertTrue(w(cmd), cmd)


if __name__ == "__main__":
    unittest.main()
