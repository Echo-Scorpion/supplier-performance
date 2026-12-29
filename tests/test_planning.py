import json
import unittest
from copy import deepcopy
from pathlib import Path

from supplier_performance.workflow import capture, snapshot_report
from tests.test_forecast import sample
from tests.test_ledger import fixture, project

ROOT = Path(__file__).resolve().parents[1]


def moved():
    return snapshot_report(capture(ROOT / "examples/01-moved-promise", as_of="2027-01-09"))


def new_release():
    return {
        "schema": "supply-v1",
        "as_of": "2027-01-04T09:00Z",
        "plants": {"East": {"zone": "UTC", "revision": "1", "windows": [["08:00", "17:00"]]}},
        "orders": [
            {
                "line": "Next",
                "qty": 12,
                "plant": "East",
                "supplier": "Bay",
                "part": "Clip",
                "unit": "pc",
                "at": "2027-01-01T09:00Z",
            }
        ],
        "events": [
            {
                "kind": "promise",
                "id": "P1",
                "line": "Next",
                "at": "2027-01-01T10:00Z",
                "due": "2027-01-09",
            },
            {
                "kind": "promise",
                "id": "P2",
                "line": "Next",
                "at": "2027-01-03T10:00Z",
                "due": "2027-01-11",
            },
        ],
    }


class PlanningTest(unittest.TestCase):
    def test_forecast_must_check_projected_receiving_against_need_even_if_median_is_later(self):
        from datetime import date, timedelta

        from supplier_performance.planning import attach_requests

        doc = new_release()
        doc["plants"]["East"]["closed"] = [f"2027-01-{d}" for d in range(12, 16)]
        history = sample()
        for i, row in enumerate(history):
            due = date.fromisoformat(row["latest_due"])
            row["usable"] = (due + timedelta(days=3 if i < 12 else 7)).isoformat()
        # Every truck is one day past its revised date. Twelve of thirty once
        # cleared by day three. This January the gate stays closed until day seven.
        requests = [dict(line="Next", required_qty=12, need_by=f"2027-01-{d}") for d in (14, 18)]
        view = attach_requests(
            project(doc),
            {"schema": "requests-v1", "requests": requests},
            {"schema": "history-v1", "rows": history},
        )
        blocked, possible = view["lines"][0]["forecasts"]
        self.assertEqual(blocked["arrival_p50"], "2027-01-12")
        self.assertEqual(blocked["projected_receiving"], "2027-01-18T08:00:00+00:00")
        self.assertEqual(blocked["status"], "insufficient")
        self.assertIn("receiving", blocked["reason"])
        for key in ("probability_by_need", "p50", "p90", "planning_date", "planning_probability"):
            self.assertIsNone(blocked[key])
        self.assertEqual(possible["status"], "forecast")
        self.assertEqual(possible["p50"], "2027-01-18")
        self.assertEqual((possible["free"], possible["short_free"]), (0, 12))

    def test_closure_known_at_issue_is_checked_at_the_predicted_arrival(self):
        from supplier_performance import forecast

        doc = new_release()
        doc["plants"]["East"]["closed"] = [f"2027-01-{d}" for d in range(12, 16)]
        # Force the same JSON boundary as a separate offline planning caller.
        review = json.loads(json.dumps(project(doc)))
        result = forecast(review, line="Next", required_qty=12, need_by="2027-01-14", history=sample())
        self.assertEqual(result["status"], "insufficient")
        self.assertEqual(result["arrival_p50"], "2027-01-12")
        self.assertEqual(result["projected_receiving"], "2027-01-18T08:00:00+00:00")
        self.assertIn("receiving", result["reason"])
        self.assertIsNone(result["p50"])
        self.assertIsNone(result["p90"])
        self.assertIsNone(result["probability_by_need"])
        self.assertEqual(result["free"], 0)

    def test_rejected_pieces_do_not_await_inspection(self):
        from supplier_performance import forecast

        doc = new_release()
        doc["as_of"] = "2027-01-12T14:00Z"
        for i, (kind, qty) in enumerate([("arrive", 12), ("receive", 12), ("clear", 8), ("reject", 4)]):
            doc["events"].append(
                dict(line="Next", receipt="L", id=str(i), kind=kind, qty=qty, at=f"2027-01-12T10:0{i}Z")
            )
        result = forecast(
            project(doc), line="Next", required_qty=12, need_by="2027-01-14", history=sample()
        )
        self.assertEqual(result["status"], "insufficient")
        self.assertEqual((result["free"], result["short_free"]), (8, 4))
        self.assertEqual(result["pending_clearance"], 0)

    def test_attaching_a_second_batch_never_changes_earlier_results(self):
        from supplier_performance.planning import attach_requests

        req = dict(line="Next", required_qty=12, need_by="2027-01-14")
        requests = {"schema": "requests-v1", "requests": [req]}
        first = attach_requests(project(new_release()), requests)
        expected = deepcopy(first)
        second = attach_requests(first, requests)
        self.assertEqual(first, expected)
        self.assertEqual(second, first)

    def test_external_median_leaves_stock_and_calendar_floor_intact(self):
        from datetime import date

        from supplier_performance import Projection, Strategy, forecast

        data = new_release()
        request = dict(line="Next", required_qty=12, need_by="2027-01-19", history=sample())
        chosen = Strategy("test-v1", lambda *_: Projection(date(2027, 1, 15), date(2027, 1, 19), 0.95))
        result = forecast(project(data), **request, strategy=chosen)
        self.assertEqual(result["strategy"], "test-v1")
        self.assertEqual(result["p50"], "2027-01-15")
        self.assertEqual(result["p90"], "2027-01-19")
        self.assertEqual(result["probability_by_need"], 0.95)
        self.assertIsNone(result["planning_date"])
        self.assertEqual(result["short_free"], 12)
        data["plants"]["East"]["closed"] = [f"2027-01-{d:02}" for d in range(4, 16)]
        blocked = forecast(project(data), **request, strategy=chosen)
        self.assertEqual(blocked["status"], "insufficient")
        self.assertIsNone(blocked["p50"])
        self.assertEqual(blocked["short_free"], 12)

    def test_receiver_closure_is_a_hard_floor_for_missing_quantity(self):
        from supplier_performance import forecast

        doc = new_release()
        doc["as_of"] = "2027-01-12T17:15Z"
        # Physically arrived on the expected day, but the next opportunity is the 18th.
        doc["plants"]["East"]["closed"] = ["2027-01-13", "2027-01-14", "2027-01-15"]
        doc["events"].append(
            {
                "line": "Next",
                "id": "gate",
                "kind": "arrive",
                "at": "2027-01-12T17:10Z",
                "receipt": "gate1",
                "qty": 12,
            }
        )
        answer = forecast(
            project(doc), line="Next", required_qty=12, need_by="2027-01-14", history=sample()
        )
        self.assertIsNone(answer["p50"])
        self.assertIn("receiving", answer["reason"])
        self.assertEqual(answer["earliest_receiving"], "2027-01-18T08:00:00+00:00")
        self.assertIsNone(answer["probability_by_need"])
        self.assertEqual(answer["status"], "insufficient")

    def test_unknown_inventory_does_not_become_available_stock(self):
        from supplier_performance import forecast

        review = moved()
        request = dict(line="P1", required_qty=8, need_by="2027-01-09")
        answer = forecast(review, **request)
        self.assertEqual(answer["cleared"], 6)
        self.assertEqual(answer["pending_clearance"], 2)
        self.assertEqual(answer["awaiting_arrival"], 0)
        self.assertEqual(answer["arrival"], "2027-01-09")
        self.assertIsNone(answer["free"])
        self.assertIsNone(answer["cleared_on"])
        self.assertEqual(answer["status"], "insufficient")
        self.assertEqual(forecast(review, **{**request, "required_qty": 6})["cleared_on"], "2027-01-05")
        self.assertNotIn("material_ready", answer)
        with self.assertRaisesRegex(ValueError, "quantity|threshold"):
            forecast(review, **{**request, "required_qty": 11})

    def test_forecast_horizon_uses_completed_local_days_only(self):
        from supplier_performance import forecast

        review = project(new_release())
        request = dict(line="Next", required_qty=12, need_by="2027-01-14")
        hide = dict(sample()[0], line="later", usable_recorded="2027-01-04")
        original = deepcopy(review)
        result = forecast(review, history=sample() + [hide], **request)
        self.assertEqual(result["completed"], 30)
        self.assertEqual(result["censored"], 1)
        self.assertEqual(result["p50"], "2027-01-14")
        self.assertEqual(result["latest_due"], "2027-01-11")
        self.assertEqual(result["free"], 0)
        self.assertEqual(review, original)

    def test_restated_review_cannot_be_an_original_forecast(self):
        from supplier_performance import forecast

        review = project(new_release(), known_at="2027-02-01T00:00Z")
        answer = forecast(review, line="Next", required_qty=12, need_by="2027-01-14", history=sample())
        self.assertEqual(answer["status"], "insufficient")
        self.assertIn("restated", answer["reason"].lower())

    def test_current_free_and_gross_threshold_are_distinct(self):
        from supplier_performance import forecast

        item = forecast(project(fixture()), line="PO-10", required_qty=25, need_by="2027-01-19")
        self.assertEqual(item["cleared_on"], "2027-01-19")
        self.assertEqual(item["cleared"], 36)
        self.assertEqual(item["free"], 24)
        self.assertEqual(item["short_free"], 1)
        self.assertEqual(item["status"], "observed")

    def test_later_job_excluded_on_restatement(self):
        doc = fixture()
        doc["jobs"].append({**doc["jobs"][1], "job": "New", "recorded_at": "2027-01-20T00:00Z"})
        self.assertEqual(len(project(doc, known_at="2027-01-22T00:00Z")["jobs"]), 2)

    def test_review_and_sidecar_cannot_silently_disagree(self):
        from supplier_performance.planning import attach_requests

        req = dict(line="Next", required_qty=12, need_by="2027-01-14", plant="West")
        review = project(new_release())
        with self.assertRaisesRegex(ValueError, "plant"):
            attach_requests(review, {"schema": "requests-v1", "requests": [req]})
        with self.assertRaisesRegex(ValueError, "unknown"):
            attach_requests(review, {"schema": "requests-v1", "requests": [{**req, "line": "Z"}]})
        req.pop("plant")
        history = {"schema": "history-v1", "rows": sample()}
        enriched = attach_requests(review, {"schema": "requests-v1", "requests": [req]}, history)
        self.assertNotIn("forecasts", review["lines"][0])
        self.assertEqual(enriched["lines"][0]["forecasts"][0]["p50"], "2027-01-14")
        self.assertNotIn("2026-", json.dumps(enriched))
        self.assertEqual(enriched["scored_lines"], review["scored_lines"])
