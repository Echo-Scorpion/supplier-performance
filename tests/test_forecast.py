import unittest
from copy import deepcopy
from datetime import date, timedelta


def sample():
    rows = []
    for i in range(30):
        ordered = date(2026, 1, 1) + timedelta(days=i)

        def step(n):
            return (ordered + timedelta(days=n)).isoformat()

        rows.append(
            dict(
                line=str(i),
                plant="East",
                part="Clip",
                supplier="Bay",
                unit="pc",
                ordered=step(0),
                decision=step(3),
                confirmed=step(2),
                qty=12,
                required_qty=12,
                original_due=step(8),
                latest_due=step(10),
                need_by=step(12),
                arrival=step(11),
                usable=step(13 if i < 27 else 15),
            )
        )
    return rows


def request():
    return dict(
        line="new",
        supplier="Bay",
        plant="East",
        part="Clip",
        unit="pc",
        qty=12,
        ordered="2027-01-01",
        decision="2027-01-04",
        confirmed="2027-01-03",
        required_qty=12,
        original_due="2027-01-09",
        latest_due="2027-01-11",
        need_by="2027-01-14",
    )


class ForecastTest(unittest.TestCase):
    def test_external_strategy_cannot_fill_gaps_or_inject_stock(self):
        from supplier_performance import Projection, Strategy, predict

        rows = sample()
        never = Strategy("skip-v1", lambda *_: self.fail("Strategy should not be called"))
        self.assertEqual(predict(request(), [], strategy=never)["status"], "insufficient")
        complete = dict(request(), arrival="2027-01-03", usable="2027-01-04")
        self.assertEqual(predict(complete, rows, strategy=never)["status"], "observed")
        abstain = predict(request(), rows, strategy=Strategy("pass-v1", lambda *_: None))
        self.assertEqual(abstain["status"], "insufficient")
        self.assertIsNone(abstain["p50"])
        self.assertIsNone(abstain["p90"])
        self.assertIsNone(abstain["probability_by_need"])
        with self.assertRaises(ValueError):
            Strategy("", lambda *_: None)
        day = date(2027, 1, 14)
        for output in (
            {"p50": "2027-01-14", "ready": True},
            Projection(date(2027, 1, 4)),
            Projection(date(2027, 1, 11)),
            Projection(day, date(2027, 1, 13)),
            Projection(day, probability_by_need=float("nan")),
            Projection(day, probability_by_need=True),
            Projection(day, probability_by_need=0.4),
            Projection(day, day, 0.7),
        ):
            with self.subTest(output=output), self.assertRaisesRegex(ValueError, "Strategy"):
                predict(request(), rows, strategy=Strategy("bad-v1", lambda *_, result=output: result))

    def test_absent_delivery_cannot_use_already_arrived_inspection_cases(self):
        from supplier_performance import predict

        # Every precedent had arrived by the end of day +1. This release has not.
        result = predict({**request(), "decision": "2027-01-12"}, sample())
        self.assertEqual(result["status"], "insufficient")
        self.assertIsNone(result["p50"])

    def test_explicit_fallback_groups_never_mix_inspection_or_expedite(self):
        from supplier_performance import predict

        other = [
            {**r, "supplier": "Other", "supplier_group": "regional", "inspection": "visual"}
            for r in sample()
        ]
        q = {**request(), "supplier_group": "regional", "inspection": "visual"}
        self.assertIn("supplier group", predict(q, other)["cohort"])
        for change in ({"inspection": "test"}, {"expedited": True}, {"supplier_group": "unrelated"}):
            self.assertEqual(predict({**q, **change}, other)["status"], "insufficient")

    def test_predict_joint_clearance_and_physical_separately(self):
        from supplier_performance import predict

        result = predict(request(), sample())
        self.assertEqual(result["status"], "forecast")
        self.assertEqual(result["arrival_p50"], "2027-01-12")
        self.assertEqual(result["p50"], "2027-01-14")
        self.assertEqual(result["p90"], "2027-01-14")
        self.assertAlmostEqual(result["probability_by_need"], 0.9)
        self.assertEqual(result["completed"], 30)
        self.assertNotIn("ready", result)

    def test_future_and_own_records_do_not_train_a_forecast(self):
        from supplier_performance import predict

        query = request()
        previous = sample()
        baseline = predict(query, previous)
        other = {
            **query,
            "line": "future",
            "decision": "2027-01-05",
            "arrival": "2027-01-06",
            "usable": "2027-01-06",
        }
        self.assertEqual(predict(query, previous + [other, {**previous[0], "line": "new"}]), baseline)
        with self.assertRaisesRegex(ValueError, "confirmation"):
            predict({**query, "confirmed": "2027-01-05"}, previous)

    def test_pending_is_censored_and_recording_time_matters(self):
        from supplier_performance import predict

        rows = sample()
        held = {**rows[0], "line": "held", "usable": None}
        extra = [dict(held, line="h" + str(i)) for i in range(8)]
        result = predict(request(), rows + extra)
        self.assertEqual(result["censored"], 8)
        self.assertIsNone(result["p90"])
        future = [dict(row, usable="2027-01-20") for row in extra]
        self.assertEqual(predict(request(), rows + future), result)
        delayed = [dict(row, usable="2026-12-30", usable_recorded="2027-02-01") for row in extra]
        self.assertEqual(predict(request(), rows + delayed), result)

    def test_sparse_history_and_mixed_units_cannot_imply_confidence(self):
        from supplier_performance import predict

        self.assertEqual(predict(request(), sample()[:4])["status"], "insufficient")
        self.assertEqual(predict({**request(), "expedited": True}, sample())["status"], "insufficient")
        self.assertEqual(predict({**request(), "part": "Cable"}, sample())["status"], "insufficient")
        self.assertEqual(predict({**request(), "required_qty": 5}, sample())["status"], "insufficient")
        self.assertEqual(predict({**request(), "plant": "West"}, sample())["status"], "insufficient")

    def test_known_arrival_uses_inspection_history_and_held_age(self):
        from supplier_performance import predict

        query = {**request(), "arrival": "2027-01-07", "decision": "2027-01-08"}
        result = predict(query, sample())
        self.assertEqual(result["p50"], "2027-01-09")
        self.assertEqual(result["basis"], "inspection")
        self.assertEqual(
            predict({**query, "decision": "2027-01-15"}, sample())["status"], "insufficient"
        )

    def test_historical_sample_does_not_mutate(self):
        from supplier_performance import predict

        rows = sample()
        old = deepcopy(rows)
        predict(request(), rows)
        self.assertEqual(rows, old)

    def test_discrete_calendar_calibration_keeps_raw_bound_visible(self):
        from supplier_performance import predict

        rows = sample()
        # 26/30 (86.7%) on day 13 is closer to 90% than 30/30 on day 14.
        for row in rows[-4:]:
            row["usable"] = str(date.fromisoformat(row["ordered"]) + timedelta(days=14))
        answer = predict(request(), rows)
        self.assertEqual(answer["p90"], "2027-01-15")
        self.assertEqual(answer["planning_date"], "2027-01-14")
        self.assertAlmostEqual(answer["planning_probability"], 26 / 30)
        self.assertEqual(answer["p50"], "2027-01-14")
