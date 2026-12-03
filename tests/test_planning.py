"""Model-led planning: knowledge base, long queries, new checks, candidates and decisions (no network)."""
from __future__ import annotations

import json
import re
import unittest

import twwa_testutil as tu

import opportunities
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


if __name__ == "__main__":
    unittest.main()
