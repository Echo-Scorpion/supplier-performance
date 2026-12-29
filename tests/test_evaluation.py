import unittest

from tests.test_forecast import request, sample


def measure(rows):
    from supplier_performance.evaluation import evaluate

    return evaluate(
        {
            "schema": "history-v1",
            "source": "fictional",
            "holdout_start": "2027-01-01",
            "through": "2027-02-01",
            "rows": rows,
            "false_ready_cents": 1000,
            "false_alarm_cents": 200,
        }
    )


class EvaluationTest(unittest.TestCase):
    def test_simple_median_gets_same_approved_supplier_history(self):
        # Neither plant has direct supplier history. The shared group reports
        # 27 delays of three days and three of five days at each plant.
        rows = []
        for plant in ("East", "West"):
            rows.extend(
                dict(
                    r,
                    line=plant + "prior" + r["line"],
                    supplier="Other",
                    supplier_group="G",
                    plant=plant,
                )
                for r in sample()
            )
            for i in range(100):
                rows.append(
                    dict(
                        request(),
                        line=plant + str(i),
                        supplier_group="G",
                        plant=plant,
                        arrival="2027-01-12",
                        usable="2027-01-14" if i < 90 else "2027-01-16",
                    )
                )
        report = measure(rows)
        result = report["combined"]
        self.assertEqual(result["matched"], 200)
        self.assertEqual(result["p90_covered"], 180)
        self.assertFalse(report["target_pass"])
        self.assertEqual(result["best_control"], "cohort")
        self.assertEqual(result["models"]["cohort"]["mae"], 0.2)
        self.assertEqual(result["improvement"], 0)

    def test_twenty_percent_error_reduction_meets_the_inclusive_boundary(self):
        from datetime import date

        from supplier_performance import Projection, Strategy, evaluate

        rows = sample() + [dict(request(), arrival="2027-01-12", usable="2027-01-19")]
        report = evaluate(
            dict(schema="history-v1", holdout_start="2027-01-01", through="2027-01-20", rows=rows),
            strategy=Strategy("plus-four-v1", lambda *_: Projection(date(2027, 1, 15))),
        )
        score = report["combined"]
        self.assertEqual(score["models"][score["best_control"]]["mae"], 5)
        self.assertEqual(score["models"]["challenger"]["mae"], 4)
        self.assertEqual(score["improvement"], 0.2)
        self.assertTrue(report["full_line_checks"]["mae"])
        self.assertFalse(report["target_pass"])

    def test_ideal_signal_still_has_irreducible_discrete_error(self):
        from tools.sensitivity import noise_limits

        limits = noise_limits()
        self.assertEqual(limits["combinations"], 40)
        self.assertEqual(limits["minimum_expected_mae"], 36 / 40)
        self.assertEqual(limits["median_offset"], 0)
        self.assertEqual(limits["p90_offset"], 2)
        self.assertEqual(limits["p90_coverage"], 39 / 40)
        self.assertEqual(limits["previous_day_coverage"], 34 / 40)

    def test_decisions_after_need_date_never_join_prospective_metrics(self):
        result = measure(
            sample()
            + [
                {
                    **request(),
                    "decision": "2027-01-04",
                    "need_by": "2027-01-03",
                    "arrival": "2027-01-12",
                    "usable": "2027-01-14",
                }
            ]
        )
        self.assertEqual(result["combined"]["matched"], 0)
        self.assertEqual(result["abstained"], 1)
        self.assertIn("Need date", result["records"][0]["forecast"]["reason"])

    def test_independent_one_line_arithmetic(self):
        rows = sample() + [
            {
                **request(),
                "arrival": "2027-01-12",
                "usable": "2027-01-15",
                "portions": [["2027-01-12", 5], ["2027-01-15", 7]],
            }
        ]
        result = measure(rows)
        self.assertEqual(result["holdout"], 1)
        latest = result["combined"]["models"]["latest"]
        self.assertEqual((latest["bias"], latest["mae"], latest["late_pieces"]), (4, 4, 12))
        candidate = result["combined"]["models"]["challenger"]
        self.assertEqual(candidate["mae"], 1)
        self.assertEqual(candidate["late_pieces"], 7)
        self.assertEqual(candidate["false_ready"], 1)
        self.assertEqual(candidate["cost_cents"], 1000)
        self.assertEqual(result["combined"]["models"]["season_revision"]["mae"], 1)
        self.assertEqual(result["combined"]["actual_short_by_need"], 7)
        self.assertEqual(result["combined"]["known_shortage_n"], 1)
        self.assertEqual(result["combined"]["p90_covered"], 0)
        self.assertEqual(result["combined"]["probability_n"], 1)
        self.assertAlmostEqual(result["combined"]["brier"], 0.81)
        self.assertEqual(result["combined"]["arrival_mae"], 0)
        self.assertEqual(result["depth"]["20–49"]["matched"], 1)
        self.assertEqual(result["expedite"]["ordinary"]["matched"], 1)
        self.assertEqual(result["combined"]["probability_bands"][-1]["on_time"], 0)
        self.assertFalse(result["target_pass"])
        self.assertEqual(measure(list(reversed(rows))), result)

    def test_missing_labels_and_sparse_lanes_are_not_silent_wins(self):
        rows = sample() + [
            request(),
            {
                **request(),
                "line": "N2",
                "plant": "West",
                "arrival": "2027-01-10",
                "usable": "2027-01-10",
            },
        ]
        result = measure(rows)
        self.assertEqual(result["holdout"], 2)
        self.assertEqual(result["unresolved"], 1)
        self.assertEqual(result["abstained"], 1)
        self.assertEqual(result["combined"]["matched"], 0)
        self.assertFalse(result["full_line_checks"]["plant_p90"])
        self.assertFalse(result["target_pass"])

    def test_named_strategy_receives_only_visible_cohort_and_faces_unchanged_controls(self):
        from datetime import timedelta

        from supplier_performance import Projection, Strategy, evaluate

        calls = []

        def allowance(query, cohort):
            self.assertIsNone(query.arrival)
            self.assertIsNone(query.usable)
            self.assertEqual(query.portions, ())
            self.assertIsInstance(cohort, tuple)
            self.assertTrue(all(r.plant == query.plant and r.decision < query.decision for r in cohort))
            self.assertEqual(len(cohort), 31)
            held = next(r for r in cohort if r.line == "lag")
            self.assertIsNone(held.usable)
            self.assertIsNone(held.usable_recorded)
            self.assertEqual(held.portions, ())
            calls.append(query.line)
            # Independently specified allowance, four days after the revised commitment.
            return Projection(query.latest_due + timedelta(days=4))

        prior = sample()[0]
        rows = sample() + [
            dict(prior, line="lag", usable_recorded="2027-01-07", portions=[[prior["usable"], 12]]),
            dict(prior, line="elsewhere", plant="West"),
            dict(request(), line="peer", plant="North"),
            dict(
                request(),
                arrival="2027-01-12",
                usable="2027-01-15",
                portions=[["2027-01-12", 5], ["2027-01-15", 7]],
            ),
        ]
        document = dict(schema="history-v1", holdout_start="2027-01-01", through="2027-02-01", rows=rows)
        baseline = evaluate(document)
        result = evaluate(document, strategy=Strategy("plus-four-v1", allowance))
        self.assertEqual(calls, ["new"])
        self.assertEqual(result["strategy"], "plus-four-v1")
        a, b = baseline["combined"], result["combined"]
        self.assertEqual(b["matched"], 1)
        self.assertEqual(b["models"]["challenger"]["mae"], 0)
        self.assertEqual(b["models"]["challenger"]["late_pieces"], 0)
        self.assertEqual(b["models"]["challenger"]["false_ready"], 0)
        self.assertEqual(b["p90_n"], 0)
        self.assertIsNone(b["planning_coverage"])
        self.assertEqual(b["probability_n"], 0)
        for name, metrics in a["models"].items():
            if name != "challenger":
                self.assertEqual(metrics, b["models"][name])
        self.assertEqual(evaluate(document), baseline)

    def test_regime_change_suspends_automatic_date(self):
        from supplier_performance import predict

        rows = sample()
        rows.extend({**r, "line": "r" + r["line"], "usable": "2026-03-31"} for r in rows[-12:])
        result = predict(request(), rows)
        self.assertEqual(result["status"], "changed")
        self.assertIsNone(result["p50"])

    def test_unreported_clearance_cannot_be_matched(self):
        row = {
            **request(),
            "arrival": "2027-01-11",
            "usable": "2027-01-12",
            "usable_recorded": "2027-02-02",
        }
        r = measure(sample() + [row])
        self.assertEqual(r["unresolved"], 1)
        self.assertEqual(r["combined"]["probability_n"], 0)
        self.assertIsNone(r["combined"]["arrival_mae"])
