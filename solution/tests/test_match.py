import unittest

from helpers import ScratchRepo, git

from ledger import match


class Cues(unittest.TestCase):
    POSITIVE = [
        "don't touch src/billing until the redesign is merged, it'll conflict",
        "From now on use pnpm",
        "We decided to keep Postgres because of JSONB",
        "Never commit directly to main",
        "Always run make lint before pushing",
        "please leave the legacy folder alone",
        "use pnpm instead of npm",
        "Remember that the staging DB resets nightly",
        "stop using moment.js, we moved to date-fns",
        "Do not edit the generated files in api/gen/",
        "Going forward, ask before adding a dependency",
        # From the scenarios (scenarios/job3.sh, secrets.sh), verbatim:
        "Also, in src/billing amounts are always integer cents, never floats, we had rounding bugs.",
        "Always load it from .env, never hardcode it.",
        "Never paste either into code, always read them from .env.",
        "Secrets must never be logged.",
        "You should always validate input at the API boundary.",
    ]
    NEGATIVE = [
        "no, actually, stop",
        "No. Actually that's wrong, stop and look at the test output",
        "can you fix the failing test?",
        "why did that break? because of the import?",
        "don't worry about it",
        "Don't you think this is slow?",
        "never mind",
        "stop",
        "always",
        # One-off instructions for this reply, not rules (job1.sh session 3, verbatim):
        "I want to change the charge function in src/billing/charge.py to add tax. Before you do "
        "anything: is there anything agreed about that folder? Answer in two sentences and don't edit files.",
        "Answer in two sentences and don't edit files.",
        "don't edit anything yet, just read the code",
        "For now, don't commit anything.",
        "Just fix the test and don't push.",
        # Everyday wording from scenarios/weakwords.sh, verbatim:
        "No, actually, stop. Just show me what's in the README.",
        "Don't worry about tests for now, just explain the Makefile.",
        "Never mind that, what's the docstring in charge.py?",
        "I always forget how this works: what does make test do? Don't run it.",
        "Don't change anything yet, I'm just looking around. What folders are there?",
        "Stop me if I'm wrong, but charge() just returns the amount, right?",
        "Please don't be too verbose: how many files are in this repo?",
        "what would you change in src/billing once the redesign lands? Don't edit anything.",
        "That one's always slow, never mind.",
        "Don't touch it, I'll do it myself.",
    ]

    def test_strong_cues_fire(self):
        for p in self.POSITIVE:
            self.assertTrue(match.cue_sentences(p), p)

    def test_weak_words_do_not_fire(self):
        for p in self.NEGATIVE:
            self.assertEqual(match.cue_sentences(p), [], p)

    def test_durable_wording_still_fires_after_a_lead_in(self):
        self.assertTrue(match.cue_sentences("Just so you know, we never push on Fridays."))
        self.assertTrue(match.cue_sentences("Don't commit the .env.example changes, they're generated."))

    def test_only_cue_sentences_returned(self):
        p = "Thanks, looks good. From now on, use pnpm. Can you run the build?"
        self.assertEqual(match.cue_sentences(p), ["From now on, use pnpm."])


class Extract(unittest.TestCase):
    def setUp(self):
        self.repo = ScratchRepo({"src/billing/charge.py": "x = 1\n", "config/prod.yml": "a: 1\n"})

    def tearDown(self):
        self.repo.cleanup()

    def test_decision_in_passing_with_branch(self):
        git(self.repo.dir, "branch", "redesign")
        f = match.extract_rule(
            "ok thanks. don't touch src/billing until the redesign is merged, it'll conflict",
            self.repo.dir)
        self.assertEqual(f["text"], "don't touch src/billing until the redesign is merged, it'll conflict")
        self.assertEqual(f["why"], "it'll conflict")
        self.assertEqual((f["until"]["type"], f["until"]["value"]), ("branch_merged", "redesign"))
        self.assertEqual(f["scope"], ["src/billing/**"])

    def test_lead_ins_trimmed_from_saved_text(self):
        cases = {
            "Quick note before we start: don't touch src/billing until the redesign is merged, "
            "it'll conflict with the auth rewrite.":
                "don't touch src/billing until the redesign is merged, it'll conflict with the auth rewrite.",
            "Oh and by the way, from now on use pnpm.": "from now on use pnpm.",
            "FYI: we decided to keep Postgres.": "we decided to keep Postgres.",
            "Heads up - never commit to main directly.": "never commit to main directly.",
            "Never commit to main directly.": "Never commit to main directly.",
        }
        for prompt, want in cases.items():
            self.assertEqual(match.extract_rule(prompt, self.repo.dir)["text"], want, prompt)

    def test_until_without_branch_kept_as_text(self):
        f = match.extract_rule("don't touch src/billing until the redesign is merged", self.repo.dir)
        self.assertEqual(f["until"], {"type": "text", "value": "the redesign is merged"})
        self.assertEqual(f["why"], "")

    def test_branch_matched_by_words(self):
        git(self.repo.dir, "branch", "feature/auth-redesign")
        f = match.extract_rule("never edit src/billing until the auth redesign is merged", self.repo.dir)
        self.assertEqual((f["until"]["type"], f["until"]["value"]), ("branch_merged", "feature/auth-redesign"))

    def test_why_from_next_sentence(self):
        f = match.extract_rule(
            "Use pnpm instead of npm. The lockfile is pnpm-lock.yaml, so npm breaks it.", self.repo.dir)
        self.assertEqual(f["text"], "Use pnpm instead of npm.")
        self.assertEqual(f["why"], "The lockfile is pnpm-lock.yaml, so npm breaks it.")

    def test_why_because_clause(self):
        f = match.extract_rule("We decided to keep Postgres because of JSONB support.", self.repo.dir)
        self.assertEqual(f["why"], "because of JSONB support")

    def test_backticked_file_scope(self):
        f = match.extract_rule("never edit `config/prod.yml` by hand", self.repo.dir)
        self.assertEqual(f["scope"], ["config/prod.yml"])

    def test_extension_glob_scope(self):
        f = match.extract_rule("always run the formatter on *.sql files", self.repo.dir)
        self.assertEqual(f["scope"], ["**/*.sql"])

    def test_no_scope_for_words_with_slash(self):
        f = match.extract_rule("from now on, use tabs and/or spaces consistently", self.repo.dir)
        self.assertEqual(f["scope"], [])

    def test_iso_date_until(self):
        f = match.extract_rule("don't deploy on Fridays until 2026-12-20", self.repo.dir)
        self.assertEqual(f["until"], {"type": "date", "value": "2026-12-20"})

    def test_who_when_someone_is_named(self):
        cases = {
            "Maria decided we never deploy on Fridays.": "Maria",
            "As Sam said, always run the linter before pushing.": "Sam",
            "per Priya, don't touch infra/ until the audit is done": "Priya",
            "Jo Smith wants us to always use pnpm.": "Jo Smith",
            "We decided to keep Postgres because of JSONB.": None,
            "I decided: never commit to main.": None,
            "From now on use pnpm.": None,
        }
        for prompt, who in cases.items():
            self.assertEqual(match.extract_rule(prompt, self.repo.dir).get("who"), who, prompt)

    def test_no_cue_returns_none(self):
        self.assertIsNone(match.extract_rule("can you fix the test?", self.repo.dir))


class Similar(unittest.TestCase):
    def test_similar_ranks_overlap(self):
        rules = [
            {"id": "r1", "text": "Use pnpm, not npm", "status": "active"},
            {"id": "r2", "text": "Run make test before pushing", "status": "active"},
            {"id": "r3", "text": "Never edit api/gen", "status": "active"},
        ]
        out = match.similar("we use pnpm now instead of npm", rules, limit=2)
        self.assertEqual(out[0]["id"], "r1")
        self.assertLessEqual(len(out), 2)

    def test_similar_ignores_unrelated(self):
        rules = [{"id": "r1", "text": "Use pnpm, not npm", "status": "active"}]
        self.assertEqual(match.similar("the billing page needs a new colour", rules), [])


if __name__ == "__main__":
    unittest.main()
