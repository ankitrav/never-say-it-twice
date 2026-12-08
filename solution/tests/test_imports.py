"""Job 6, conservative import: only lines in the person's own CLAUDE.md that name a
backticked command or path in a clear form become enforceable rules. Anything else
is left alone. A wrong block on their machine is worse than a missed one."""
import os
import unittest

from helpers import ScratchRepo, context, decision, reason, run_hook

from ledger import imports, store

CLAUDE_MD = """# Shop

## Conventions
- Use `make test` instead of `npm test`; the Makefile sets the test env.
- Never run `rm -rf build` by hand.
- Don't edit `src/generated/`, it is produced by the codegen script.
- Use pnpm, not npm.
- Never edit files you don't understand.
- Prefer small functions.
- Don't run `deploy.sh` without asking.
"""


class ParseLine(unittest.TestCase):
    def setUp(self):
        self.repo = ScratchRepo({"src/generated/x.ts": "x\n"})
        self.p = self.repo.dir

    def tearDown(self):
        self.repo.cleanup()

    def parse(self, line):
        return imports.parse_line(line, 7, self.p)

    def test_use_x_instead_of_y(self):
        r = self.parse("- Use `make test` instead of `npm test`; the Makefile sets the test env.")
        self.assertEqual(r["enforce"]["instead"], "Use `make test` instead (CLAUDE.md line 7)")
        self.assertRegex("npm test", r["enforce"]["bash_regex"])
        self.assertNotRegex("pnpm test", r["enforce"]["bash_regex"])
        self.assertEqual(r["why"], "the Makefile sets the test env")

    def test_use_x_not_y(self):
        r = self.parse("Use `yarn` not `npm install`")
        self.assertRegex("npm install left-pad", r["enforce"]["bash_regex"])
        self.assertIn("Use `yarn` instead", r["enforce"]["instead"])

    def test_never_run(self):
        r = self.parse("- Never run `rm -rf build` by hand.")
        self.assertRegex("rm -rf build", r["enforce"]["bash_regex"])
        self.assertIn("Don't run `rm -rf build`", r["enforce"]["instead"])
        self.assertIn("line 7", r["enforce"]["instead"])

    def test_dont_edit_path(self):
        r = self.parse("- Don't edit `src/generated/`, it is produced by the codegen script.")
        self.assertEqual(r["enforce"]["edit_glob"], "src/generated/**")
        self.assertIn("Leave `src/generated/` alone", r["enforce"]["instead"])
        self.assertIn("ask the user first", r["enforce"]["instead"])

    def test_vague_lines_not_imported(self):
        for line in ["- Use pnpm, not npm.", "- Never edit files you don't understand.",
                     "- Prefer small functions.", "We never run `npm test` in CI anymore? maybe",
                     "- Use `make` sometimes",
                     # Conditional: a block can't know whether the user asked, so it isn't imported.
                     "- Don't run `deploy.sh` without asking.",
                     "- Never run `npm test` in CI.",
                     "- Don't edit `config/` until the migration lands."]:
            self.assertIsNone(self.parse(line), line)

    def test_ledger_block_lines_ignored(self):
        self.assertEqual(imports.candidate_lines(
            "a\n<!-- ledger:start -->\n- Never run `x`.\n<!-- ledger:end -->\n- Never run `y`.\n"),
            [(5, "- Never run `y`.")])


class ImportFlow(unittest.TestCase):
    def setUp(self):
        self.repo = ScratchRepo({"CLAUDE.md": CLAUDE_MD, "src/generated/x.ts": "x\n"}, user="Ankit")
        self.p = self.repo.dir

    def tearDown(self):
        self.repo.cleanup()

    def start(self, session="s0"):
        return run_hook(self.p, "session_start", {"session_id": session})

    def test_session_start_imports_only_clear_lines(self):
        ctx = context(self.start())
        rules = store.load_ledger(self.p)["rules"]
        self.assertEqual(len(rules), 3)
        self.assertTrue(all(r["origin"] == "import" and r["site"] == "inline" for r in rules))
        self.assertIn("3 rules", ctx)
        # CLAUDE.md itself untouched: imported rules are never rendered into the block.
        self.assertEqual(self.repo.read("CLAUDE.md"), CLAUDE_MD)

    def test_import_is_idempotent(self):
        self.start()
        self.start()
        self.assertEqual(len(store.load_ledger(self.p)["rules"]), 3)

    def test_imported_rule_asks_then_blocks(self):
        self.start()
        cmd = {"session_id": "s1", "tool_name": "Bash", "tool_input": {"command": "npm test"}}
        self.assertEqual(decision(run_hook(self.p, "pre_tool_use", cmd)), "ask")
        out = run_hook(self.p, "pre_tool_use", cmd)
        self.assertEqual(decision(out), "deny")
        self.assertIn("Use `make test` instead (CLAUDE.md line 4)", reason(out))

    def test_imported_path_rule_blocks_edits(self):
        self.start()
        edit = {"session_id": "s1", "tool_name": "Edit",
                "tool_input": {"file_path": os.path.join(self.p, "src/generated/x.ts")}}
        run_hook(self.p, "pre_tool_use", edit)
        self.assertEqual(decision(run_hook(self.p, "pre_tool_use", edit)), "deny")

    def test_line_removed_retires_rule(self):
        self.start()
        self.repo.write("CLAUDE.md", CLAUDE_MD.replace("- Never run `rm -rf build` by hand.\n", ""))
        self.start()
        rules = {r["text"]: r for r in store.load_ledger(self.p)["rules"]}
        gone = rules["Never run `rm -rf build` by hand."]
        self.assertEqual(gone["status"], "retired")
        self.assertIn("no longer in CLAUDE.md", gone["status_reason"])

    def test_no_claude_md_no_files(self):
        os.remove(os.path.join(self.p, "CLAUDE.md"))
        self.start()
        self.assertFalse(self.repo.exists(".claude/ledger"))


class FallbackEnforce(unittest.TestCase):
    """A rule saved by the Stop fallback in a clear form also gets an enforce pattern."""

    def setUp(self):
        self.repo = ScratchRepo({"src/billing/charge.py": "x\n"}, user="Ankit")
        self.p = self.repo.dir

    def tearDown(self):
        self.repo.cleanup()

    def test_dont_touch_path_gets_edit_glob(self):
        run_hook(self.p, "user_prompt_submit", {"session_id": "s1", "prompt":
                 "don't touch src/billing until the redesign is merged, it'll conflict"})
        run_hook(self.p, "stop", {"session_id": "s1"})
        run_hook(self.p, "stop", {"session_id": "s1", "stop_hook_active": True})
        r = store.load_ledger(self.p)["rules"][0]
        self.assertEqual(r["enforce"]["edit_glob"], "src/billing/**")
        self.assertIn("ask the user first", r["enforce"]["instead"])


if __name__ == "__main__":
    unittest.main()
