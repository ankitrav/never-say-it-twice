"""Job 5: replace an outdated line instead of adding a contradicting one. Short
files, no duplicates, one rule in one place."""
import os
import unittest

from helpers import ScratchRepo, context, run_hook, run_ledger

from ledger import checks, render, store

MD = "# Shop\n\n- Use npm for everything.\n- Keep functions small.\n* Deploy from main only.\n"


class ReplaceLine(unittest.TestCase):
    def setUp(self):
        self.repo = ScratchRepo({"CLAUDE.md": MD}, user="Ankit")
        self.p = self.repo.dir

    def tearDown(self):
        self.repo.cleanup()

    def test_similar_line_stops_add_and_points_at_it(self):
        code, out = run_ledger(self.p, "add", "--text", "Use pnpm, not npm", "--why", "lockfile is pnpm-lock.yaml")
        self.assertEqual(code, 3, out)
        self.assertIn("CLAUDE.md line 3", out)
        self.assertIn("--replaces-line 3", out)
        self.assertEqual(self.repo.read("CLAUDE.md"), MD)
        self.assertFalse(self.repo.exists(".claude/ledger/ledger.json"))

    def test_replaces_line_rewrites_one_line_in_place(self):
        code, out = run_ledger(self.p, "add", "--text", "Use pnpm, not npm", "--why", "lockfile is pnpm-lock.yaml",
                               "--replaces-line", "3")
        self.assertEqual(code, 0, out)
        new = self.repo.read("CLAUDE.md").splitlines()
        old = MD.splitlines()
        self.assertEqual(len(new), len(old))
        self.assertEqual([i for i in range(len(old)) if old[i] != new[i]], [2])  # exactly one line changed
        self.assertTrue(new[2].startswith("- Use pnpm, not npm. Why: lockfile is pnpm-lock.yaml. (Ankit, "))
        self.assertNotIn(render.START, self.repo.read("CLAUDE.md"))  # no block: one rule, one place
        self.assertEqual(sum("npm" in l for l in new), 1)
        r = store.load_ledger(self.p)["rules"][0]
        self.assertEqual(r["site"], "inline")
        self.assertEqual(r["replaced_lines"][0]["text"], "- Use npm for everything.")
        self.assertEqual(r["replaced_lines"][0]["line"], 3)

    def test_list_marker_kept(self):
        run_ledger(self.p, "add", "--text", "Deploy from the release branch", "--replaces-line", "5")
        self.assertTrue(self.repo.read("CLAUDE.md").splitlines()[4].startswith("* Deploy from the release branch."))

    def test_bad_line_numbers_refused(self):
        for n in ["99", "1", "2"]:  # out of range, a heading, an empty line
            code, out = run_ledger(self.p, "add", "--text", "x", "--replaces-line", n)
            self.assertEqual(code, 2, n + out)
        self.assertEqual(self.repo.read("CLAUDE.md"), MD)

    def test_prompt_context_points_at_the_line(self):
        ctx = context(run_hook(self.p, "user_prompt_submit", {"session_id": "s", "prompt":
                               "from now on we use pnpm instead of npm"}))
        self.assertIn("CLAUDE.md line 3", ctx)
        self.assertIn("--replaces-line 3", ctx)

    def test_person_removing_the_line_retires_the_rule(self):
        run_ledger(self.p, "add", "--text", "Use pnpm, not npm", "--replaces-line", "3")
        md = self.repo.read("CLAUDE.md").splitlines()
        self.repo.write("CLAUDE.md", "\n".join(md[:2] + md[3:]) + "\n")
        checks.run(self.p)
        r = store.load_ledger(self.p)["rules"][0]
        self.assertEqual(r["status"], "retired")
        self.assertIn("no longer in CLAUDE.md", r["status_reason"])


class OnePlace(unittest.TestCase):
    def setUp(self):
        self.repo = ScratchRepo({"CLAUDE.md": MD}, user="Ankit")
        self.p = self.repo.dir

    def tearDown(self):
        self.repo.cleanup()

    def test_block_copy_of_a_persons_line_is_dropped(self):
        store.add_rule(self.p, {"text": "Keep functions small"})
        render.render(self.p)
        self.assertIn(render.START, self.repo.read("CLAUDE.md"))
        report = checks.run(self.p)
        self.assertEqual(self.repo.read("CLAUDE.md"), MD)
        self.assertEqual(report["deduped"][0]["id"], "r1")
        self.assertEqual(store.load_ledger(self.p)["rules"][0]["site"], "inline")

    def test_a_rule_replacing_a_line_is_not_deduped_onto_it(self):
        run_ledger(self.p, "add", "--text", "Use pnpm, not npm", "--new")
        checks.run(self.p)
        r = [x for x in store.load_ledger(self.p)["rules"] if "pnpm" in x["text"]][0]
        self.assertEqual(r["site"], "block")
        self.assertIn("Use pnpm, not npm", self.repo.read("CLAUDE.md"))

    def test_render_never_changes_the_persons_text(self):
        sha = "9f86d081884c7d659a2feaa0c55ad015a3bf4f1b"
        self.repo.write("CLAUDE.md", MD + "- Pinned to commit " + sha + ".\n")
        store.add_rule(self.p, {"text": "Run make lint"})
        render.render(self.p)
        self.assertIn(sha, self.repo.read("CLAUDE.md"))

    def test_fallback_rule_marks_the_line_it_replaces(self):
        run_hook(self.p, "user_prompt_submit", {"session_id": "s", "prompt": "from now on we use pnpm instead of npm"})
        run_hook(self.p, "stop", {"session_id": "s"})
        run_hook(self.p, "stop", {"session_id": "s", "stop_hook_active": True})
        r = store.load_ledger(self.p)["rules"][0]
        self.assertEqual(r["supersedes_line"]["line"], 3)
        ctx = context(run_hook(self.p, "session_start", {"session_id": "t"}))
        self.assertIn("replaces CLAUDE.md line 3", ctx)
        self.assertIn("this newer rule wins", ctx)
        self.assertEqual(self.repo.read("CLAUDE.md"), MD)  # the person's file is not edited blindly

    def test_longer_wording_still_finds_the_line(self):
        # scenarios/job5.sh, verbatim: more words than the line, so plain overlap is too low.
        prompt = "From now on we use pnpm instead of npm, the lockfile is pnpm-lock.yaml. Just confirm, nothing else to do."
        ctx = context(run_hook(self.p, "user_prompt_submit", {"session_id": "s", "prompt": prompt}))
        self.assertIn("--replaces-line 3", ctx)
        run_hook(self.p, "stop", {"session_id": "s"})
        run_hook(self.p, "stop", {"session_id": "s", "stop_hook_active": True})
        self.assertEqual(store.load_ledger(self.p)["rules"][0]["supersedes_line"]["line"], 3)

    def test_replaced_term_forms(self):
        from ledger import match
        for text in ["switch from npm to pnpm", "pnpm, not npm", "use pnpm rather than npm",
                     "no more npm, we use pnpm now"]:
            lines = match.similar_lines(text, self.p)
            self.assertTrue(lines and lines[0]["line"] == 3, text)
        self.assertEqual(match.similar_lines("use ruff instead of flake8", self.p), [])



class DedupOnlyTheSame(unittest.TestCase):
    def test_new_rule_is_not_folded_onto_an_older_contradicting_line(self):
        repo = ScratchRepo({"CLAUDE.md": "# P\n\n- Run tests with `npm test` before every commit.\n"}, user="Ankit")
        try:
            run_ledger(repo.dir, "add", "--new", "--text", "Run tests with `make test` before every commit, not npm test")
            report = checks.run(repo.dir)
            self.assertEqual(report["deduped"], [])
            self.assertIn("make test", repo.read("CLAUDE.md"))
            run_ledger(repo.dir, "add", "--new", "--text", "Run tests with `npm test` before every commit")
            self.assertEqual([r["id"] for r in checks.run(repo.dir)["deduped"]], ["r2"])
        finally:
            repo.cleanup()


if __name__ == "__main__":
    unittest.main()
