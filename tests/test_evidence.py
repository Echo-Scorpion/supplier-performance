import json
import unittest
from datetime import date
from pathlib import Path

from supplier_performance import analyze, load_packet

ROOT = Path(__file__).resolve().parents[1]


class EvidenceTest(unittest.TestCase):
    def test_open_due_population_and_changed_promise(self):
        from supplier_performance.evidence import evidence

        p = load_packet(ROOT / "examples/01-moved-promise")
        at_8 = evidence(analyze(p, as_of=date(2027, 1, 8)))
        self.assertEqual(at_8["scored_lines"], 0)
        self.assertEqual(
            at_8["due"]["original"],
            {"releases": 1, "misses": 1, "pieces_late": 4, "still_outstanding": 4},
        )
        self.assertEqual(at_8["due"]["frozen"]["releases"], 0)
        line = at_8["lines"][0]
        self.assertEqual(line["route"], "buyer")
        self.assertEqual(line["promises"][-1]["use"], "after arrival")
        self.assertEqual(line["promises"][-1]["source"], "promises.csv:4")
        self.assertEqual(line["receipts"][0]["source"], "receipts.csv:2")
        self.assertNotIn("2027-01-11", json.dumps(at_8))
