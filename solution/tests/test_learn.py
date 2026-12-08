"""Job 4: when a command fails because the project works differently, remember what
works, so the next session does not fail the same way."""
import json
import unittest

from helpers import FAKE_TOKEN, ScratchRepo, context, decision, reason, run_hook, run_ledger

from ledger import learn, store

MISSING_SCRIPT = 'Exit code 1\nnpm ERR! Missing script: "test"\nnpm ERR! To see a list of scripts, run:\n  npm run'
TESTS_FAILED = "Exit code 1\nFAILED tests/test_cart.py::test_total - assert 3 == 4\n1 failed, 12 passed"


class Classify(unittest.TestCase):
    def test_wrong_way_failures(self):
        for err in [MISSING_SCRIPT, "Exit code 127\nbash: python: command not found",
                    "Exit code 2\nmake: *** No rule to make target 'check'.  Stop.",
                    "Exit code 1\nerror: unrecognized arguments: --fast",
                    "Exit code 1\ngit: 'pushh' is not a git command. See 'git --help'.",
                    "Exit code 1\nError: Cannot find module '/app/scripts/seed.js'"]:
            self.assertTrue(learn.wrong_way(err), err)

    def test_real_failures_are_not_lessons(self):
        for err in [TESTS_FAILED, "Exit code 1\nTypeError: x is undefined\n    at cart.js:12",
                    "Exit code 1\nerror TS2322: Type 'string' is not assignable to type 'number'."]:
            self.assertFalse(learn.wrong_way(err), err)

    def test_same_purpose(self):
        self.assertTrue(learn.same_purpose("npm test", "make test"))
        self.assertTrue(learn.same_purpose("pytest -q", "python3 -m pytest -q"))
        self.assertTrue(learn.same_purpose("python manage.py migrate", "python3 manage.py migrate"))
        self.assertTrue(learn.same_purpose("npm install", "pnpm install"))
        self.assertFalse(learn.same_purpose("npm test", "npm run build"))
        self.assertFalse(learn.same_purpose("npm test", "ls -la"))


class Flow(unittest.TestCase):
    def setUp(self):
        self.repo = ScratchRepo({"Makefile": "test:\n\techo ok\n", "package.json": json.dumps({"scripts": {}})},
                                user="Ankit")
        self.p = self.repo.dir

    def tearDown(self):
        self.repo.cleanup()

    def fail(self, cmd, err, session="s1", interrupt=False):
        return run_hook(self.p, "post_tool_use_failure", {
            "session_id": session, "tool_name": "Bash", "tool_input": {"command": cmd},
            "error": err, "is_interrupt": interrupt})

    def ok(self, cmd, session="s1"):
        return run_hook(self.p, "post_tool_use", {
            "session_id": session, "tool_name": "Bash", "tool_input": {"command": cmd},
            "tool_response": {"stdout": "ok", "stderr": "", "interrupted": False}})

    def bash(self, cmd, session="s2"):
        return run_hook(self.p, "pre_tool_use", {"session_id": session, "tool_name": "Bash",
                                                 "tool_input": {"command": cmd}})

    def test_wrong_way_failure_is_noted(self):
        ctx = context(self.fail("npm test", MISSING_SCRIPT))
        self.assertIn("ledger learn", ctx)
        self.assertIn("If it is denied, don't retry", ctx)
        pending = store._read_json(self.p, "pending.json", [])
        self.assertEqual(pending[0]["command"], "npm test")

    def test_ordinary_failures_ignored(self):
        self.assertIsNone(self.fail("make test", TESTS_FAILED))
        self.assertIsNone(self.fail("npm test", MISSING_SCRIPT, interrupt=True))
        self.assertFalse(self.repo.exists(".claude/ledger/pending.json"))

    def test_failure_then_working_command_becomes_a_lesson(self):
        self.fail("npm test", MISSING_SCRIPT)
        out = self.ok("make test")
        self.assertIn("Ledger learned", out["systemMessage"])
        self.assertIn("make test", context(out))
        r = store.load_ledger(self.p)["rules"][0]
        self.assertEqual(r["kind"], "lesson")
        self.assertIn("make test", r["text"])
        self.assertIn("npm test", r["text"])
        self.assertIn("Missing script", r["why"])
        self.assertIn("`make test`", self.repo.read("CLAUDE.md"))  # rendered: native recall next session
        # Next session: the known-bad command is denied straight away, with what works.
        out = self.bash("npm test")
        self.assertEqual(decision(out), "deny")
        self.assertIn("Use `make test` instead", reason(out))
        self.assertIsNone(self.bash("make test"))

    def test_unrelated_success_is_not_paired(self):
        self.fail("npm test", MISSING_SCRIPT)
        self.assertIsNone(self.ok("ls -la"))
        self.assertEqual(store.load_ledger(self.p)["rules"], [])

    def test_pairing_is_per_session(self):
        self.fail("npm test", MISSING_SCRIPT, session="a")
        self.assertIsNone(self.ok("make test", session="b"))

    def test_ledger_learn_cli(self):
        self.fail("npm test", MISSING_SCRIPT)
        code, out = run_ledger(self.p, "learn", "--failed", "npm test", "--works", "make test",
                               "--why", "there is no npm test script; the Makefile runs the suite")
        self.assertEqual(code, 0, out)
        self.assertEqual(store._read_json(self.p, "pending.json", [])[0].get("resolved"), True)
        self.assertEqual(decision(self.bash("npm test")), "deny")
        # A later success is not paired again into a duplicate.
        self.assertIsNone(self.ok("make test"))
        self.assertEqual(len(store.load_ledger(self.p)["rules"]), 1)

    def test_same_failure_in_two_sessions_saved_as_lesson(self):
        self.fail("npm run seed", 'Exit code 1\nnpm ERR! Missing script: "seed"', session="a")
        self.fail("npm run seed", 'Exit code 1\nnpm ERR! Missing script: "seed"', session="b")
        rules = store.load_ledger(self.p)["rules"]
        self.assertEqual(len(rules), 1)
        self.assertIn("npm run seed", rules[0]["text"])
        self.assertIsNone(rules[0].get("enforce"))  # no known alternative: shown, not blocked
        ctx = context(run_hook(self.p, "session_start", {"session_id": "c"}))
        self.assertIn("npm run seed", ctx)

    def test_secret_in_failure_never_stored(self):
        self.fail("deploy --token " + FAKE_TOKEN, "Exit code 127\ndeploy: command not found " + FAKE_TOKEN)
        self.assertNotIn(FAKE_TOKEN, self.repo.all_written_text())


if __name__ == "__main__":
    unittest.main()
