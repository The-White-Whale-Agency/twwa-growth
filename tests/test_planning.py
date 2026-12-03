"""Model-led planning: knowledge base, long queries, new checks, candidates and decisions (no network)."""
from __future__ import annotations

import json
import re
import unittest

import twwa_testutil as tu


class PrinciplesTests(unittest.TestCase):
    def test_principle_ids_unique_and_sourced(self):
        text = (tu.ROOT / "references" / "principles.md").read_text(encoding="utf-8").split("\n## Как добавлять")[0]
        parts = re.split(r"^\*\*(P\d+)\.", text, flags=re.M)
        ids, blocks = parts[1::2], parts[2::2]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertGreaterEqual(len(ids), 17)
        unsourced = [i for i, b in zip(ids, blocks) if "Источник" not in b and "http" not in b]
        self.assertEqual(unsourced, [])


if __name__ == "__main__":
    unittest.main()
