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
        # Demo dry run: a src/ layout fixed by a setting in front, or by the Makefile.
        f = "python3 -m unittest tests.test_money"
        self.assertTrue(learn.same_purpose(f, "PYTHONPATH=src python3 -m unittest tests.test_money"))
        self.assertTrue(learn.same_purpose(f, "PYTHONPATH=src python3 -m unittest tests.test_money -v"))
        self.assertTrue(learn.same_purpose(f, "make test"))
        self.assertFalse(learn.same_purpose(f, "python3 -m unittest tests.test_money -v"))  # a plain retry
        self.assertFalse(learn.same_purpose(f, "PYTHONPATH=src python3 scripts/seed.py"))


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

    def ok_out(self, cmd, stdout, session="s1"):
        return run_hook(self.p, "post_tool_use", {
            "session_id": session, "tool_name": "Bash", "tool_input": {"command": cmd},
            "tool_response": {"stdout": stdout, "stderr": "", "interrupted": False}})

    def test_src_layout_fixed_by_a_setting_becomes_a_lesson_without_blocking_the_fix(self):
        # Demo dry run (chapter 4): `python3 -m unittest x` fails, the PYTHONPATH form works.
        err = ("Exit code 1\nE\n======\nERROR: test_money (unittest.loader._FailedTest)\n"
               "ImportError: Failed to import test module: test_money\n"
               "ModuleNotFoundError: No module named 'expenses'\n\nFAILED (errors=1)")
        self.assertIsNotNone(self.fail("python3 -m unittest tests.test_money", err))
        # Reading about it is not the fix (real run: `grep -n -i -A3 test README.md` was saved).
        self.assertIsNone(self.ok("grep -n -i -A3 test README.md CLAUDE.md"))
        self.assertIsNone(self.ok("cat Makefile"))
        out = self.ok("PYTHONPATH=src python3 -m unittest tests.test_money -v")
        self.assertIn("Ledger learned", out["systemMessage"])
        self.assertIn("PYTHONPATH=src", context(out))
        # The working form, on another module, stays allowed; the failing form is blocked.
        self.assertNotEqual(decision(self.bash("PYTHONPATH=src python3 -m unittest tests.test_money", "s2")), "deny")
        self.assertNotEqual(decision(self.bash("PYTHONPATH=src python3 -m unittest tests.test_monthly", "s2")), "deny")
        self.assertEqual(decision(self.bash("cd /x && python3 -m unittest tests.test_money", "s2")), "deny")
        self.assertNotEqual(decision(self.bash("make test", "s2")), "deny")
        self.assertEqual(decision(self.bash("python3 -m unittest tests.test_money", "s2")), "deny")

    def test_one_lesson_covers_every_test_module(self):
        # Demo dry run: a lesson per module ("tests.test_money", then "tests.test_models").
        err = "Exit code 1\nModuleNotFoundError: No module named 'expenses'\n\nFAILED (errors=1)"
        self.fail("python3 -m unittest tests.test_money", err)
        out = self.ok("PYTHONPATH=src python3 -m unittest tests.test_money -v")
        r = store.load_ledger(self.p)["rules"][0]
        self.assertEqual(r["text"], "Use `PYTHONPATH=src python3 -m unittest -v <tests>`, "
                                    "not `python3 -m unittest <tests>`")
        self.assertNotIn("test_money", r["text"])
        self.assertIn("test_money", r["why"])  # the reason keeps what really failed
        self.assertFalse([p for p in learn.load_pending(self.p) if not p.get("resolved")])
        # Any other module, or the whole suite, the plain way: denied, with what works.
        for cmd in ("python3 -m unittest tests.test_models", "python3 -m unittest"):
            out = self.bash(cmd, "s3")
            self.assertEqual(decision(out), "deny", cmd)
            self.assertIn("PYTHONPATH=src python3 -m unittest -v <tests>", reason(out))
        self.assertNotEqual(decision(self.bash("PYTHONPATH=src python3 -m unittest tests.test_models", "s3")), "deny")
        # A second failure on another module does not add a second lesson.
        self.fail("python3 -m unittest tests.test_models", err, session="s4")
        self.ok("PYTHONPATH=src python3 -m unittest tests.test_models", session="s4")
        self.assertEqual(len([x for x in store.load_ledger(self.p)["rules"] if x["kind"] == "lesson"]), 1)

    def test_general_lesson_only_for_test_runners(self):
        g = learn.general_lesson
        self.assertEqual(g("pytest tests/test_cart.py::test_total", "python3 -m pytest tests/test_cart.py::test_total"),
                         ("pytest <tests>", "python3 -m pytest <tests>"))
        self.assertEqual(g("npm test -- src/cart.test.js", "make test"), ("npm test -- <tests>", "make test"))
        self.assertEqual(g("node scripts/build.js", "make build"), ("node scripts/build.js", "make build"))
        self.assertEqual(g("python manage.py migrate", "python3 manage.py migrate"),
                         ("python manage.py migrate", "python3 manage.py migrate"))
        self.assertEqual(g("npm test", "make test"), ("npm test", "make test"))

    def test_failure_hidden_by_a_pipe_still_counts(self):
        # scenarios/job4.sh, real run: Claude piped npm test into tail, so the call exited 0.
        out = 'npm error Missing script: "test"\nnpm error\nnpm error To see a list of scripts, run:\nnpm error   npm run'
        ctx = context(self.ok_out('cat package.json; npm test 2>&1 | tail -50', '{\n  "name": "toy"\n}\n' + out))
        self.assertIn("ledger learn", ctx)
        self.assertEqual(store._read_json(self.p, "pending.json", [])[0]["command"], "npm test")
        res = self.ok_out("make test 2>&1 | tail -30", "Ran 1 test in 0.000s\n\nOK")
        self.assertIn("Ledger learned", res["systemMessage"])
        r = store.load_ledger(self.p)["rules"][0]
        self.assertEqual(r["text"], "Use `make test`, not `npm test`")
        self.assertIn('Missing script: "test"', r["why"])  # the error line, not the first line of output
        self.assertEqual(decision(self.bash("npm test 2>&1 | tail -5")), "deny")

    def test_output_that_only_mentions_an_error_is_not_a_failure(self):
        for cmd, stdout in [('grep -rn "command not found" docs/', 'docs/faq.md:3: bash: foo: command not found'),
                            ("cat notes.md", 'npm error Missing script: "test"'),
                            ("make test", "test_cli ... ok\nchecks that 'No such file or directory' is handled ... ok")]:
            self.assertIsNone(self.ok_out(cmd, stdout))
        self.assertFalse(self.repo.exists(".claude/ledger/pending.json"))

    def test_core_command(self):
        for cmd, core in [("npm test 2>&1 | tail -50", "npm test"), ("cd api && npm test", "npm test"),
                          ("make test >/dev/null 2>&1", "make test"), ("npm test | grep -v warn | head", "npm test")]:
            self.assertEqual(learn.failing_segment(cmd, 'npm error Missing script: "test"' if "npm" in cmd
                                                   else "make: *** No rule to make target 'test'"), core, cmd)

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



class FinalReview(unittest.TestCase):
    def setUp(self):
        self.repo = ScratchRepo({".env": "DB_PASSWORD=Tr0ub4dor.3x\n", "package.json": json.dumps({"scripts": {"test": "jest"}})},
                                user="Ankit")
        self.p = self.repo.dir

    def tearDown(self):
        self.repo.cleanup()

    def test_password_in_a_failed_command_never_kept_or_shown(self):
        outs = [run_hook(self.p, "post_tool_use_failure", {
            "session_id": "s", "tool_name": "Bash", "tool_input": {"command": "mysql -uroot -pTr0ub4dor.3x app"},
            "error": "Exit code 127\nbash: mysql: command not found"})]
        outs.append(run_hook(self.p, "post_tool_use", {
            "session_id": "s", "tool_name": "Bash", "tool_input": {"command": "mariadb -uroot -pTr0ub4dor.3x app"},
            "tool_response": {"stdout": "ok", "stderr": ""}}))
        run_ledger(self.p, "learn", "--failed", "httpie -a admin:Tr0ub4dor.3x x", "--works", "http -a x", "--why", "y")
        self.assertNotIn("Tr0ub4dor", self.repo.all_written_text())
        self.assertNotIn("Tr0ub4dor", json.dumps(outs))

    def test_test_failing_on_a_relative_import_is_not_a_lesson(self):
        err = "Exit code 1\nCannot find module './pricing' from 'src/cart.test.js'"
        out = run_hook(self.p, "post_tool_use_failure", {"session_id": "s", "tool_name": "Bash",
                                                         "tool_input": {"command": "npm test"}, "error": err})
        self.assertIsNone(out)
        run_hook(self.p, "post_tool_use", {"session_id": "s", "tool_name": "Bash",
                                           "tool_input": {"command": "npx jest src/cart.test.js"},
                                           "tool_response": {"stdout": "PASS", "stderr": ""}})
        self.assertEqual(store.load_ledger(self.p)["rules"], [])

    def test_prompt_echo_hides_env_values(self):
        out = run_hook(self.p, "user_prompt_submit", {"session_id": "s", "prompt":
                       "From now on log in with Tr0ub4dor.3x for the staging db."})
        self.assertNotIn("Tr0ub4dor", json.dumps(out))


if __name__ == "__main__":
    unittest.main()
