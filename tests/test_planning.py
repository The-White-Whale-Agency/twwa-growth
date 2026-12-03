"""Model-led planning: knowledge base, long queries, new checks, candidates and decisions (no network)."""
from __future__ import annotations

import json
import re
import shlex
import shutil
import tempfile
import unittest
from pathlib import Path

import twwa_testutil as tu

import opportunities
import plan
from twwa_lib import state as st


class PrinciplesTests(unittest.TestCase):
    def test_principle_ids_unique_and_sourced(self):
        text = (tu.ROOT / "references" / "principles.md").read_text(encoding="utf-8").split("\n## Как добавлять")[0]
        parts = re.split(r"^\*\*(P\d+)\.", text, flags=re.M)
        ids, blocks = parts[1::2], parts[2::2]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertGreaterEqual(len(ids), 17)
        unsourced = [i for i, b in zip(ids, blocks) if "Источник" not in b and "http" not in b]
        self.assertEqual(unsourced, [])


class LongQueryTests(unittest.TestCase):
    CFG = st.DEFAULT_CONFIG

    @staticmethod
    def row(query, page="https://x.example/a", impressions=10, clicks=1, position=12.0, branded=False):
        return {"query": query, "page": page, "impressions": impressions, "clicks": clicks, "position": position, "branded": branded}

    def found(self, rows):
        return {i["query"]: i for i in opportunities.long_queries(rows, self.CFG)}

    def test_long_and_question_queries_are_listed(self):
        got = self.found([self.row("was kostet fassade streichen"), self.row("stuckateur kosten"), self.row("stuckateur musterstadt"),
                          self.row(None), self.row("wohnung streichen"), self.row("muster betrieb gmbh team", branded=True)])
        self.assertEqual(sorted(got), ["stuckateur kosten", "was kostet fassade streichen"])
        self.assertTrue(got["stuckateur kosten"]["question"])
        self.assertTrue(got["was kostet fassade streichen"]["question"])

    def test_german_compound_with_price_word_counts(self):
        self.assertIn("dachsanierungskosten", self.found([self.row("dachsanierungskosten")]))

    def test_one_item_per_query_with_the_strongest_page(self):
        got = self.found([self.row("was kostet putz", page="https://x.example/a", impressions=10, position=20.0),
                          self.row("was kostet putz", page="https://x.example/b", impressions=30, position=8.0)])
        item = got["was kostet putz"]
        self.assertEqual((item["impressions"], item["clicks"], item["position"], item["page"]), (40, 2, 11.0, "https://x.example/b"))

    def test_sorted_by_impressions_and_capped(self):
        cfg = st.deep_merge(st.DEFAULT_CONFIG, {"thresholds": {"longtail": {"max_items": 2}}})
        rows = [self.row("a b c", impressions=1), self.row("d e f", impressions=9), self.row("g h i", impressions=5)]
        self.assertEqual([i["query"] for i in opportunities.long_queries(rows, cfg)], ["d e f", "g h i"])

    def test_detect_adds_the_list(self):
        c = tu.TempClient()
        try:
            st.save_json(st.snapshot_dir(c.state) / "gsc.json", {"source": "gsc", "rows": [self.row("was kostet putz")]})
            self.assertEqual([i["query"] for i in opportunities.detect(c.state)["long_queries"]], ["was kostet putz"])
        finally:
            c.cleanup()


class ProfileAndAiControlTests(unittest.TestCase):
    def setUp(self):
        self.c = tu.TempClient()
        self.addCleanup(self.c.cleanup)

    def kinds(self, profile=None, checks=None):
        if profile is not None:
            st.save_json(st.snapshot_dir(self.c.state) / "gbp.json", {"source": "gbp", "profile": profile, "reviews": {}})
        if checks is not None:
            cfg = st.load_json(self.c.state / "config.json", {})
            cfg["checks"] = checks
            st.save_json(self.c.state / "config.json", cfg)
        return {i["kind"]: i for i in opportunities.detect(self.c.state)["items"]}

    def test_missing_hours_and_services_are_reported(self):
        item = self.kinds(profile={"hours": None, "services": []})["gbp_profile_gap"]
        self.assertEqual((item["action_type"], item["priority_group"]), ("gbp_content_edit", 2))
        self.assertIn("Öffnungszeiten", item["reason_de"])
        self.assertIn("Leistungen", item["reason_de"])

    def test_filled_profile_is_quiet(self):
        self.assertNotIn("gbp_profile_gap", self.kinds(profile={"hours": {"periods": [{}]}, "services": ["x"]}))

    def test_manual_profile_without_these_fields_is_not_judged(self):
        self.assertNotIn("gbp_profile_gap", self.kinds(profile={"name": "x"}))

    def test_ai_control_unchecked_until_confirmed(self):
        item = self.kinds()["ai_control_unchecked"]
        self.assertIsNone(item["action_type"])
        self.assertNotIn("ai_control_unchecked", self.kinds(checks={"search_ai_control": "included"}))


class AnchorTests(unittest.TestCase):
    def audit(self, anchors):
        tmp = Path(tempfile.mkdtemp(prefix="twwa-anchor-"))
        self.addCleanup(shutil.rmtree, tmp, True)
        state = tmp / ".twwa-growth"
        st.save_json(state / "config.json", {"site": {"money_pages": ["/leistung"]}})
        dist = tmp / "dist"
        pages = {"index": anchors[0], "a": anchors[1], "b": anchors[2], "leistung": None}
        for name, text in pages.items():
            link = '<a href="/leistung">%s</a>' % text if text else ""
            path = dist / ("index.html" if name == "index" else "%s/index.html" % name)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("<html lang=de><head><title>%s</title></head><body><h1>%s</h1>%s</body></html>" % (name, name, link))
        _, res = tu.run_json("site_audit.py", "--state", str(state), "dist", str(dist), "--site", "https://x.example")
        return [f["id"] for f in res["findings"]]

    def test_one_anchor_text_on_a_money_page_is_reported(self):
        self.assertIn("tech.links.anchor_uniform", self.audit(["mehr", "mehr", "Mehr"]))

    def test_varied_anchor_texts_are_quiet(self):
        self.assertNotIn("tech.links.anchor_uniform", self.audit(["Fassade streichen", "mehr", "mehr"]))


def gsc_snapshot(state, rows, start="2026-08-17", end="2026-11-14"):
    st.save_json(st.snapshot_dir(state) / "gsc.json", {"source": "gsc", "rows": rows, "range": {"start": start, "end": end}})


class Planning(unittest.TestCase):
    """A fixture client with every earlier snapshot, finding and backlog removed."""

    def setUp(self):
        self.c = tu.TempClient()
        self.addCleanup(self.c.cleanup)
        shutil.rmtree(self.c.state / "snapshots", ignore_errors=True)
        shutil.rmtree(self.c.state / "teardowns", ignore_errors=True)
        st.save_json(self.c.state / "backlog.json", {"schema_version": 1, "items": []})
        (self.c.state / "actions.jsonl").write_text("")

    def opportunities(self, items, long_queries=()):
        st.save_json(st.snapshot_dir(self.c.state) / "opportunities.json", {"items": items, "long_queries": list(long_queries)})

    @staticmethod
    def striking(query, **extra):
        return dict({"kind": "striking_distance", "action_type": "page_refresh", "priority_group": 6, "query": query,
                     "page": "https://x.example/a", "impressions": 80, "position": 11.0, "reason_de": "Position 11: %s" % query}, **extra)

    def findings(self, findings):
        st.save_json(st.snapshot_dir(self.c.state) / "site.json", {"source": "site", "findings": findings})


class CandidateTests(Planning):
    def test_same_kind_candidates_both_survive(self):
        self.opportunities([self.striking("putz kosten"), self.striking("fassade streichen")])
        ids = [c["id"] for c in plan.candidates(self.c.state)["candidates"]]
        self.assertEqual(ids, ["opp:striking_distance:putz kosten", "opp:striking_distance:fassade streichen"])

    def test_same_finding_on_two_pages_survives(self):
        f = {"id": "tech.links.orphan", "status": "verified", "severity": "P3", "title_de": "Seite ohne Links", "action_type": "tech_fix"}
        self.findings([dict(f, evidence={"url": "https://x.example/a"}), dict(f, evidence={"url": "https://x.example/b"})])
        got = plan.candidates(self.c.state)["candidates"]
        self.assertEqual(len({c["id"] for c in got}), 2)
        self.assertEqual({c["ref"] for c in got}, {"tech.links.orphan"})

    def test_empty_state_is_little_data(self):
        res = plan.candidates(self.c.state)
        self.assertEqual((res["mode"], res["candidates"], res["long_queries"], res["history"]), ("little_data", [], [], []))
        self.assertEqual(res["slots"], 5)

    def test_facts_without_a_ranking(self):
        self.opportunities([self.striking("putz kosten")], long_queries=[{"query": "was kostet putz"}])
        res = plan.candidates(self.c.state)
        item = res["candidates"][0]
        self.assertNotIn("priority", item)
        self.assertEqual(item["facts"], {"impressions": 80, "position": 11.0})
        self.assertEqual(item["queries"], ["putz kosten"])
        self.assertEqual(res["long_queries"], [{"query": "was kostet putz"}])

    def test_item_without_action_type_becomes_a_note(self):
        self.opportunities([{"kind": "ai_control_unchecked", "action_type": None, "priority_group": 3, "reason_de": "Einstellung prüfen"}])
        res = plan.candidates(self.c.state)
        self.assertEqual(res["candidates"], [])
        self.assertIn("Einstellung prüfen", res["notes"])

    def test_mode_data_above_threshold(self):
        gsc_snapshot(self.c.state, [{"query": "q", "page": "p", "clicks": 400, "impressions": 4000, "position": 5}])
        self.assertEqual(plan.candidates(self.c.state)["mode"], "data")  # 400 clicks in 90 days = 124 per 28

    def test_mode_little_data_below_threshold(self):
        gsc_snapshot(self.c.state, [{"query": "q", "page": "p", "clicks": 17, "impressions": 468, "position": 9}])
        self.assertEqual(plan.candidates(self.c.state)["mode"], "little_data")

    def test_old_teardown_is_left_out_with_a_note(self):
        st.save_json(self.c.state / "backlog.json", {"items": [{"key": "tech_fix:speed", "source": "teardown", "status": "open",
                     "action_type": "tech_fix", "reason_de": "x", "queries": ["q"], "priority": 3.0}]})
        res = plan.candidates(self.c.state)
        self.assertEqual(res["candidates"], [])
        self.assertTrue(any("Teardown" in n for n in res["notes"]))


class DecisionTests(Planning):
    def setUp(self):
        super().setUp()
        self.opportunities([self.striking("q%d" % i) for i in range(6)])
        self.findings([{"id": "tech.noindex", "status": "verified", "severity": "P1", "title_de": "Startseite ist noindex",
                        "action_type": "tech_fix", "evidence": {"url": "https://x.example/"}}])
        self.p1 = "finding:tech.noindex:https://x.example/"

    @staticmethod
    def pick(cid, **extra):
        return dict({"id": cid, "why_de": "Seite fast auf Seite eins", "numbers_de": "80 Impressionen, Position 11",
                     "confidence": "medium", "expected_de": "mehr Klicks", "check_after_days": 28, "principles": ["P10"]}, **extra)

    def decide(self, doc):
        path = self.c.tmp / "decision.json"
        path.write_text(doc if isinstance(doc, str) else json.dumps(doc), encoding="utf-8")
        return tu.run("plan.py", "--state", str(self.c.state), "decide", "--file", str(path))

    def rejected(self, doc, expect, code=2):
        got, out, err = self.decide(doc)
        self.assertEqual(got, code, out + err)
        self.assertIn(expect, out + err)
        self.assertNotIn("Traceback", err)
        self.assertFalse((self.c.state / "decisions.jsonl").exists())

    def doc(self, *ids, **extra):
        return {"selected": [self.pick(i, **extra) for i in ids], "deferred_de": "Rest hat weniger Nachfrage"}

    def test_unknown_id_is_rejected(self):
        self.rejected(self.doc(self.p1, "opp:invented"), "opp:invented")

    def test_leaving_out_a_p1_is_rejected(self):
        self.rejected(self.doc("opp:striking_distance:q1"), "P1")

    def test_more_than_the_free_slots_is_rejected(self):
        self.rejected(self.doc(self.p1, *["opp:striking_distance:q%d" % i for i in range(5)]), "5")

    def test_missing_reason_and_bad_confidence_are_rejected(self):
        self.rejected(self.doc(self.p1, why_de=""), "why_de")
        self.rejected(self.doc(self.p1, confidence="sure"), "confidence")
        self.rejected(self.doc(self.p1, check_after_days=True), "check_after_days")
        self.rejected({"selected": [self.pick(self.p1)]}, "deferred_de")
        self.rejected({"selected": "x", "deferred_de": "y"}, "selected")
        self.rejected({"selected": [self.pick(self.p1), self.pick(self.p1)], "deferred_de": "y"}, "twice")

    def test_broken_json_gives_a_message(self):
        self.rejected("{nope", "JSON")

    def test_stop_blocks_the_decision(self):
        (self.c.state / "STOP").write_text("halt")
        self.rejected(self.doc(self.p1), "STOP", code=4)

    def test_valid_decision_is_recorded_and_remembered(self):
        code, out, err = self.decide(self.doc(self.p1, "opp:striking_distance:q1"))
        self.assertEqual(code, 0, err)
        self.assertEqual(out.count("twwa_actions.py"), 2)
        self.assertIn("--p1", out)
        self.assertIn("--window 28", out)
        lines = (self.c.state / "decisions.jsonl").read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 1)
        hist = plan.candidates(self.c.state)["history"]
        self.assertEqual([i["id"] for i in hist[0]["selected"]], [self.p1, "opp:striking_distance:q1"])
        self.assertNotIn("action_state", hist[0]["selected"][0])

    def test_history_shows_what_happened_and_open_actions_leave_the_list(self):
        self.decide(self.doc(self.p1))
        (self.c.state / "actions.jsonl").write_text("\n".join(json.dumps(e) for e in [
            {"ts": "2026-11-17T10:00:00Z", "action_id": "2026-11-a01", "event": "proposed", "type": "tech_fix", "title_de": "Startseite ist noindex"},
            {"ts": "2026-11-17T11:00:00Z", "action_id": "2026-11-a01", "event": "shipped"}]) + "\n")
        res = plan.candidates(self.c.state)
        self.assertEqual(res["history"][0]["selected"][0]["action_state"], "shipped")
        self.assertNotIn(self.p1, [c["id"] for c in res["candidates"]])
        self.assertTrue(any("2026-11-a01" in n for n in res["notes"]))

    def test_outside_text_cannot_run_shell_commands(self):
        evil = "preis $(touch pwned) `id`"
        self.opportunities([self.striking(evil)])
        _, out, _ = self.decide(self.doc(self.p1, "opp:striking_distance:" + evil, why_de="kostet $HOME"))
        line = [l for l in out.splitlines() if "--queries" in l][0].strip()
        self.assertNotIn('"preis', line)
        args = shlex.split(line)
        self.assertEqual(args[args.index("--queries") + 1], evil)
        self.assertIn("'kostet $HOME", line)


class RunningWorkTests(Planning):
    """A pick is followed by its candidate id, not by its title."""

    def pick_and_propose(self, *ids):
        path = self.c.tmp / "decision.json"
        path.write_text(json.dumps({"selected": [DecisionTests.pick(i) for i in ids], "deferred_de": "Rest"}), encoding="utf-8")
        code, out, err = tu.run("plan.py", "--state", str(self.c.state), "decide", "--file", str(path))
        self.assertEqual(code, 0, err)
        for line in out.strip().splitlines():
            code, o, e = tu.run("twwa_actions.py", "--state", str(self.c.state), *shlex.split(line)[2:])
            self.assertEqual(code, 0, o + e)

    def ids(self):
        return [c["id"] for c in plan.candidates(self.c.state)["candidates"]]

    def two_orphans(self):
        f = {"id": "tech.links.orphan", "status": "verified", "severity": "P3", "title_de": "Seite ohne interne Links", "action_type": "tech_fix"}
        self.findings([dict(f, evidence={"url": "https://x.example/a"}), dict(f, evidence={"url": "https://x.example/b"})])
        return ["finding:tech.links.orphan:https://x.example/%s" % x for x in "ab"]

    def test_same_titled_finding_on_another_page_stays(self):
        a, b = self.two_orphans()
        self.pick_and_propose(a)
        self.assertEqual(self.ids(), [b])

    def test_two_same_titled_picks_become_two_actions(self):
        a, b = self.two_orphans()
        self.pick_and_propose(a, b)
        events = st.read_jsonl(self.c.state / "actions.jsonl")
        self.assertEqual(len({e["action_id"] for e in events}), 2)

    def test_two_content_edits_on_one_page_are_refused_at_decision_time(self):
        self.opportunities([self.striking("putz kosten"), self.striking("fassade streichen")])
        path = self.c.tmp / "decision.json"
        path.write_text(json.dumps({"selected": [DecisionTests.pick("opp:striking_distance:" + q) for q in ("putz kosten", "fassade streichen")],
                                    "deferred_de": "Rest"}), encoding="utf-8")
        code, _, err = tu.run("plan.py", "--state", str(self.c.state), "decide", "--file", str(path))
        self.assertEqual(code, 2)
        self.assertIn("/a;", err)
        self.assertFalse((self.c.state / "decisions.jsonl").exists())

    def test_pages_are_stored_as_site_paths(self):
        self.opportunities([self.striking("putz kosten", page="https://x.example/leistung/putz#preise")])
        self.pick_and_propose("opp:striking_distance:putz kosten")
        self.assertEqual(st.read_jsonl(self.c.state / "actions.jsonl")[0]["pages_affected"], ["/leistung/putz"])

    def test_new_numbers_in_the_title_do_not_lose_the_action(self):
        self.opportunities([self.striking("putz kosten", reason_de="Position 11.0 bei 80 Impressionen")])
        self.pick_and_propose("opp:striking_distance:putz kosten")
        self.opportunities([self.striking("putz kosten", reason_de="Position 9.4 bei 120 Impressionen", impressions=120)])
        res = plan.candidates(self.c.state)
        self.assertEqual(res["candidates"], [])
        self.assertEqual(res["history"][0]["selected"][0]["action_state"], "proposed")

    def test_written_scope_offer_is_not_offered_again(self):
        (self.c.state / "teardowns" / "2026-11-17").mkdir(parents=True)
        st.save_json(self.c.state / "backlog.json", {"items": [{"key": "onpage_rewrite:dedicated_page", "source": "teardown", "status": "open",
                     "action_type": "onpage_rewrite", "reason_de": "eigene Seite fehlt", "queries": ["q"], "scope_proposal": True}]})
        self.pick_and_propose("teardown:onpage_rewrite:dedicated_page")
        res = plan.candidates(self.c.state)
        self.assertEqual(res["candidates"], [])
        self.assertTrue(any("Angebot" in n for n in res["notes"]))


if __name__ == "__main__":
    unittest.main()
