"""When does a branch count as merged? Only when it had commits of its own that are
now in the default branch. A branch created and never committed to looks merged to
`git branch --merged`; it is not."""
import unittest

from helpers import ScratchRepo, git

from ledger import gitinfo


class BranchMerged(unittest.TestCase):
    def setUp(self):
        self.repo = ScratchRepo({"a.txt": "a\n"})
        self.p = self.repo.dir

    def tearDown(self):
        self.repo.cleanup()

    def commit_on(self, branch, name):
        git(self.p, "checkout", "-q", branch)
        self.repo.write(name, name + "\n")
        git(self.p, "add", "-A")
        git(self.p, "commit", "-q", "-m", "add " + name)
        git(self.p, "checkout", "-q", "main")

    def merged(self, until):
        return gitinfo.branch_merged(self.p, until)[0]

    def test_default_branch(self):
        self.assertEqual(gitinfo.default_branch(self.p), "main")

    def test_empty_branch_is_not_merged(self):
        git(self.p, "branch", "redesign")
        until = dict({"type": "branch_merged", "value": "redesign"}, **gitinfo.snapshot(self.p, "redesign"))
        self.assertFalse(self.merged(until))
        self.commit_on("main", "b.txt")  # main moves on; the empty branch is still not merged
        self.assertFalse(self.merged(until))

    def test_unmerged_branch_with_commits(self):
        git(self.p, "branch", "redesign")
        self.commit_on("redesign", "r.txt")
        self.assertFalse(self.merged({"type": "branch_merged", "value": "redesign"}))

    def test_merge_commit(self):
        git(self.p, "branch", "redesign")
        self.commit_on("redesign", "r.txt")
        git(self.p, "merge", "-q", "--no-ff", "-m", "Merge branch 'redesign'", "redesign")
        self.assertTrue(self.merged({"type": "branch_merged", "value": "redesign"}))

    def test_fast_forward_merge(self):
        git(self.p, "branch", "redesign")
        self.commit_on("redesign", "r.txt")
        git(self.p, "merge", "-q", "--ff-only", "redesign")
        self.assertTrue(self.merged({"type": "branch_merged", "value": "redesign"}))

    def test_empty_when_saved_then_committed_and_merged(self):
        git(self.p, "branch", "redesign")
        until = dict({"type": "branch_merged", "value": "redesign"}, **gitinfo.snapshot(self.p, "redesign"))
        self.commit_on("redesign", "r.txt")
        self.assertFalse(self.merged(until))
        git(self.p, "merge", "-q", "--ff-only", "redesign")
        self.assertTrue(self.merged(until))

    def test_branch_deleted_after_merge(self):
        git(self.p, "branch", "redesign")
        self.commit_on("redesign", "r.txt")
        git(self.p, "merge", "-q", "--no-ff", "-m", "Merge branch 'redesign'", "redesign")
        git(self.p, "branch", "-q", "-d", "redesign")
        self.assertTrue(self.merged({"type": "branch_merged", "value": "redesign"}))

    def test_missing_branch_never_merged(self):
        self.assertFalse(self.merged({"type": "branch_merged", "value": "nope"}))

    def test_snapshot(self):
        git(self.p, "branch", "redesign")
        s = gitinfo.snapshot(self.p, "redesign")
        self.assertEqual(len(s["tip"]), 12)
        self.assertFalse(s["ahead"])
        self.commit_on("redesign", "r.txt")
        self.assertTrue(gitinfo.snapshot(self.p, "redesign")["ahead"])


if __name__ == "__main__":
    unittest.main()
