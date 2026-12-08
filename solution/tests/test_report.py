"""`ledger show` and the /ledger:ledger skill: a read-only report for the person."""
import hashlib
import os
import unittest

from helpers import FAKE_TOKEN, ScratchRepo, run_hook, run_ledger

from ledger import report

PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def digest(path):
    with open(path, "rb") as f:
        return hashlib.sha1(f.read()).hexdigest()


class Show(unittest.TestCase):
    def setUp(self):
        self.repo = ScratchRepo({"CLAUDE.md": "# Demo\n\n- Use npm for everything.\n- Never run `npm publish`; releases go through CI.\n",
                                 "src/billing/a.py": "x\n", "Makefile": "test:\n\techo ok\n"}, user="Demo Person")
        self.p = self.repo.dir
        ok = lambda *a: self.assertEqual(run_ledger(self.p, *a)[0], 0, a)
        ok("add", "--text", "Billing amounts are integer cents", "--why", "float rounding bugs", "--scope", "src/billing/**")
        ok("add", "--text", "Use pnpm, not npm", "--why", "lockfile is pnpm-lock.yaml", "--replaces-line", "3")
        ok("add", "--text", "Back up the db before migrations", "--why", "a bad migration lost data", "--when", "migrating")
        ok("learn", "--failed", "npm test", "--works", "make test", "--why", "Missing script: test")
        ok("add", "--text", "Don't touch src/legacy", "--why", "being deleted", "--until", "date:2026-01-01", "--new")
        run_hook(self.p, "session_start", {"session_id": "s"})  # imports the npm publish line, retires r5

    def tearDown(self):
        self.repo.cleanup()

    def test_groups_and_fields(self):
        code, out = run_ledger(self.p, "show")
        self.assertEqual(code, 0)
        self.assertIn("# Ledger: 5 active rules", out)
        for heading in ["## Everywhere", "## Only in certain folders", "## Only at a certain task or moment",
                        "## Lessons from failed commands", "## Lines from your CLAUDE.md that Ledger enforces",
                        "## No longer applies (1)"]:
            self.assertIn(heading, out)
        self.assertIn("why    float rounding bugs", out)
        self.assertIn("who    Demo Person, ", out)
        self.assertIn("where  `src/billing/**`", out)
        self.assertIn("lives  .claude/rules/ledger-src-billing.md", out)
        self.assertIn('was    CLAUDE.md line 3', out)
        self.assertIn("brought up only when migrating", out)
        self.assertIn("blocks running `npm test`; broken 1 time, next break is denied. Instead: Use `make test`", out)
        self.assertIn("blocks running `npm publish`; broken 0 times, next break asks you first", out)
        self.assertIn("the date 2026-01-01 has come", out)

    def test_one_rule_with_history(self):
        code, out = run_ledger(self.p, "show", "r2")
        self.assertIn("# Ledger rule r2 (active)", out)
        self.assertIn("history", out)
        self.assertIn("no rule r99", run_ledger(self.p, "show", "r99")[1])

    def test_read_only(self):
        files = [os.path.join(self.p, ".claude/ledger", f) for f in ("ledger.json", "state.json")]
        files.append(os.path.join(self.p, "CLAUDE.md"))
        before = [digest(f) for f in files]
        run_ledger(self.p, "show")
        run_ledger(self.p, "show", "--all")
        self.assertEqual(before, [digest(f) for f in files])

    def test_corrupt_ledger_is_reported_not_moved(self):
        path = os.path.join(self.p, ".claude/ledger/ledger.json")
        with open(path, "w") as f:
            f.write("{not json")
        out = report.show(self.p)
        self.assertIn("could not be read", out)
        self.assertTrue(os.path.exists(path))

    def test_empty_project(self):
        empty = ScratchRepo({"README.md": "x\n"})
        try:
            self.assertIn("nothing recorded yet", report.show(empty.dir))
        finally:
            empty.cleanup()

    def test_shows_no_secret(self):
        run_ledger(self.p, "add", "--text", "Rotate the deploy key", "--why", "the old key " + FAKE_TOKEN + " leaked", "--new")
        self.assertNotIn(FAKE_TOKEN, run_ledger(self.p, "show")[1])


class Skill(unittest.TestCase):
    def test_skill_runs_only_the_read_only_report(self):
        with open(os.path.join(PLUGIN, "skills", "ledger", "SKILL.md")) as f:
            text = f.read()
        head = text.split("---")[1]
        self.assertIn("disable-model-invocation: true", head)
        self.assertIn("allowed-tools: Bash(ledger show), Bash(${CLAUDE_PLUGIN_ROOT}/bin/ledger show)", head)
        self.assertIn('!`"${CLAUDE_PLUGIN_ROOT}/bin/ledger" show`', text)
        # What the user types after the command never reaches the shell.
        self.assertNotIn("show $ARGUMENTS`", text)


if __name__ == "__main__":
    unittest.main()
