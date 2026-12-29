import json
import unittest
from copy import deepcopy

from tests.test_ledger import fixture, project


class HandoffTest(unittest.TestCase):
    def setUp(self):
        self.review = {**project(fixture()), "snapshot": "1" * 64}

    def test_delivery_time_must_match_an_actual_delivery_on_the_eligible_lot(self):
        from supplier_performance import planner_handoff, validate_handoff

        doc = fixture()
        reservation = doc["events"][-1]
        reservation["receipt"] = "B"
        doc["events"].append(dict(reservation, id="D", kind="deliver", at="2027-01-19T09:20-05:00"))
        base = planner_handoff({**project(doc, as_of="2027-01-19T09:30-05:00"), "snapshot": "1" * 64})
        self.assertIs(base["jobs"][0]["station_by_need"], False)
        validate_handoff(base)
        for when in ("2027-01-15T13:00-05:00", "2027-01-18T13:00-05:00", "2027-01-19T09:14-05:00"):
            with self.subTest(when=when):
                altered = deepcopy(base)
                altered["jobs"][0].update(station_completed_at=when, station_by_need=True)
                with self.assertRaisesRegex(ValueError, "station"):
                    validate_handoff(
                        altered,
                        expected_snapshot=base["snapshot"],
                        expected_as_of=base["as_of"],
                        expected_known_at=base["known_at"],
                    )

    def test_conserved_stock_does_not_prove_the_earlier_job_kept_its_allocation(self):
        from supplier_performance import planner_handoff, validate_handoff

        doc = fixture()
        doc["events"].pop()
        base = planner_handoff({**project(doc), "snapshot": "1" * 64})
        early, press = base["jobs"]
        self.assertEqual([early["short"], press["short"]], [0, 1])
        early["assignments"][0]["qty"], press["assignments"][0]["qty"] = 11, 25
        early["short"], press["short"] = 1, 0
        with self.assertRaisesRegex(ValueError, "allocation"):
            validate_handoff(base)

    def test_each_lot_needs_its_own_arrival_origin(self):
        from supplier_performance import planner_handoff, validate_handoff

        base = planner_handoff(self.review)
        first, second = base["releases"][0]["lots"]
        first["arrival_event"] = second["arrival_event"]
        with self.assertRaisesRegex(ValueError, "arrival"):
            validate_handoff(base)

    def test_station_evidence_keeps_partial_and_corrected_deliveries_separate(self):
        from supplier_performance import planner_handoff, validate_handoff

        doc = fixture()
        first = dict(doc["events"][-1], id="DA", kind="deliver", qty=5, at="2027-01-19T08:45-05:00")
        second = dict(first, id="DB", qty=7, at="2027-01-19T08:55-05:00")
        fix = dict(
            second,
            id="DC",
            supersedes="DB",
            reason="Gate log",
            at="2027-01-19T09:30-05:00",
            recorded_at="2027-01-19T09:40-05:00",
        )
        doc["events"].extend([first, second, fix])

        def read(as_of):
            review = project(doc, as_of=as_of, known_at=fix["recorded_at"])
            return planner_handoff({**review, "snapshot": "9" * 64})

        partial = read(doc["as_of"])
        self.assertEqual(partial["jobs"][0]["delivered"], 5)
        self.assertFalse(partial["jobs"][0]["material_ready"])
        self.assertIsNone(partial["jobs"][0]["station_completed_at"])
        complete = read("2027-01-19T09:35-05:00")
        self.assertTrue(complete["jobs"][0]["material_ready"])
        self.assertFalse(complete["jobs"][0]["station_by_need"])
        self.assertEqual(complete["jobs"][0]["station_completed_at"], "2027-01-19T14:30:00+00:00")
        events = complete["releases"][0]["lots"][0]["station_events"]
        self.assertEqual([e["id"] for e in events], ["DA", "DC"])
        for change in ({"id": "DA"}, {"qty": 6}, {"recorded_at": "2027-01-20T00:00Z"}, {"job": "Press"}):
            altered = deepcopy(complete)
            altered["releases"][0]["lots"][0]["station_events"][1].update(change)
            with self.assertRaisesRegex(ValueError, "station"):
                validate_handoff(altered)

    def test_equivalent_offset_does_not_change_assignment_priority(self):
        from supplier_performance import planner_handoff, validate_handoff

        doc = planner_handoff(self.review)
        doc["jobs"][1]["assignments"][0]["available_at"] = "2027-01-19T09:00:00-05:00"
        validate_handoff(doc)

    def test_no_penalties_prices_or_simulated_supply_in_planner_read(self):
        from supplier_performance import planner_handoff, validate_handoff

        self.review["options"] = {"hypothetical": "do not export"}
        result = planner_handoff(self.review)
        self.assertTrue(result["advisory_only"])
        self.assertEqual(result["schema"], "availability-v1")
        self.assertEqual(result["jobs"][1]["short"], 1)
        self.assertEqual(result["releases"][0]["stock"]["free"], 24)
        self.assertEqual(result["releases"][0]["lots"][0]["reservations"], {"Earlier": 12})
        self.assertEqual(result["releases"][0]["agreement_revision"], "A-12")
        self.assertFalse(result["jobs"][1]["material_ready"])
        for key in ("met_original", "supplier", "options", "events", "prices"):
            self.assertNotIn('"' + key + '"', json.dumps(result))
        validate_handoff(result, expected_snapshot="1" * 64, expected_as_of="2027-01-19T09:00:00-05:00")
        with self.assertRaisesRegex(ValueError, "snapshot"):
            validate_handoff(result, expected_snapshot="2" * 64)
        with self.assertRaisesRegex(ValueError, "cutoff"):
            validate_handoff(result, expected_as_of="2027-01-19T09:00:01-05:00")

    def test_receiver_independently_rejects_false_ready_or_double_use(self):
        from supplier_performance import planner_handoff, validate_handoff

        base = planner_handoff(self.review)
        for path, qty in [
            (["jobs", 1, "material_ready"], True),
            (["jobs", 1, "assignments", 0, "qty"], 25),
            (["jobs", 0, "reserved"], 0),
            (["releases", 0, "stock", "free"], 25),
            (["releases", 0, "lots", 0, "station_deliveries"], {"Press": 1}),
            (["releases", 0, "lots", 0, "held"], -1),
        ]:
            with self.subTest(path=path):
                changed = deepcopy(base)
                parent = changed
                for key in path[:-1]:
                    parent = parent[key]
                parent[path[-1]] = qty
                with self.assertRaises(ValueError):
                    validate_handoff(changed)
        self.assertEqual(base, planner_handoff(self.review))

    def test_missing_inventory_is_not_a_planner_read(self):
        from supplier_performance import planner_handoff
        from tests.test_planning import moved

        with self.assertRaisesRegex(ValueError, "timestamped"):
            planner_handoff(moved())
