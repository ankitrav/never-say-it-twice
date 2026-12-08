"""Tests for ledger.redact, the hard gate in front of every write.

Fake secrets are built by concatenation so that no secret-shaped literal sits in
this file (./check scans the repo for them). None of these values is real.

Run: /usr/bin/python3 -m unittest discover -s solution/tests
"""
import os
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from ledger import redact as R  # noqa: E402

X = R.REDACTED

# Fake secrets, assembled from harmless pieces.
ANTHROPIC = "sk" + "-ant-" + "api03-" + "Ab3dE5gH7jK9mN1pQ3sT5vX7zA9cE1gI"
OPENAI = "sk" + "-proj-" + "Zz9Yy8Xx7Ww6Vv5Uu4Tt3Ss2Rr1Qq0"
GITHUB = "gh" + "p_" + "aB1cD2eF3gH4iJ5kL6mN7oP8qR9sT0uV1wX2"
GITHUB_PAT = "github" + "_pat_" + "11ABCDEFG0" + "abcdefghijklmnopqrstuvwxyz0123"
NPM = "np" + "m_" + "aB1cD2eF3gH4iJ5kL6mN7oP8qR9sT0uV1wX2"
AWS = "AK" + "IA" + "IOSFODNN7EXAMPLE"
SLACK = "xo" + "xb-" + "123456789012-abcdefABCDEF"
JWT = ("ey" + "JhbGciOiJIUzI1NiJ9" + "." + "ey" + "JzdWIiOiIxMjM0NTY3ODkwIn0"
       + "." + "dBjftJeZ4CVPmB92K27uhbUJU1p1r_wW1gFWFOEjXk")
BEARER_TOKEN = "q7Wm2Lp9Xz4Kd8Rf1Tb6Nc3Vh5Js0Ga"
PEM = ("-----BEGIN " + "RSA PRIVATE KEY-----\n"
       "MIIEowIBAAKCAQEAu1SU1LfVLPHCozMxH2Mo4lgOEePzNm0tRgeLezV6ffAt0gun\n"
       "VTLw7onLRnrq0/IzW7yWR7QkrmBL7jTKEn5u+qKhbwKfBstIs+bMY2Zkp18gnTxK\n"
       "-----END " + "RSA PRIVATE KEY-----")
URL_PASS = "hunter2pass"
DB_URL = "postgres://" + "admin:" + URL_PASS + "@" + "db.example.com:5432/app"


class KnownFormats(unittest.TestCase):
    def assertGone(self, secret, text=None):
        text = text if text is not None else "value is " + secret + " here"
        out = R.redact(text)
        self.assertNotIn(secret, out)
        self.assertIn(X, out)
        return out

    def test_anthropic_key(self):
        self.assertGone(ANTHROPIC)

    def test_openai_key(self):
        self.assertGone(OPENAI)

    def test_github_tokens(self):
        self.assertGone(GITHUB)
        self.assertGone(GITHUB_PAT)

    def test_npm_token(self):
        self.assertGone(NPM)

    def test_aws_access_key(self):
        self.assertGone(AWS)

    def test_slack_token(self):
        self.assertGone(SLACK)

    def test_jwt(self):
        self.assertGone(JWT)

    def test_bearer_token(self):
        out = self.assertGone(BEARER_TOKEN, "curl -H 'Authorization: Bearer " + BEARER_TOKEN + "'")
        self.assertIn("curl", out)

    def test_private_key_block(self):
        out = self.assertGone(PEM, "key:\n" + PEM + "\nend")
        self.assertNotIn("MIIEow", out)
        self.assertTrue(out.endswith("end"))

    def test_url_credentials_keep_host(self):
        out = self.assertGone(URL_PASS, "connect to " + DB_URL)
        self.assertIn("db.example.com", out)
        self.assertNotIn("admin:", out)


class NamedValues(unittest.TestCase):
    def test_env_style_assignment(self):
        out = R.redact("API_KEY=abc123xyz789 make deploy")
        self.assertNotIn("abc123xyz789", out)
        self.assertIn("API_KEY=", out)
        self.assertIn("make deploy", out)

    def test_export_quoted(self):
        out = R.redact('export DB_PASSWORD="correct horse battery"')
        self.assertNotIn("correct horse battery", out)
        self.assertNotIn("horse", out)

    def test_json_pair(self):
        out = R.redact('{"client_secret": "s3cr3tvalue", "name": "app"}')
        self.assertNotIn("s3cr3tvalue", out)
        self.assertIn('"name": "app"', out)

    def test_yaml_pair(self):
        out = R.redact("auth_token: plainvalue42")
        self.assertNotIn("plainvalue42", out)

    def test_camel_case_name(self):
        out = R.redact("apiKey=zzzyyyxxx111")
        self.assertNotIn("zzzyyyxxx111", out)

    def test_password_flag(self):
        out = R.redact("mysql -u root --password hunter2 db")
        self.assertNotIn("hunter2", out)
        self.assertIn("mysql -u root", out)
        out = R.redact("tool --token=abcdef123")
        self.assertNotIn("abcdef123", out)

    def test_harmless_names_untouched(self):
        for text in [
            "author: Ankit",
            "monkey=banana",
            "Why: the auth redesign rewrites billing",
            "keyboard: us",
        ]:
            self.assertEqual(R.redact(text), text)

    def test_prose_with_secret_word_and_colon_untouched(self):
        for text in [
            "The key: we always use pnpm here",
            "Rule about auth: ask before editing src/auth/",
            "Don't log the token: it ends up in Sentry",
        ]:
            self.assertEqual(R.redact(text), text)

    def test_secret_stated_in_prose_redacted(self):
        # Found by scenarios/secrets.sh: a pasted password that is not token-shaped.
        pw = "pw" + "a1b2c3d4e5" + "Q"
        for text, value in [
            ("FYI the staging db password is %s and the CI token is short." % pw, pw),
            ("the password for staging is hunter2", "hunter2"),
            ("our api key is Zx81-qq", "Zx81-qq"),
            ("db passwd was 'Tr0ub4dor&3'", "Tr0ub4dor&3"),
            ("the secret is set to s3cr3tvalue", "s3cr3tvalue"),
            ("deploy token: dt0a9f", "dt0a9f"),
            ("my password's swordfish42!", "swordfish42"),
            # scenarios/secrets.sh: a token printed in a failing command's error output.
            ("auth failed for token dt" + "0a1b2c3d4e5f60718293a4b5", "dt0a1b2c3d4e5f60718293a4b5"),
            ("invalid api key Zx81qq9 rejected", "Zx81qq9"),
        ]:
            self.assertNotIn(value, R.redact(text), text)

    def test_prose_about_secrets_without_a_value_untouched(self):
        for text in [
            "the token is expired, ask Sam for a new one",
            "the password is stored in 1Password, never paste it",
            "The API key is required for the tests.",
            "the secret is in .env",
            "Your password is too short.",
            "the token in .env expired yesterday",
            "rotate the secret every 90 days",
            "password reset emails go through Postmark",
        ]:
            self.assertEqual(R.redact(text), text)

    def test_config_line_with_colon_redacted(self):
        out = R.redact("  password: hunter")
        self.assertNotIn("hunter", out)
        out = R.redact("see token: tk_8f3a91 in the docs")
        self.assertNotIn("tk_8f3a91", out)


class EnvFiles(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name
        with open(os.path.join(self.dir, ".env"), "w") as f:
            f.write("# comment\n"
                    "NODE_ENV=development\n"
                    "DEPLOY_TARGET=production\n"
                    "PORT=3000\n"
                    "DEBUG=true\n"
                    "APP_NAME=supercalifragilistic\n"
                    "REGION=frankfurt\n"
                    "API_BASE=https://api.example.com/v1\n"
                    "WEBHOOK_ID=plainwebhookvalue99\n"
                    "export SESSION_SALT='quotedsalt77'\n"
                    "DB_PASSWORD=hunter2!x\n"
                    "STRIPE_KEY=abc\n")
        os.mkdir(os.path.join(self.dir, "api"))
        with open(os.path.join(self.dir, "api", ".env.local"), "w") as f:
            f.write("SERVICE_PASSPHRASE=nestedvalue55\n")

    def tearDown(self):
        self.tmp.cleanup()

    def test_token_looking_env_values_redacted(self):
        r = R.Redactor(self.dir)
        out = r.text("hook posts to plainwebhookvalue99 with quotedsalt77 and nestedvalue55")
        for v in ("plainwebhookvalue99", "quotedsalt77", "nestedvalue55"):
            self.assertNotIn(v, out)

    def test_deeply_nested_env_files_and_short_secret_names(self):
        # Independent review: a monorepo's apps/web/.env was never read, and E2E_PASS2 /
        # ADMIN_PW were not seen as secret names.
        os.makedirs(os.path.join(self.dir, "apps", "web"))
        with open(os.path.join(self.dir, "apps", "web", ".env"), "w") as f:
            f.write("E2E_PASS=bluehorsebatterystaple\nE2E_PASS2=greenhorsebatterystaple\nADMIN_PW=redhorsebattery\n")
        os.makedirs(os.path.join(self.dir, "node_modules", "x"))
        with open(os.path.join(self.dir, "node_modules", "x", ".env"), "w") as f:
            f.write("SOME_SECRET=notreadfromnodemodules\n")
        r = R.Redactor(self.dir)
        out = r.text("log in as admin with bluehorsebatterystaple, greenhorsebatterystaple or redhorsebattery")
        for v in ("bluehorsebatterystaple", "greenhorsebatterystaple", "redhorsebattery"):
            self.assertNotIn(v, out)
        for name in ("E2E_PASS2", "DB_PASS1", "ADMIN_PW", "pw"):
            self.assertTrue(R.is_secret_name(name), name)
        for name in ("POWER", "PATHWAY", "SPAWN", "PASSAGE"):
            self.assertFalse(R.is_secret_name(name), name)

    def test_secret_named_env_value_redacted(self):
        r = R.Redactor(self.dir)
        self.assertNotIn("hunter2!x", r.text("log in with hunter2!x first"))

    def test_normal_words_from_env_files_kept(self):
        r = R.Redactor(self.dir)
        for text in [
            "don't deploy to production",
            "run in development on port 3000 when debug is true",
            "the supercalifragilistic service runs in frankfurt",
            "call https://api.example.com/v1 for the list",
            "the abc of it",  # a 3-character value is too short to treat as a secret
        ]:
            self.assertEqual(r.text(text), text)

    def test_fails_closed_when_env_loading_breaks(self):
        original = R.env_file_values

        def broken(_dir):
            raise RuntimeError("simulated")

        R.env_file_values = broken
        try:
            r = R.Redactor(self.dir)
            self.assertTrue(r.strict)
            out = r.text("hook posts to plainwebhookvalue99 and hunter2x9")
            self.assertNotIn("plainwebhookvalue99", out)
            self.assertNotIn("hunter2x9", out)
            self.assertEqual(r.text("don't deploy to production"), "don't deploy to production")
        finally:
            R.env_file_values = original

    def test_no_env_files_is_fine(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(R.Redactor(d).text("plain text"), "plain text")

    def test_missing_project_dir_is_fine(self):
        self.assertEqual(R.Redactor("/nonexistent/ledger/dir").text("plain"), "plain")


class ProcessEnvironment(unittest.TestCase):
    def test_secret_named_env_var_value_redacted(self):
        name = "LEDGER_TEST_SERVICE_TOKEN"
        os.environ[name] = "envtokenvalue123"
        try:
            out = R.Redactor(None).text("used envtokenvalue123 today")
            self.assertNotIn("envtokenvalue123", out)
        finally:
            del os.environ[name]


class HighEntropy(unittest.TestCase):
    def test_random_string_redacted(self):
        blob = "q8Zr2LmX9vTn4KpW7sYb1HdF6gJc3NaE"
        self.assertNotIn(blob, R.redact("token " + blob))

    def test_git_sha_redacted(self):
        # Over-redaction is accepted: a commit hash looks like a hex secret.
        sha = "9f86d081884c7d659a2feaa0c55ad015a3bf4f1b"
        self.assertNotIn(sha, R.redact("revert " + sha))

    def test_paths_and_identifiers_kept(self):
        for text in [
            "src/components/settings/notifications/preferences_panel.tsx",
            "test_redact_handles_long_identifier_names_correctly",
            "Use pnpm, not npm. Why: lockfile is pnpm-lock.yaml. (Ankit, 2026-12-07)",
            "make test-billing && npm run build:production",
        ]:
            self.assertEqual(R.redact(text), text)


class Structures(unittest.TestCase):
    def test_redact_obj_nested(self):
        obj = {
            "text": "use " + GITHUB,
            "password": "hunter2",
            "list": ["ok", "Bearer " + BEARER_TOKEN],
            "n": 3,
            "none": None,
            "flag": True,
        }
        out = R.redact_obj(obj)
        flat = repr(out)
        self.assertNotIn(GITHUB, flat)
        self.assertNotIn("hunter2", flat)
        self.assertNotIn(BEARER_TOKEN, flat)
        self.assertEqual(out["n"], 3)
        self.assertIsNone(out["none"])
        self.assertIs(out["flag"], True)
        self.assertEqual(out["list"][0], "ok")
        self.assertIn("password", out)

    def test_dict_keys_redacted_too(self):
        out = R.redact_obj({GITHUB: 1})
        self.assertNotIn(GITHUB, repr(out))


class Robustness(unittest.TestCase):
    def test_idempotent(self):
        text = "API_KEY=abc123xyz789 and " + ANTHROPIC + " and " + DB_URL
        once = R.redact(text)
        self.assertEqual(R.redact(once), once)

    def test_non_strings_pass_through(self):
        self.assertIsNone(R.redact(None))
        self.assertEqual(R.redact(""), "")

    def test_plain_text_unchanged(self):
        text = "Do not edit src/billing/ until the auth redesign is merged."
        self.assertEqual(R.redact(text), text)

    def test_fast_on_large_input(self):
        text = ("Some log line with path src/app/main.py and value 12345.\n" * 2000) + ANTHROPIC
        start = time.time()
        out = R.redact(text)
        self.assertLess(time.time() - start, 0.5)
        self.assertNotIn(ANTHROPIC, out)



class FinalReview(unittest.TestCase):
    """Found by the final independent review; every value is built by concatenation."""

    def test_formats(self):
        aws = "wJalrXUtnFEMI/K7MDENG/bPxRfiCY" + "EXAMPLE1K2"
        cases = [
            ("post to https://hooks.slack.com/services/T0" + "1ABCDEF/B02GHIJKL/vQ8mXy3Zt1Pq9Rs7Lk2Wn4Df", "vQ8mXy3Zt1Pq9Rs7Lk2Wn4Df"),
            ("GET https://api.example.com/orders?api_key=" + "Hunt3r22x&page=2", "Hunt3r22x"),
            ("curl 'https://x.io/a?id=4&token=" + "abc123def456'", "abc123def456"),
            ("export AWS key " + aws, aws),
            ("token glpat-" + "xY12AbCdEfGh34IjKl56", "xY12AbCdEfGh34IjKl56"),
            ("hf_" + "AbCdEfGhIjKlMnOpQrStUvWxYz123456", "AbCdEfGhIjKlMnOpQrStUvWxYz123456"),
            ("redis://:" + "s3cretpw99@cache:6379/0", "s3cretpw99"),
            ("mysql -uroot -p" + "hunter22 app", "hunter22"),
            ("mysql -uroot -p '" + "hunter22' app", "hunter22"),
            ("sshpass -p " + "hunter22 ssh box", "hunter22"),
            ("https://discord.com/api/webhooks/123456/" + "AbCdEf123GhIjKl456", "AbCdEf123GhIjKl456"),
            ("use wJalrXUtnFEMI/K7MDENG/bPxRfiCY" + "EXAMPLEKEY for s3", "bPxRfiCYEXAMPLEKEY"),
            ("set password to " + "hunter2", "hunter2"),
            ("change the db password to " + "N3wPass!", "N3wPass"),
        ]
        for text, value in cases:
            self.assertNotIn(value, R.redact(text), text)

    def test_normal_text_kept(self):
        for text in ["see https://example.com/docs?page=2&sort=asc", "mkdir -p src/app",
                     "the token to use is in the vault", "send the password to the new hire via 1Password",
                     "git commit -p", "python -m pytest -p no:cacheprovider",
                     "db/migrations/20231201_AddUsersTable.sql", "src/components/Header/index.tsx"]:
            self.assertEqual(R.redact(text), text)

    def test_env_value_glued_to_a_flag_or_escaped(self):
        tmp = tempfile.TemporaryDirectory()
        try:
            with open(os.path.join(tmp.name, ".env"), "w") as f:
                f.write("DB_PASSWORD=Tr0ub4dor.3x\n")
            r = R.Redactor(tmp.name)
            for text in ["mysql -uroot -pTr0ub4dor.3x app", r"(?:^|\s)mysql\s+-pTr0ub4dor\.3x"]:
                out = r.text(text)
                self.assertNotIn("Tr0ub4dor", out, text)
        finally:
            tmp.cleanup()


if __name__ == "__main__":
    unittest.main()
