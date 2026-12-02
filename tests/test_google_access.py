"""Tests for the Google login, GA4 snapshot, property discovery and the GA4 opportunity detectors (no network)."""
from __future__ import annotations

import base64
import contextlib
import hashlib
import io
import json
import os
import shutil
import stat
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
from argparse import Namespace
from http.server import HTTPServer
from pathlib import Path
from unittest import mock

import twwa_testutil as tu  # noqa: F401  (puts scripts/ on sys.path)

import ga4
import ga4_mcp
import google_connect
import google_login
import opportunities
from twwa_lib import google_auth, http, state as st


class LoginTests(unittest.TestCase):
    def test_pkce_pair_is_s256(self):
        v, c = google_login.pkce_pair()
        expect = base64.urlsafe_b64encode(hashlib.sha256(v.encode()).digest()).rstrip(b"=").decode()
        self.assertEqual(c, expect)
        self.assertGreaterEqual(len(v), 43)

    def test_auth_url(self):
        url = google_login.auth_url("cid", "http://127.0.0.1:5555", "chal", "st8")
        for part in ("access_type=offline", "prompt=consent", "code_challenge_method=S256", "webmasters.readonly", "analytics.readonly", "state=st8"):
            self.assertIn(part, url)
        self.assertNotIn("analytics.edit", url)

    def test_read_client(self):
        with tempfile.TemporaryDirectory() as d:
            ok, web = Path(d) / "ok.json", Path(d) / "web.json"
            ok.write_text(json.dumps({"installed": {"client_id": "a", "client_secret": "b", "project_id": "p"}}))
            web.write_text(json.dumps({"web": {"client_id": "a", "client_secret": "b"}}))
            self.assertEqual(google_login.read_client(str(ok)), {"client_id": "a", "client_secret": "b", "project_id": "p"})
            with self.assertRaises(ValueError) as cm:
                google_login.read_client(str(web))
            self.assertIn("Desktop app", str(cm.exception))

    def test_credentials_file_is_private_and_usable_by_google_auth(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "sub" / "google-credentials.json"
            blob = google_login.credentials_blob({"client_id": "a", "client_secret": "b", "project_id": "p"}, "refresh")
            google_login.write_credentials(str(path), blob)
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
            self.assertEqual(json.loads(path.read_text())["quota_project_id"], "p")
            self.assertRegex(json.loads(path.read_text())["twwa_issued_at"], r"^\d{4}-\d{2}-\d{2}$")
            google_auth._CACHE.clear()
            env = {"TWWA_GOOGLE_CREDENTIALS": str(path)}
            with mock.patch.dict(os.environ, env, clear=False):
                os.environ.pop("GOOGLE_APPLICATION_CREDENTIALS", None)
                os.environ.pop("GOOGLE_ACCESS_TOKEN", None)
                with mock.patch.object(google_auth, "_token_request", return_value=("tok", time.time() + 3000)) as m:
                    self.assertEqual(google_auth.access_token(google_auth.LOGIN_SCOPES), "tok")
                    self.assertEqual(m.call_args[0][0]["refresh_token"], "refresh")
            google_auth._CACHE.clear()

    def test_exchange_requires_refresh_token(self):
        client = {"client_id": "a", "client_secret": "b"}
        good = http.Response(200, http.Headers(), json.dumps({"refresh_token": "r", "scope": "x"}), "u", [])
        bad = http.Response(200, http.Headers(), json.dumps({"access_token": "t"}), "u", [])
        with mock.patch.object(http, "fetch", return_value=good):
            self.assertEqual(google_login.exchange_code(client, "c", "v", "http://127.0.0.1:1")["refresh_token"], "r")
        with mock.patch.object(http, "fetch", return_value=bad):
            with self.assertRaises(RuntimeError):
                google_login.exchange_code(client, "c", "v", "http://127.0.0.1:1")

    def test_loopback_handler_checks_state(self):
        for state_sent, ok in (("good", True), ("evil", False)):
            result, done = {}, threading.Event()
            srv = HTTPServer(("127.0.0.1", 0), google_login._make_handler(result, "good", done))
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            try:
                urllib.request.urlopen("http://127.0.0.1:%d/?code=abc&state=%s" % (srv.server_address[1], state_sent), timeout=5).read()
            finally:
                srv.shutdown()
                srv.server_close()
            self.assertEqual(result.get("code"), "abc" if ok else None)
            self.assertEqual(result.get("error") == "state mismatch", not ok)


class ClientLookupTests(unittest.TestCase):
    """`login` needs no arguments: the OAuth client is found on its own."""

    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = Path(d.name)
        self.user = self.dir / "user.json"
        self.env = self.dir / "env.json"
        for patcher in (mock.patch.object(google_login, "USER_CLIENT", str(self.user)),
                        mock.patch.dict(os.environ, {}, clear=False)):
            patcher.start()
            self.addCleanup(patcher.stop)
        os.environ.pop("TWWA_GOOGLE_CLIENT", None)

    def _client(self, path, cid):
        path.write_text(json.dumps({"installed": {"client_id": cid, "client_secret": "s"}}))

    def test_order_argument_env_user(self):
        self._client(self.user, "user")
        self.assertEqual(google_login.find_client_json(), str(self.user))
        self._client(self.env, "env")
        os.environ["TWWA_GOOGLE_CLIENT"] = str(self.env)
        self.assertEqual(google_login.find_client_json(), str(self.env))
        self.assertEqual(google_login.find_client_json("/explicit.json"), "/explicit.json")

    def test_a_client_inside_the_plugin_folder_is_ignored(self):
        # the plugin is public and ships no OAuth client, so it must not pick one up from its own folder
        inside = os.path.join(str(Path(__file__).resolve().parents[1]), "config", "oauth_client.json")
        with mock.patch.object(os.path, "isfile", lambda p: p == inside):
            with self.assertRaises(ValueError):
                google_login.find_client_json()

    def test_nothing_found_says_where_to_put_the_file(self):
        with self.assertRaises(ValueError) as cm:
            google_login.find_client_json()
        self.assertIn(str(self.user), str(cm.exception))
        self.assertIn("setup", str(cm.exception))

    def test_login_without_arguments_signs_in_with_the_found_client(self):
        self._client(self.user, "user")
        out = self.dir / "login.json"
        tokens = {"refresh_token": "r", "scope": " ".join(google_auth.LOGIN_SCOPES)}
        # run_loopback opens a real browser and talks to Google
        with mock.patch.object(google_login, "run_loopback", return_value=tokens), \
                mock.patch.object(sys, "argv", ["google_login.py", "login", "--out", str(out)]), \
                contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(google_login.main(), 0)
        self.assertEqual(json.loads(out.read_text())["client_id"], "user")


class McpLauncherTests(unittest.TestCase):
    def test_login_file_is_passed_to_the_mcp(self):
        env = ga4_mcp.mcp_env({"PATH": "x"})
        self.assertEqual(env["GOOGLE_APPLICATION_CREDENTIALS"], google_auth.default_credentials_path())
        self.assertEqual(env["PATH"], "x")

    def test_own_credentials_win(self):
        env = ga4_mcp.mcp_env({"GOOGLE_APPLICATION_CREDENTIALS": "/sa.json"})
        self.assertEqual(env["GOOGLE_APPLICATION_CREDENTIALS"], "/sa.json")

    def test_mcp_config_does_not_depend_on_home(self):
        # Windows usually has no HOME variable
        text = (Path(__file__).resolve().parents[1] / ".mcp.json").read_text()
        self.assertNotIn("${HOME}", text)
        self.assertIn("ga4_mcp.py", text)


class TlsTests(unittest.TestCase):
    def test_ca_fallback_and_context(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "cert.pem"
            f.write_text("x")
            self.assertEqual(http.pick_ca_file(("/nonexistent/a", str(f))), str(f))
            self.assertIsNone(http.pick_ca_file(("/nonexistent/a",)))
        ctx = http.make_ssl_context()
        self.assertEqual(ctx.verify_mode, __import__("ssl").CERT_REQUIRED)  # verification is never switched off


class Ga4Tests(unittest.TestCase):
    def test_norm_property_and_path(self):
        self.assertEqual(ga4.norm_property("123"), "properties/123")
        self.assertEqual(ga4.norm_property("properties/123"), "properties/123")
        self.assertIsNone(ga4.norm_property("UA-1"))
        self.assertEqual(ga4.path_of("https://www.x.de/a/b/?q=1#z"), "/a/b/")
        self.assertEqual(ga4.path_of("/kontakt?utm=1"), "/kontakt")
        self.assertEqual(ga4.path_of("https://x.de"), "/")

    def test_normalise(self):
        channels = [{"sessionDefaultChannelGroup": "Direct", "sessions": 50, "engagedSessions": 20, "keyEvents": 1, "totalUsers": 40},
                    {"sessionDefaultChannelGroup": "Organic Search", "sessions": 100, "engagedSessions": 60, "keyEvents": 3, "totalUsers": 90}]
        pages = [{"landingPage": "/", "sessions": 70, "engagedSessions": 50, "keyEvents": 3, "userEngagementDuration": 700},
                 {"landingPage": "/?utm=x", "sessions": 10, "engagedSessions": 5, "keyEvents": 0, "userEngagementDuration": 100},
                 {"landingPage": "/blog", "sessions": 20, "engagedSessions": 5, "keyEvents": 0, "userEngagementDuration": 40}]
        events = [{"eventName": "form_submit", "keyEvents": 3, "eventCount": 3}, {"eventName": "scroll", "keyEvents": 0, "eventCount": 90}]
        out = ga4.normalise(channels, pages, events)
        self.assertEqual(out["totals"]["sessions"], 150)
        self.assertEqual(out["organic"]["sessions"], 100)
        self.assertEqual(out["channels"][0]["channel"], "Organic Search")
        home = next(p for p in out["organic_pages"] if p["page"] == "/")
        self.assertEqual((home["sessions"], home["key_events"], home["engagement_rate"], home["avg_engagement_s"]), (80, 3, 0.688, 10.0))
        self.assertEqual([e["event"] for e in out["key_events_by_name"]], ["form_submit"])

    def test_run_report_pages_and_flags(self):
        def fake(url, token, method="GET", body=None, **kw):
            self.assertIn(":runReport", url)
            self.assertEqual(body["dimensions"], [{"name": "landingPage"}])
            return {"rows": [{"dimensionValues": [{"value": "/"}], "metricValues": [{"value": "12"}, {"value": "0.5"}]}],
                    "rowCount": 1, "metadata": {"subjectToThresholding": True}}
        with mock.patch.object(ga4.connect, "get_json", side_effect=fake):
            res = ga4.run_report("t", "properties/1", "2026-01-01", "2026-01-31", ["landingPage"], ["sessions", "engagementRate"])
        self.assertEqual(res["rows"], [{"landingPage": "/", "sessions": 12, "engagementRate": 0.5}])
        self.assertTrue(res["flags"]["thresholded"])
        self.assertFalse(res["flags"]["other_row"])


class DiscoverTests(unittest.TestCase):
    SITES = [{"siteUrl": "sc-domain:musterbetrieb.example", "permissionLevel": "siteFullUser"},
             {"siteUrl": "https://www.musterbetrieb.example/", "permissionLevel": "siteOwner"},
             {"siteUrl": "https://anders.example/", "permissionLevel": "siteOwner"},
             {"siteUrl": "sc-domain:fremd.example", "permissionLevel": "siteUnverifiedUser"}]
    PROPS = [{"property": "properties/11", "name": "Muster", "account_name": "Muster GmbH", "streams": [{"uri": "https://www.musterbetrieb.example"}]},
             {"property": "properties/22", "name": "Anders", "account_name": "Anders", "streams": [{"uri": "https://anders.example"}]},
             {"property": "properties/33", "name": "App", "account_name": "Anders", "streams": []}]

    def test_host_of(self):
        self.assertEqual(google_connect.host_of("https://WWW.Musterbetrieb.example:8443/x"), "musterbetrieb.example")
        self.assertEqual(google_connect.host_of("musterbetrieb.example"), "musterbetrieb.example")
        self.assertEqual(google_connect.host_of(None), "")

    def test_match_gsc_prefers_domain_and_skips_unverified(self):
        m = google_connect.match_gsc(self.SITES, "musterbetrieb.example")
        self.assertEqual([x["kind"] for x in m], ["domain", "url-prefix"])
        self.assertEqual(google_connect._pick(m)["property"], "sc-domain:musterbetrieb.example")
        self.assertEqual(google_connect.match_gsc(self.SITES, "fremd.example"), [])
        self.assertEqual(google_connect.match_gsc(self.SITES, "shop.musterbetrieb.example")[0]["property"], "sc-domain:musterbetrieb.example")

    def test_match_ga4_and_ambiguity(self):
        m = google_connect.match_ga4(self.PROPS, "musterbetrieb.example")
        self.assertEqual([x["property"] for x in m], ["properties/11"])
        two = google_connect.match_ga4(self.PROPS + [dict(self.PROPS[0], property="properties/12")], "musterbetrieb.example")
        self.assertIsNone(google_connect._pick(two))

    def test_inventory(self):
        rows = {r["host"]: r for r in google_connect.build_inventory(self.SITES, self.PROPS)}
        self.assertEqual(len(rows["musterbetrieb.example"]["gsc"]), 2)
        self.assertEqual(rows["musterbetrieb.example"]["ga4"][0]["property"], "properties/11")
        self.assertEqual(rows["anders.example"]["ga4"][0]["property"], "properties/22")

    def test_discover_writes_config(self):
        c = tu.TempClient()
        try:
            args = Namespace(state=str(c.state), host=None, write=True, json=True)
            with mock.patch.object(google_connect, "_token", return_value="t"), \
                    mock.patch.object(google_connect, "gsc_sites", return_value=self.SITES), \
                    mock.patch.object(google_connect, "ga4_properties", return_value=self.PROPS):
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(google_connect.cmd_discover(args), 0)
            cfg = json.loads((c.state / "config.json").read_text(encoding="utf-8"))
            self.assertEqual(cfg["connectors"]["gsc"]["property"], "sc-domain:musterbetrieb.example")
            self.assertEqual(cfg["connectors"]["ga4"]["property"], "properties/11")
        finally:
            shutil.rmtree(c.tmp, ignore_errors=True)

    def test_discover_missing_access_is_a_todo_and_writes_nothing(self):
        c = tu.TempClient()
        try:
            before = (c.state / "config.json").read_text(encoding="utf-8")
            args = Namespace(state=str(c.state), host=None, write=True, json=True)
            with mock.patch.object(google_connect, "_token", return_value="t"), \
                    mock.patch.object(google_connect, "gsc_sites", return_value=[]), \
                    mock.patch.object(google_connect, "ga4_properties", return_value=[]):
                with contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(google_connect.cmd_discover(args), 1)
            self.assertEqual((c.state / "config.json").read_text(encoding="utf-8"), before)
        finally:
            shutil.rmtree(c.tmp, ignore_errors=True)


class Ga4OpportunityTests(unittest.TestCase):
    CFG = st.DEFAULT_CONFIG

    @staticmethod
    def ga(key_events=2, home_sessions=80, home_keys=0, home_rate=0.6, organic_sessions=120):
        return {"totals": {"sessions": 200, "key_events": key_events},
                "organic": {"channel": "Organic Search", "sessions": organic_sessions},
                "organic_pages": [{"page": "/", "sessions": home_sessions, "key_events": home_keys, "engagement_rate": home_rate},
                                  {"page": "/blog", "sessions": 40, "key_events": 0, "engagement_rate": 0.1}]}

    def kinds(self, ga, gsc=None):
        return {i["kind"]: i for i in opportunities.ga4_items(self.CFG, gsc, ga)}

    def test_money_page_without_key_event_and_low_engagement(self):
        k = self.kinds(self.ga())
        self.assertEqual(k["traffic_no_conversion"]["page"], "/")  # /blog is not a money page
        self.assertEqual(k["traffic_no_conversion"]["action_type"], "cro_change")
        self.assertEqual(k["low_engagement"]["page"], "/blog")
        self.assertNotIn("no_key_events", k)

    def test_no_key_events_at_all_is_a_tracking_fix(self):
        k = self.kinds(self.ga(key_events=0))
        self.assertEqual(k["no_key_events"]["action_type"], "tracking_fix")
        self.assertEqual(k["no_key_events"]["priority_group"], 1)
        self.assertNotIn("traffic_no_conversion", k)  # without any key event the page signal would be noise

    def test_converting_money_page_is_quiet(self):
        k = self.kinds(self.ga(home_keys=4))
        self.assertNotIn("traffic_no_conversion", k)

    def test_tracking_gap_is_informational(self):
        gsc = {"rows": [{"clicks": 150}]}
        k = self.kinds(self.ga(organic_sessions=40), gsc)
        self.assertIsNone(k["tracking_gap"]["action_type"])
        self.assertNotIn("tracking_gap", self.kinds(self.ga(organic_sessions=120), gsc))
        self.assertNotIn("tracking_gap", self.kinds(self.ga(organic_sessions=5), {"rows": [{"clicks": 20}]}))  # too little data

    def test_detect_reads_the_snapshot_and_marks_missing_ga4(self):
        c = tu.TempClient()
        try:
            res = opportunities.detect(c.state)
            self.assertIn("ga4", res["not_checked"])
            st.save_json(st.snapshot_dir(c.state) / "ga4.json", dict(self.ga(), source="ga4"))
            res = opportunities.detect(c.state)
            self.assertNotIn("ga4", res["not_checked"])
            self.assertIn("traffic_no_conversion", {i["kind"] for i in res["items"]})
        finally:
            shutil.rmtree(c.tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
