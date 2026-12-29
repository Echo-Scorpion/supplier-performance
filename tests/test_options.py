import json
import unittest
from pathlib import Path

from supplier_performance.ledger import replay

ROOT = Path(__file__).resolve().parents[1] / "scenarios"


class OptionTest(unittest.TestCase):
    def test_revising_an_intervention_cannot_rewrite_the_captured_evidence(self):
        from supplier_performance import capture, snapshot_report

        inputs = capture(ROOT / "competing-jobs.json", options=self.options)
        result = snapshot_report(inputs)
        self.options["options"][0]["cost_cents"] = 1
        self.assertEqual(inputs["options"]["options"][0]["cost_cents"], 2500)
        self.assertEqual(result["options"]["assumptions"]["options"][0]["cost_cents"], 2500)
        inputs["options"]["options"][0]["actions"][0]["qty"] = 1
        self.assertEqual(result["options"]["options"][0]["actions"][0]["qty"], 2)
        result["options"]["options"][0]["actions"][0]["qty"] = 3
        self.assertEqual(inputs["options"]["options"][0]["actions"][0]["qty"], 1)

    def test_cancelled_line_cannot_be_reused_to_transfer_unarrived_supply(self):
        self.doc["events"].append(
            {"id": "C", "line": "Spare", "kind": "cancel", "at": "2027-01-29T11:00Z"}
        )
        self.options["supplies"][0]["id"] = "Spare"
        transfer = self.options["options"][2]
        self.options["options"] = [transfer]
        transfer["actions"][0]["to"] = "West"
        with self.assertRaisesRegex(ValueError, "supply"):
            self.run_options()
        self.options["supplies"][0]["id"] = "Friday"
        transfer["actions"][0]["line"] = "Friday"
        with self.assertRaisesRegex(ValueError, "free stock"):
            self.run_options()

    def test_retaining_a_revision_name_does_not_allow_substituting_windows(self):
        from supplier_performance import compare_options

        result = replay(self.doc)
        self.doc["plants"]["East"]["windows"] = [["08:00", "10:00"]]
        with self.assertRaisesRegex(ValueError, "calendar revision differs"):
            compare_options(result, self.doc["plants"], self.options)

    def test_partial_threshold_and_explicit_inspection_capacity(self):
        from supplier_performance import capture, snapshot_report
        from tools.generate_history import threshold_history

        def docs(file):
            return json.loads((ROOT / file).read_bytes())

        result = snapshot_report(
            capture(
                ROOT / "quantity-review.json",
                options=docs("quality-options.json"),
                requests=docs("quantity-requests.json"),
                history=threshold_history(),
            )
        )
        row = next(r for r in result["lines"] if r["line"] == "Threshold")
        first, whole = row["forecasts"]
        self.assertEqual(whole["status"], "insufficient")
        self.assertAlmostEqual(first["probability_by_need"], 20 / 24)
        actions = result["options"]
        rush, inspect = actions["options"]
        self.assertEqual(
            docs("quantity-review.expected.json"),
            {
                "met_original": result["met_original"],
                "met_frozen": result["met_frozen"],
                "scored_lines": result["scored_lines"],
                "arrived": row["received"],
                "cleared": row["cleared"],
                "short": result["jobs"][0]["short"],
                "awaiting_arrival_for_30": first["awaiting_arrival"],
                "waiting_for_30": first["pending_clearance"],
                "arrival_for_30": first["arrival"],
                "estimated_clearance_median": first["p50"],
                "estimated_clearance_p90": first["p90"],
                "documented_station_delivery": result["jobs"][0]["material_ready"],
                "baseline_short": actions["baseline"]["short"],
                "rush_short": rush["short"],
                "check_short": inspect["short"],
                "review_first": actions["review_first"],
                "check_net_cents": inspect["net_cents"],
            },
        )
        self.assertFalse(inspect["jobs"][0]["material_ready"])
        self.assertEqual(inspect["slot_use"]["Fast"], 10)
        self.assertEqual(inspect["slot_use"]["Routine"], 5)

    def test_one_inspection_slot_cannot_release_two_lots_twice(self):
        self.doc = json.loads((ROOT / "quantity-review.json").read_bytes())
        self.options = json.loads((ROOT / "quality-options.json").read_bytes())
        action = self.options["options"][1]["actions"][0]
        self.options["options"][1]["actions"].append({**action, "qty": 1})
        with self.assertRaisesRegex(ValueError, "capacity"):
            self.run_options()
        self.options["options"][1]["actions"].pop()
        action["slot"] = "Unknown"
        with self.assertRaisesRegex(ValueError, "slot"):
            self.run_options()

    def setUp(self):
        self.doc = json.loads((ROOT / "competing-jobs.json").read_bytes())
        self.options = json.loads((ROOT / "compare-options.json").read_bytes())

    def run_options(self):
        from supplier_performance.options import compare_options

        return compare_options(replay(self.doc), self.doc["plants"], self.options)

    def test_advisory_options_and_competing_demand(self):
        outcomes = self.run_options()
        baseline = outcomes["baseline"]
        self.assertEqual([j["short"] for j in baseline["jobs"]], [0, 2, 2, 0])
        self.assertEqual(baseline["late"], 4)
        first, both, transfer, alternate, shift = outcomes["options"]
        self.assertEqual(first["short"], 4)
        self.assertEqual(first["jobs"][1]["assignments"][-1]["line"], "Monday")
        self.assertEqual(first["net_cents"], -2500)
        self.assertEqual(both["short"], 0)
        self.assertEqual(both["net_cents"], 24000)
        self.assertEqual(transfer["short"], 3)
        self.assertEqual(transfer["new_shortages"], ["44"])
        self.assertEqual(alternate["short"], 2)
        self.assertEqual(shift["short"], 0)
        self.assertEqual(shift["short_original"], 4)
        self.assertEqual(shift["net_cents"], -12000)
        self.assertEqual(outcomes["review_first"], "Advance both balances")
        self.assertTrue(all(not j["material_ready"] for j in both["jobs"]))

    def test_overdraw_double_use_and_cutoff_are_rejected(self):
        for index, data, error in [
            (2, {"qty": 4}, "free"),
            (1, {"qty": 3}, "supply"),
            (0, {"arrive_at": "2027-02-03T15:00Z", "available_at": "2027-02-04T07:00Z"}, "receiving"),
        ]:
            self.setUp()
            self.options["options"][index]["actions"][0].update(data)
            with self.assertRaisesRegex(ValueError, error):
                self.run_options()
        self.setUp()
        self.options["supplies"][1]["qty"] = 4
        with self.assertRaisesRegex(ValueError, "outstanding"):
            self.run_options()
