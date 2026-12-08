import json
import os
import time
import unittest

from helpers import FAKE_TOKEN, ScratchRepo, git

from ledger import store


class StoreTest(unittest.TestCase):
    def setUp(self):
        self.repo = ScratchRepo()
        self.p = self.repo.dir

    def tearDown(self):
        self.repo.cleanup()

    def test_empty_ledger(self):
        data = store.load_ledger(self.p)
        self.assertEqual(data["rules"], [])

    def test_add_rule_assigns_id_and_provenance(self):
        r = store.add_rule(self.p, {"text": "Use make test", "why": "the Makefile sets env"})
        self.assertEqual(r["id"], "r1")
        self.assertEqual(r["who"], "Test Person")
        self.assertTrue(r["when"].endswith("Z"))
        self.assertEqual(r["status"], "active")
        r2 = store.add_rule(self.p, {"text": "Second"})
        self.assertEqual(r2["id"], "r2")
        self.assertEqual([x["id"] for x in store.load_ledger(self.p)["rules"]], ["r1", "r2"])

    def test_who_override(self):
        r = store.add_rule(self.p, {"text": "x", "who": "Maria"})
        self.assertEqual(r["who"], "Maria")

    def test_secret_never_reaches_disk(self):
        store.add_rule(self.p, {"text": "deploy with " + FAKE_TOKEN, "why": "token " + FAKE_TOKEN})
        store.save_state(self.p, {"turns": {"s": {"prompt": "my key is " + FAKE_TOKEN}}})
        self.assertNotIn(FAKE_TOKEN, self.repo.all_written_text())

    def test_env_value_never_reaches_disk(self):
        secret = "Zq81" + "mmPw0" + "rT55x"
        self.repo.write(".env", "PAYMENT_SECRET=" + secret + "\n")
        store.add_rule(self.p, {"text": "the payment secret is " + secret})
        self.assertNotIn(secret, self.repo.all_written_text())

    def test_volatile_files_are_gitignored(self):
        store.add_rule(self.p, {"text": "a rule"})          # ledger.json + ledger.lock
        store.save_state(self.p, {"x": 1})                 # state.json
        store.log_error(self.p, "test", ValueError("boom"))  # errors.log
        self.repo.write(".claude/ledger/pending.json", "[]")
        self.repo.write(".claude/ledger/ledger.json.bad-20261207T000000Z", "{")
        self.assertTrue(self.repo.exists(".claude/ledger/errors.log"))
        out = git(self.p, "status", "--porcelain", "--untracked-files=all")
        visible = sorted(line[3:] for line in out.splitlines())
        self.assertEqual(visible, [".claude/ledger/.gitignore", ".claude/ledger/ledger.json"])

    def test_corrupt_ledger_is_kept_aside_not_lost(self):
        os.makedirs(os.path.join(self.p, ".claude", "ledger"))
        self.repo.write(".claude/ledger/ledger.json", "{not json")
        data = store.load_ledger(self.p)
        self.assertEqual(data["rules"], [])
        leftovers = os.listdir(os.path.join(self.p, ".claude", "ledger"))
        self.assertTrue(any(n.startswith("ledger.json.bad") for n in leftovers))

    def test_atomic_write_leaves_valid_json(self):
        store.add_rule(self.p, {"text": "a"})
        with open(os.path.join(self.p, ".claude", "ledger", "ledger.json")) as f:
            json.load(f)

    def test_handled_marker(self):
        t0 = store.now_iso()
        time.sleep(0.01)
        self.assertFalse(store.handled_since(self.p, t0))
        store.mark_handled(self.p)
        self.assertTrue(store.handled_since(self.p, t0))

    def test_find_project_dir(self):
        sub = os.path.join(self.p, "a", "b")
        os.makedirs(sub)
        self.assertEqual(store.find_project_dir(sub, env={}), self.p)
        self.assertEqual(store.find_project_dir(sub, env={"CLAUDE_PROJECT_DIR": self.p}), self.p)



class ErrorLog(unittest.TestCase):
    def test_error_log_hides_project_env_values(self):
        from helpers import ScratchRepo
        repo = ScratchRepo({".env": "DB_PASSWORD=plainpassword99\n"})
        try:
            store.log_error(repo.dir, "test", ValueError("login failed with plainpassword99"))
            self.assertNotIn("plainpassword99", repo.read(".claude/ledger/errors.log"))
        finally:
            repo.cleanup()


if __name__ == "__main__":
    unittest.main()
