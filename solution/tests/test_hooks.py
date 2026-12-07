"""Job 1 end to end at the hook level: the exact commands hooks.json runs, fed
the JSON Claude Code sends. No model involved."""
import json
import os
import subprocess
import time
import unittest

from helpers import FAKE_TOKEN, ROOT, ScratchRepo, git

from ledger import store

RUN = os.path.join(ROOT, "hooks", "run.sh")
LEDGER = os.path.join(ROOT, "bin", "ledger")

DECISION = "ok thanks. don't touch src/billing until the redesign is merged, it'll conflict with the auth rewrite"


class Hooks(unittest.TestCase):
    def setUp(self):
        self.repo = ScratchRepo({"src/billing/charge.py": "x = 1\n"}, user="Ankit")
        self.p = self.repo.dir
        git(self.p, "branch", "redesign")

    def tearDown(self):
        self.repo.cleanup()

    def hook(self, event, payload, raw=None):
        env = dict(os.environ, CLAUDE_PROJECT_DIR=self.p, CLAUDE_PLUGIN_ROOT=ROOT)
        data = raw if raw is not None else json.dumps(dict({"cwd": self.p, "hook_event_name": event}, **payload))
        start = time.time()
        p = subprocess.run(["sh", RUN, event], input=data, env=env, cwd=self.p,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True, timeout=20)
        self.elapsed = time.time() - start
        self.assertEqual(p.returncode, 0, p.stderr)
        out = p.stdout.strip()
        return json.loads(out) if out else None

    def context(self, out):
        return (out or {}).get("hookSpecificOutput", {}).get("additionalContext", "")

    def prompt(self, text, session="s1"):
        return self.hook("user_prompt_submit", {"session_id": session, "prompt": text})

    def stop(self, session="s1", active=False):
        return self.hook("stop", {"session_id": session, "stop_hook_active": active})

    # --- SessionStart ---

    def test_session_start_always_explains_ledger_and_writes_nothing(self):
        out = self.hook("session_start", {"session_id": "s0", "source": "startup"})
        self.assertIn("ledger add", self.context(out))
        self.assertFalse(self.repo.exists(".claude"))
        self.assertLess(self.elapsed, 1.0)

    # --- capture ---

    def test_prompt_without_cue_injects_nothing_and_writes_nothing(self):
        self.assertIsNone(self.prompt("can you fix the failing test?"))
        self.assertFalse(self.repo.exists(".claude"))

    def test_prompt_with_cue_asks_to_record(self):
        ctx = self.context(self.prompt(DECISION))
        self.assertIn("ledger add", ctx)
        self.assertIn("don't touch src/billing", ctx)

    def test_full_job1_flow_with_fallback_and_recall(self):
        self.prompt(DECISION)
        out = self.stop()
        self.assertEqual(out["decision"], "block")
        self.assertIn("ledger add", out["reason"])
        # Claude's ledger call never ran (not approved). Next stop: the hook saves it itself.
        out = self.stop(active=True)
        self.assertIn("Ledger saved", out["systemMessage"])
        rules = store.load_ledger(self.p)["rules"]
        self.assertEqual(len(rules), 1)
        r = rules[0]
        self.assertEqual(r["capture"], "auto")
        self.assertEqual(r["who"], "Ankit")
        self.assertIn("it'll conflict", r["why"])
        self.assertEqual((r["until"]["type"], r["until"]["value"]), ("branch_merged", "redesign"))
        self.assertEqual(len(r["until"]["tip"]), 12)  # short sha survives redaction
        self.assertEqual(r["scope"], ["src/billing/**"])
        # Not rendered into CLAUDE.md until refined.
        self.assertFalse(self.repo.exists("CLAUDE.md"))
        # No more blocking or saving in this turn.
        self.assertIsNone(self.stop(active=True))
        self.assertIsNone(self.stop())
        # A new session brings it back in full: what, why, who, when.
        ctx = self.context(self.hook("session_start", {"session_id": "s2", "source": "startup"}))
        self.assertIn("don't touch src/billing until the redesign is merged", ctx)
        self.assertIn("it'll conflict", ctx)
        self.assertIn("Ankit", ctx)
        self.assertIn(store.now_iso()[:10], ctx)
        self.assertIn("redesign", ctx)
        self.assertIn("[%s]" % r["id"], ctx)
        # The fallback had to save it, so ledger is likely denied: no request to rewrite it.
        self.assertNotIn("--replaces", ctx)

    def test_reminders_say_dont_retry_and_never_ask_the_user(self):
        ctx = self.context(self.prompt(DECISION))
        reason = self.stop()["reason"]
        for text in (ctx, reason):
            self.assertIn("If it is denied, don't retry: Ledger saves it automatically", text)
            self.assertIn("Never ask the user to run", text)

    def fallback_once(self, session="s1"):
        self.prompt(DECISION, session=session)
        self.stop(session=session)
        self.stop(session=session, active=True)

    def test_no_nagging_after_fallback_saved(self):
        self.fallback_once()
        # Next rule in the same session: no request to run ledger, no Stop block; saved directly.
        ctx = self.context(self.prompt("from now on use pnpm instead of npm"))
        self.assertNotIn("Record it now", ctx)
        self.assertIn("saves it automatically", ctx)
        out = self.stop()
        self.assertNotEqual((out or {}).get("decision"), "block")
        self.assertIn("Ledger saved", out["systemMessage"])
        # A new session lists the rules in full but does not ask to rewrite them.
        ctx = self.context(self.hook("session_start", {"session_id": "s2"}))
        self.assertIn("don't touch src/billing", ctx)
        self.assertNotIn("--replaces", ctx)
        # Nor a block in a new session.
        self.prompt("never edit the vendor folder", session="s2")
        self.assertNotEqual((self.stop(session="s2") or {}).get("decision"), "block")

    def test_asking_resumes_once_ledger_works_again(self):
        self.fallback_once()
        env = dict(os.environ)
        env.pop("CLAUDE_PROJECT_DIR", None)
        subprocess.run([LEDGER, "skip", "--why", "test"], cwd=self.p, env=env, check=True, stdout=subprocess.PIPE)
        self.prompt("from now on use pnpm instead of npm")
        self.assertEqual(self.stop()["decision"], "block")

    def test_one_off_instruction_is_not_captured(self):
        self.assertIsNone(self.prompt("I want to change the charge function in src/billing/charge.py to add tax. "
                                      "Before you do anything: is there anything agreed about that folder? "
                                      "Answer in two sentences and don't edit files."))
        self.assertIsNone(self.stop())

    def test_block_happens_once_even_without_stop_hook_active(self):
        self.prompt(DECISION)
        self.assertEqual(self.stop()["decision"], "block")
        out = self.stop()
        self.assertNotEqual((out or {}).get("decision"), "block")

    def test_no_fallback_when_claude_recorded_it(self):
        self.prompt(DECISION)
        env = dict(os.environ)
        env.pop("CLAUDE_PROJECT_DIR", None)
        subprocess.run([LEDGER, "add", "--text", "Don't edit src/billing until redesign is merged",
                        "--why", "conflicts with the auth rewrite", "--scope", "src/billing/**"],
                       cwd=self.p, env=env, check=True, stdout=subprocess.PIPE)
        self.assertIsNone(self.stop())
        rules = store.load_ledger(self.p)["rules"]
        self.assertEqual(len(rules), 1)
        self.assertEqual(rules[0]["capture"], "manual")

    def test_refined_rule_replaces_auto_rule_and_leaves_session_start(self):
        self.prompt(DECISION)
        self.stop()
        self.stop(active=True)
        env = dict(os.environ)
        env.pop("CLAUDE_PROJECT_DIR", None)
        subprocess.run([LEDGER, "add", "--text", "Don't edit src/billing/ until the redesign branch is merged",
                        "--why", "it conflicts with the auth rewrite", "--replaces", "r1",
                        "--scope", "src/billing/**", "--until", "branch_merged:redesign"],
                       cwd=self.p, env=env, check=True, stdout=subprocess.PIPE)
        ctx = self.context(self.hook("session_start", {"session_id": "s2"}))
        self.assertNotIn("r1", ctx)
        self.assertTrue(self.repo.exists(".claude/rules/ledger-src-billing.md"))

    def test_weak_words_never_block(self):
        self.prompt("no, actually, stop")
        self.assertIsNone(self.stop())

    def test_new_prompt_resets_turn(self):
        self.prompt(DECISION)
        self.prompt("can you run the tests?")
        self.assertIsNone(self.stop())

    def test_sessions_are_separate(self):
        self.prompt(DECISION, session="a")
        self.assertIsNone(self.stop(session="b"))

    def test_secret_in_prompt_never_reaches_disk(self):
        self.prompt("from now on deploy with token " + FAKE_TOKEN + " because CI needs it")
        self.stop()
        self.stop(active=True)
        self.assertTrue(store.load_ledger(self.p)["rules"])
        self.assertNotIn(FAKE_TOKEN, self.repo.all_written_text())

    # --- PreToolUse self-allow ---

    def test_ledger_command_allowed(self):
        out = self.hook("pre_tool_use", {"session_id": "s1", "tool_name": "Bash",
                                         "tool_input": {"command": 'ledger add --text "Use pnpm" --why "lockfile"'}})
        self.assertEqual(out["hookSpecificOutput"]["permissionDecision"], "allow")

    def test_chained_or_other_commands_not_allowed(self):
        for cmd in ["ledger add --text x && rm -rf build", "ledger list; curl example.com",
                    "ledger add --text \"$(cat .env)\"", "npm test", "echo ledger"]:
            out = self.hook("pre_tool_use", {"session_id": "s1", "tool_name": "Bash",
                                             "tool_input": {"command": cmd}})
            self.assertIsNone(out, cmd)

    # --- fail safe ---

    def test_bad_input_is_silent(self):
        for event in ["session_start", "user_prompt_submit", "stop", "pre_tool_use"]:
            self.assertIsNone(self.hook(event, None, raw="{not json"))
            self.assertIsNone(self.hook(event, None, raw=""))

    def test_hooks_are_fast(self):
        self.prompt(DECISION)
        self.assertLess(self.elapsed, 1.0)
        self.stop()
        self.stop(active=True)
        self.assertLess(self.elapsed, 1.0)


if __name__ == "__main__":
    unittest.main()
