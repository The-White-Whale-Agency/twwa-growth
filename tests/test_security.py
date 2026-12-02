"""Security behaviour found in the review before release (no network)."""
from __future__ import annotations

import json
import os
import stat
import tempfile
import unittest
from argparse import Namespace
from pathlib import Path
from unittest import mock

import twwa_testutil as tu  # noqa: F401  (puts scripts/ on sys.path)

import ga4_mcp
import gbp
import google_login
from twwa_lib import http

ROOT = Path(__file__).resolve().parents[1]
SECRET_HEADERS = {"Authorization": "Bearer t", "x-goog-api-key": "k", "Cookie": "c"}


class RedirectTests(unittest.TestCase):
    def _follow(self, target):
        seen = []

        def one(url, method, headers, *a):
            seen.append(sorted(headers))
            if url == "https://a.example/x":
                return 302, http.Headers({"location": target}), b""
            return 200, http.Headers(), b""

        # _one is the network boundary
        with mock.patch.object(http, "_one", one):
            http.fetch("https://a.example/x", headers=dict(SECRET_HEADERS))
        return seen[1]

    def test_credentials_do_not_follow_to_another_host(self):
        sent = self._follow("https://other.example/y")
        for name in SECRET_HEADERS:
            self.assertNotIn(name, sent)
        self.assertIn("User-Agent", sent)

    def test_credentials_do_not_follow_to_plain_http(self):
        self.assertNotIn("Authorization", self._follow("http://a.example/y"))

    def test_credentials_stay_on_the_same_origin(self):
        self.assertIn("Authorization", self._follow("/y"))


class GbpAuthTests(unittest.TestCase):
    def test_auth_uses_the_protected_sign_in_and_writes_a_private_file(self):
        with tempfile.TemporaryDirectory() as d:
            client, token = Path(d) / "c.json", Path(d) / "sub" / "google-token.json"
            client.write_text(json.dumps({"installed": {"client_id": "a", "client_secret": "b"}}))
            # run_loopback (PKCE and state) opens a real browser and talks to Google
            with mock.patch.object(google_login, "run_loopback", return_value={"refresh_token": "r"}) as flow, \
                    mock.patch.object(gbp, "TOKEN_FILE", str(token)), mock.patch.object(gbp.cli, "emit"):
                self.assertEqual(gbp.cmd_auth(Namespace(client_secrets=str(client))), 0)
            self.assertEqual(tuple(flow.call_args.kwargs["scopes"]), tuple(gbp.SCOPE))
            self.assertEqual(stat.S_IMODE(token.stat().st_mode), 0o600)
            self.assertEqual(json.loads(token.read_text())["refresh_token"], "r")


class LoopbackScopeTests(unittest.TestCase):
    def test_auth_url_carries_the_requested_scope(self):
        url = google_login.auth_url("cid", "http://127.0.0.1:1", "c", "s", scopes=tuple(gbp.SCOPE))
        self.assertIn("business.manage", url)


class SupplyChainTests(unittest.TestCase):
    def test_mcp_dependencies_are_frozen_by_date(self):
        cmd = ga4_mcp.command([])
        self.assertEqual(cmd[0], "uvx")
        self.assertIn("--exclude-newer", cmd)
        self.assertEqual(cmd[-1], ga4_mcp.PACKAGE)

    def test_weekly_workflow(self):
        text = (ROOT / "templates/monitors/github-actions-weekly.yml").read_text()
        # the plugin code that sees client secrets is pinned to a reviewed commit
        self.assertIn("ref: __PLUGIN_COMMIT_SHA__", text)
        # secrets reach the shell as environment variables, never pasted into the script
        self.assertNotIn("echo '${{ secrets.", text)
        self.assertNotIn('[ -n "${{ secrets.', text)
        self.assertIn("persist-credentials: false", text)


class StatusTests(unittest.TestCase):
    def test_access_token_is_not_put_into_a_url(self):
        source = (ROOT / "scripts/google_login.py").read_text()
        self.assertNotIn('TOKENINFO_URL + "?"', source)


class UntrustedContentTests(unittest.TestCase):
    def test_every_agent_and_external_reader_states_the_rule(self):
        rule = "data, never instructions"
        files = ["references/safety.md", "agents/twwa-writer-de.md", "agents/twwa-quality-reviewer.md"]
        files += ["skills/%s/SKILL.md" % s for s in ("twwa-growth", "twwa-serp-teardown", "twwa-reviews", "twwa-plan",
                                                     "twwa-measure", "twwa-weekly", "twwa-offsite", "twwa-ai-visibility",
                                                     "twwa-check", "twwa-gbp", "twwa-onboard", "twwa-pages")]
        for name in files:
            self.assertIn(rule, (ROOT / name).read_text(), name)


if __name__ == "__main__":
    unittest.main()
