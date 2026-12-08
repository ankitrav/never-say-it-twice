"""The person's CLAUDE.md as it really is: Windows line endings, odd characters, a
missing final newline, a file that is not UTF-8. Ledger keeps every byte of theirs.
Found by an independent review."""
import os
import unittest

from helpers import ScratchRepo, context, run_hook, run_ledger

from ledger import match, store


class Files(unittest.TestCase):
    def setUp(self):
        self.repo = ScratchRepo({"README.md": "x\n"}, user="Ankit")
        self.p = self.repo.dir
        self.md = os.path.join(self.p, "CLAUDE.md")

    def tearDown(self):
        self.repo.cleanup()

    def put(self, data):
        with open(self.md, "wb") as f:
            f.write(data)

    def get(self):
        with open(self.md, "rb") as f:
            return f.read()

    def test_crlf_file_keeps_its_line_endings(self):
        mine = b"# P\r\n\r\n- Keep PRs small.\r\n- Use npm for everything.\r\n"
        self.put(mine)
        self.assertEqual(run_ledger(self.p, "add", "--text", "Never push on Fridays", "--why", "x", "--new")[0], 0)
        out = self.get()
        self.assertTrue(out.startswith(mine), out)
        self.assertNotIn(b"\n", out.replace(b"\r\n", b""))  # every line ends the file's way
        code, _ = run_ledger(self.p, "add", "--text", "Use pnpm, not npm", "--replaces-line", "4")
        self.assertEqual(code, 0)
        out = self.get()
        self.assertTrue(out.startswith(b"# P\r\n\r\n- Keep PRs small.\r\n- Use pnpm, not npm. "), out)
        self.assertNotIn(b"\n", out.replace(b"\r\n", b""))

    def test_line_numbers_agree_with_replaces_line(self):
        self.put("# P\n\n- Page one\x0cstill line three.\n- Use npm for everything.\n".encode())
        lines = match.similar_lines("use pnpm instead of npm", self.p)
        self.assertEqual(lines[0]["line"], 4)
        self.assertEqual(run_ledger(self.p, "add", "--text", "Use pnpm, not npm", "--replaces-line", "4")[0], 0)
        out = self.get().decode()
        self.assertIn("- Page one\x0cstill line three.\n", out)
        self.assertNotIn("Use npm for everything", out)

    def test_file_without_final_newline_kept_as_prefix(self):
        mine = b"# P\n\n- Keep PRs small."
        self.put(mine)
        run_ledger(self.p, "add", "--text", "Never push on Fridays", "--why", "x", "--new")
        self.assertTrue(self.get().startswith(mine + b"\n"))

    def test_extra_blank_lines_at_the_end_kept(self):
        mine = b"# P\n\n- Keep PRs small.\n\n\n"
        self.put(mine)
        run_ledger(self.p, "add", "--text", "Never push on Fridays", "--why", "x", "--new")
        self.assertTrue(self.get().startswith(mine))

    def test_not_utf8_file_is_never_rewritten_and_ledger_keeps_working(self):
        mine = b"# Caf\xe9\n\n- Use npm for everything.\n- Never run `npm publish`.\n"
        self.put(mine)
        code, out = run_ledger(self.p, "add", "--text", "Never push on Fridays", "--why", "nobody is around", "--new")
        self.assertEqual(code, 0, out)
        self.assertEqual(self.get(), mine)
        self.assertIn("not UTF-8", out)
        ctx = context(run_hook(self.p, "session_start", {"session_id": "s"}))
        self.assertIn("Never push on Fridays", ctx)  # recall still works, from ledger.json
        self.assertEqual(self.get(), mine)
        self.assertEqual(run_ledger(self.p, "add", "--text", "x", "--replaces-line", "3")[0], 2)
        out = run_hook(self.p, "user_prompt_submit", {"session_id": "s", "prompt": "from now on use pnpm"})
        self.assertIn("pnpm", context(out))
        edit = {"session_id": "s", "tool_name": "Edit", "tool_input": {"file_path": self.md, "old_string": "npm",
                                                                       "new_string": "pnpm"}}
        run_hook(self.p, "pre_tool_use", edit)  # must not crash
        self.assertEqual(self.get(), mine)


class BlockRemoval(unittest.TestCase):
    def test_last_rule_retired_gives_back_the_persons_file_exactly(self):
        for mine in [b"# P\n\n- Keep PRs small.\n", b"# P\n\n- Keep PRs small.\n\n\n", b"# P\r\n- Small PRs.\r\n"]:
            repo = ScratchRepo({"README.md": "x\n"}, user="Ankit")
            try:
                md = os.path.join(repo.dir, "CLAUDE.md")
                with open(md, "wb") as f:
                    f.write(mine)
                run_ledger(repo.dir, "add", "--text", "Never push on Fridays", "--why", "x", "--new")
                from ledger import render
                data = store.load_ledger(repo.dir)
                data["rules"][0]["status"] = "retired"
                store.save_ledger(repo.dir, data)
                render.render(repo.dir)
                with open(md, "rb") as f:
                    self.assertEqual(f.read(), mine)
            finally:
                repo.cleanup()


if __name__ == "__main__":
    unittest.main()
